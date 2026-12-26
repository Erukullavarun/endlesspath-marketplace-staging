"""Privacy-preserving, bounded notification inbox derived from committed bookings.
Ack writes only; no notification producer/outbox/push. No historical event for
a provider who no longer owns the booking. Reads are snapshots, not real-time push.
"""
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException, Response
from pymongo.errors import DuplicateKeyError
import provider_access
import account_deletion
import cash_booking
import membership
import service_reminders

WINDOW_DAYS=30
MAX_BOOKINGS=200
MAX_EVENTS=50
CUSTOMER_MESSAGES={
    "pending":"Booking request received",
    "accepted":"Your booking was accepted",
    "on_the_way":"Your partner is on the way",
    "in_progress":"Your service is in progress",
    "completed":"Your booking is complete",
    "cancelled":"Your booking was cancelled",
    "rejected":"Your booking was declined",
}

PROVIDER_MESSAGES={
    "accepted":"Booking accepted",
    "on_the_way":"Travel started for your booking",
    "in_progress":"Service started",
    "completed":"Service completed",
    "cancelled":"Your assigned booking was cancelled",
    "rejected":"You declined the booking",
}
ADMIN_MESSAGES={
    "pending":"New booking request received",
    "accepted":"Partner accepted a booking",
    "on_the_way":"Partner started travel",
    "in_progress":"Partner started service",
    "completed":"Booking completed",
    "cancelled":"Booking cancelled",
    "rejected":"Booking declined",
}
CASH_MESSAGES={
    "report":{
        "customer":"Partner reported cash collection. Please confirm or dispute.",
        "provider":"Your cash collection report was recorded.",
        "admin":"Partner reported cash collection. Customer response pending.",
    },
    "confirm":{
        "customer":"Your cash acknowledgement was recorded.",
        "provider":"Customer acknowledged your cash collection report.",
        "admin":"Customer acknowledged a cash report. Review pending.",
    },
    "dispute":{
        "customer":"Your cash dispute was recorded.",
        "provider":"Customer disputed your cash collection report.",
        "admin":"Customer disputed a cash report. Support review required.",
    },
    "reconcile":{
        "customer":"Admin reconciled cash statements. Cash was not independently verified.",
        "provider":"Admin reconciled cash statements. No payout was created.",
        "admin":"Cash statements reconciled. No payment or settlement verified.",
    },
}

def timestamp(value):
    if not isinstance(value,str):return None
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError,OverflowError):return None

def digest(*parts):
    return hashlib.sha256("\x00".join(str(p) for p in parts).encode()).hexdigest()

def event(user,b,kind,message,at,key,cutoff):
    stamp=timestamp(at)
    if not stamp or stamp<cutoff:return None
    return {"id":digest(user["sub"],user["role"],b["_id"],kind,key),"kind":kind,"message":message,"at":stamp.isoformat(),"read":False}

def status_events(user,b,cutoff,messages,minimum=None,suppress_accept_at=None):
    result=[]
    for item in b.get("timeline") or []:
        if not isinstance(item,dict):continue
        status=item.get("status")
        stamp=timestamp(item.get("at"))
        if not isinstance(status,str) or status not in messages or not stamp or (minimum and stamp<minimum):continue
        # Matched-offer acceptance is also the assignment; one partner notice for that committed event.
        if status=="accepted" and suppress_accept_at is not None and stamp==suppress_accept_at:continue
        row=event(user,b,"booking_status",messages[status],item.get("at"),status+":"+stamp.isoformat(),cutoff)
        if row:result.append(row)
    return result

def payment_events(user,b,cutoff):
    """Read committed payment records; never infer settlement or a refund."""
    rows=[]
    mode=b.get("payment_mode")
    if mode in ("cashfree_sandbox","cashfree_production") and b.get("payment_status")=="paid" and b.get("payment_order_id"):
        message=("Sandbox payment confirmed (test only)" if mode=="cashfree_sandbox" else
                 "Payment recorded as confirmed by the gateway; settlement not verified")
        row=event(user,b,"booking_payment",message,b.get("created_at"),mode,cutoff)
        if row:rows.append(row)
    if mode!="cash" or b.get("status")!="completed":return rows
    report=b.get("cash_provider_report")
    ack=b.get("cash_customer_acknowledgement")
    reconciliation=b.get("cash_admin_reconciliation")
    amount=b.get("cash_expected_amount_paise")
    if type(amount) is not int or amount<=0:return rows
    if not isinstance(report,dict) or report.get("actor_id")!=b.get("provider_id") or report.get("amount_paise")!=amount:return rows
    if b.get("payment_status") not in (cash_booking.REPORTED,cash_booking.ACKNOWLEDGED,cash_booking.DISPUTED,cash_booking.RECONCILED):return rows
    def add(kind,item):
        row=event(user,b,"cash_record",CASH_MESSAGES[kind][user["role"]],item.get("at"),kind,cutoff)
        if row:rows.append(row)
    add("report",report)
    if not isinstance(ack,dict) or ack.get("actor_id")!=b.get("customer_id") or ack.get("amount_paise")!=amount:return rows
    decision=ack.get("decision")
    if decision=="dispute" and b.get("payment_status")==cash_booking.DISPUTED:
        add("dispute",ack)
    if decision=="confirm" and b.get("payment_status") in (cash_booking.ACKNOWLEDGED,cash_booking.RECONCILED):
        add("confirm",ack)
        if b.get("payment_status")==cash_booking.RECONCILED and isinstance(reconciliation,dict) and reconciliation.get("actor_id") and reconciliation.get("amount_paise")==amount:
            add("reconcile",reconciliation)
    return rows

