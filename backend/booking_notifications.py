"""Privacy-preserving, bounded notification inbox derived from committed bookings.
Ack writes only; no notification producer/outbox/push. No historical event for
a provider who no longer owns the booking. Reads are snapshots, not real-time push.
"""
import hashlib
from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException, Response
from pymongo.errors import DuplicateKeyError
import provider_access
import account_deletion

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

def events_for(user,b,cutoff):
    result=[]
    if user["role"]=="customer":
        if str(b.get("customer_id"))!=user["sub"]:return []
        for item in b.get("timeline") or []:
            if not isinstance(item,dict):continue
            status=item.get("status")
            at=item.get("at")
            if status in CUSTOMER_MESSAGES:
                stamp=timestamp(at)
                if not stamp:continue
                row=event(user,b,"booking_status",CUSTOMER_MESSAGES[status],at,status+":"+stamp.isoformat(),cutoff)
                if row:result.append(row)
        for change in b.get("assignment_audit") or []:
            if not isinstance(change,dict) or type(change.get("version")) is not int or change["version"]<1:continue
            row=event(user,b,"booking_assignment","Your booking was assigned to another partner",change.get("at"),str(change["version"]),cutoff)
            if row:result.append(row)
        # Existing legacy bookings without a recorded timeline: do not invent
        # timestamps or historical events.
    elif user["role"]=="provider":
        if str(b.get("provider_id"))!=user["sub"]:return []
        # Reassignments get a new version. Offer-only dispatch has null provider
        # until acceptance. Actual assigned booking only; never invitees.
        version=b.get("assignment_version",0)
        at=b.get("created_at")
        if type(version) is not int or version<0:return []
        audits=b.get("assignment_audit") or []
        if version>0:
            matching=[x for x in audits if isinstance(x,dict) and x.get("version")==version and x.get("target_provider_id")==user["sub"]]
            if matching:at=matching[-1].get("at")
            elif b.get("dispatch_preference")=="matched_partners":
                accepted=[x for x in b.get("timeline") or [] if isinstance(x,dict) and x.get("status")=="accepted"]
                if not accepted:return []
                at=accepted[-1].get("at")
            else:
                # Fail closed rather than expose a synthetic date.
                return []
        row=event(user,b,"order_assigned","New order assigned to you",at,str(version),cutoff)
        if row:result.append(row)
    return result

async def inbox(db,user):
    role=user.get("role")
    if role not in ("customer","provider"):raise HTTPException(403,"Notification inbox unavailable")
    uid=user["sub"]
    # Notification access is stricter than restricted historical/cash access:
    # no new-job alerts to inactive/unapproved or deletion-requested partners.
    if role=="provider" and (not await provider_access.active_approved(db,uid) or await account_deletion.pending(db,uid)):
        raise HTTPException(403,"Notification inbox unavailable")
    cutoff=datetime.now(timezone.utc)-timedelta(days=WINDOW_DAYS)
    since=cutoff.isoformat()
    owner_field="customer_id" if role=="customer" else "provider_id"
    query={owner_field:uid,"$or":[{"created_at":{"$gte":since}},{"timeline.at":{"$gte":since}},{"assignment_audit.at":{"$gte":since}}]}
    fields={"_id":1,"customer_id":1,"provider_id":1,"created_at":1,"timeline":1,"assignment_version":1,"assignment_audit":1,"dispatch_preference":1}
    bookings=await db.bookings.find(query,fields).sort("created_at",-1).to_list(MAX_BOOKINGS)
    unique={}
    for booking in bookings:
        for row in events_for(user,booking,cutoff):
            unique[row["id"]]=row
    items=sorted(unique.values(),key=lambda r:(r["at"],r["id"]),reverse=True)[:MAX_EVENTS]
    ids=[digest(uid,role,r["id"]) for r in items]
    acknowledged={a["_id"] for a in await db.notification_reads.find({"_id":{"$in":ids},"user_id":uid,"role":role},{"_id":1}).to_list(MAX_EVENTS)}
    for row in items:row["read"]=digest(uid,role,row["id"]) in acknowledged
    if role=="provider" and (not await provider_access.active_approved(db,uid) or await account_deletion.pending(db,uid)):
        raise HTTPException(403,"Notification inbox unavailable")
    return {"items":items,"unread_count":sum(not r["read"] for r in items),"window_days":WINDOW_DAYS,"limit":MAX_EVENTS}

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
    @router.get("/notifications")
    async def list_notifications(response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await inbox(db_getter(),user)
    @router.post("/notifications/{event_id}/read")
    async def read_notification(event_id:str,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await acknowledge(db_getter(),user,event_id)