def events_for(user,b,cutoff):
    role=user["role"]
    result=[]
    if role in ("customer","admin"):
        if role=="customer" and str(b.get("customer_id"))!=user["sub"]:return []
        result.extend(status_events(user,b,cutoff,CUSTOMER_MESSAGES if role=="customer" else ADMIN_MESSAGES))
        for change in b.get("assignment_audit") or []:
            if not isinstance(change,dict) or type(change.get("version")) is not int or change["version"]<1:continue
            message="Your booking was assigned to another partner" if role=="customer" else "Booking reassigned to another partner"
            row=event(user,b,"booking_assignment",message,change.get("at"),str(change["version"]),cutoff)
            if row:result.append(row)
    elif role=="provider":
        if str(b.get("provider_id"))!=user["sub"]:return []
        version=b.get("assignment_version",0)
        at=b.get("created_at")
        accepted_is_assignment=False
        if type(version) is not int or version<0:return []
        audits=b.get("assignment_audit") or []
        if version>0:
            matching=[x for x in audits if isinstance(x,dict) and x.get("version")==version and x.get("target_provider_id")==user["sub"]]
            if matching:at=matching[-1].get("at")
            elif b.get("dispatch_preference")=="matched_partners":
                accepted=[x for x in b.get("timeline") or [] if isinstance(x,dict) and x.get("status")=="accepted"]
                if not accepted:return []
                at=accepted[-1].get("at")
                accepted_is_assignment=True
            else:return []
        assigned_at=timestamp(at)
        if not assigned_at:return []
        row=event(user,b,"order_assigned","New order assigned to you",at,str(version),cutoff)
        if row:result.append(row)
        result.extend(status_events(user,b,cutoff,PROVIDER_MESSAGES,assigned_at,assigned_at if accepted_is_assignment else None))
    else:return []
    result.extend(payment_events(user,b,cutoff))
    return result

async def inbox(db,user):
    role=user.get("role")
    if role not in ("customer","provider","admin"):raise HTTPException(403,"Notification inbox unavailable")
    uid=user["sub"]
    # Notification access is stricter than restricted historical/cash access:
    # no new-job alerts to inactive/unapproved or deletion-requested partners.
    if role=="provider" and (not await provider_access.active_approved(db,uid) or await account_deletion.pending(db,uid)):
        raise HTTPException(403,"Notification inbox unavailable")
    cutoff=datetime.now(timezone.utc)-timedelta(days=WINDOW_DAYS)
    since=cutoff.isoformat()
    owner={} if role=="admin" else {"customer_id" if role=="customer" else "provider_id":uid}
    query={**owner,"$or":[{"created_at":{"$gte":since}},{"timeline.at":{"$gte":since}},{"assignment_audit.at":{"$gte":since}},
        {"cash_provider_report.at":{"$gte":since}},{"cash_customer_acknowledgement.at":{"$gte":since}},{"cash_admin_reconciliation.at":{"$gte":since}}]}
    fields={key:1 for key in ("_id","customer_id","provider_id","created_at","timeline","assignment_version","assignment_audit","dispatch_preference",
        "status","payment_mode","payment_status","payment_order_id","cash_expected_amount_paise","cash_provider_report","cash_customer_acknowledgement","cash_admin_reconciliation")}
    bookings=await db.bookings.find(query,fields).sort("created_at",-1).to_list(MAX_BOOKINGS)
    unique={}
    for booking in bookings:
        for row in events_for(user,booking,cutoff):
            unique[row["id"]]=row
    # Only an actual timestamped status transition can create an approval alert.
    # The profile holds the latest transition (not an invented full history).
    if role in ("provider","admin"):
        acl={"status_transition_at":{"$gte":since}}
        if role=="provider":acl.update(user_id=uid,status="approved")
        profiles=await db.provider_profiles.find(acl,{"_id":1,"status":1,"status_transition_at":1}).sort("status_transition_at",-1).to_list(MAX_BOOKINGS)
        for profile in profiles:
            status=profile.get("status")
            if status not in ("approved","pending","blocked","rejected"):continue
            if role=="provider" and status!="approved":continue
            stamp=timestamp(profile.get("status_transition_at"))
            if not stamp:continue
            message="Your partner account was approved" if role=="provider" else {"approved":"Partner account approved","pending":"Partner account moved to pending review","blocked":"Partner account blocked","rejected":"Partner account rejected"}[status]
            row=event(user,profile,"provider_approval",message,profile["status_transition_at"],status+":"+stamp.isoformat(),cutoff)
            if row:unique[row["id"]]=row
    reminders_available=False
    if role=="customer":
        for source,kind,message,at in await membership.notices(db,uid,cutoff):
            row=event(user,source,kind,message,at,kind+":"+at,cutoff)
            if row:unique[row["id"]]=row
        try:
            reminders_available=service_reminders.feature_enabled() and not await account_deletion.pending(db,uid)
            reminders=await service_reminders.reminder_rows(db,user) if reminders_available else []
        except Exception:
            # Optional reminders must fail closed without starving transactional
            # booking notifications. Never log a booking/customer identifier.
            logging.getLogger(__name__).warning("Repeat-service reminders unavailable")
            reminders_available=False
            reminders=[]
        for source,kind,message,at in reminders:
            row=event(user,source,kind,message,at,kind+":"+at,cutoff)
            if row:unique[row["id"]]=row
    items=sorted(unique.values(),key=lambda r:(r["at"],r["id"]),reverse=True)[:MAX_EVENTS]
    ids=[digest(uid,role,r["id"]) for r in items]
    acknowledged={a["_id"] for a in await db.notification_reads.find({"_id":{"$in":ids},"user_id":uid,"role":role},{"_id":1}).to_list(MAX_EVENTS)}
    for row in items:row["read"]=digest(uid,role,row["id"]) in acknowledged
    if role=="provider" and (not await provider_access.active_approved(db,uid) or await account_deletion.pending(db,uid)):
        raise HTTPException(403,"Notification inbox unavailable")
    return {"items":items,"unread_count":sum(not r["read"] for r in items),"window_days":WINDOW_DAYS,"limit":MAX_EVENTS,"capabilities":{"reminders_available":reminders_available}}

async def acknowledge(db,user,event_id):
    if not isinstance(event_id,str) or len(event_id)!=64 or any(c not in "0123456789abcdef" for c in event_id):
        raise HTTPException(404,"Notification not found")
    current=await inbox(db,user)
    item=next((row for row in current["items"] if row["id"]==event_id),None)
    if not item:
        raise HTTPException(404,"Notification not found")
    # Keep acknowledgement only for the already bounded inbox event window.
    # Never extend retention on repeat acknowledgement.
    expires_at=timestamp(item["at"])+timedelta(days=WINDOW_DAYS)
    # User/role-scoped deterministic _id prevents duplicate acknowledgement.
    key=digest(user["sub"],user["role"],event_id)
    try:
        await db.notification_reads.update_one({"_id":key},
            {"$setOnInsert":{"user_id":user["sub"],"role":user["role"],"event_id":event_id,"read_at":datetime.now(timezone.utc).isoformat(),"expires_at":expires_at}},upsert=True)
    except DuplicateKeyError:
        if not await db.notification_reads.find_one({"_id":key,"user_id":user["sub"],"role":user["role"],"event_id":event_id},{"_id":1}):
            raise
    # Existing pre-TTL acknowledgements receive the same event expiry only
    # on authenticated repeat acknowledgement. Bulk legacy cleanup requires
    # a separate owner-approved migration; no silent deletion at import.
    await db.notification_reads.update_one({"_id":key,"user_id":user["sub"],"role":user["role"],"event_id":event_id,"expires_at":{"$exists":False}},{"$set":{"expires_at":expires_at}})
    return {"id":event_id,"read":True}

async def ensure_indexes(db):
    await db.notification_reads.create_index("expires_at",expireAfterSeconds=0)

def install(router,db_getter,auth):
    service_reminders.install(router,db_getter,auth)
    @router.get("/notifications")
    async def list_notifications(response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await inbox(db_getter(),user)
    @router.post("/notifications/{event_id}/read")
    async def read_notification(event_id:str,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await acknowledge(db_getter(),user,event_id)
