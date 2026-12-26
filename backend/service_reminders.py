"""Private opt-in repeat-service inbox reminders. No external messaging or jobs.

Derive a bounded read-only reminder from the latest completed, confirmed service
in an immutable booking snapshot. No scheduling, contact details or advertising.
"""
import hashlib
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Literal
from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from pymongo.errors import DuplicateKeyError
import account_deletion
import cash_booking

DELAY_DAYS=30
VISIBLE_DAYS=7
MAX_SCAN=200
CATEGORIES=("car_wash","home_cleaning")
MESSAGES={"car_wash":"Ready for another car wash?","home_cleaning":"Time to refresh your home?"}
CAR_TITLES={"car wash","car washing","car wash service","car washing service","car exterior wash","car exterior washing","exterior car wash","car cleaning","car wash and cleaning","full car wash"}
HOME_TITLES={"home cleaning","home cleaning service","full home cleaning","full home cleaning service","full home deep cleaning","home deep cleaning","deep home cleaning","kitchen cleaning","bathroom cleaning","sofa cleaning","carpet cleaning","sofa and carpet cleaning"}
ACTIVE_STATES=("pending","accepted","on_the_way","in_progress")

def now():
    return datetime.now(timezone.utc)

def feature_enabled():
    # Explicit private QA only. Production marketing/privacy review remains separate.
    return (os.getenv("SERVICE_REMINDER_QA_ENABLED")=="1"
            and os.getenv("ENDLESS_PATH_DEPLOYMENT")=="preview"
            and os.getenv("STAGING_MODE")=="1")

def utc_stamp(value):
    if not isinstance(value,str):return None
    try:
        stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
        if stamp.tzinfo is None:return None
        return stamp.astimezone(timezone.utc)
    except (ValueError,OverflowError):return None

def normalized(value):
    if not isinstance(value,str):return ""
    return " ".join(value.lower().strip().replace("-"," ").split())

def category_for(booking):
    # Do not infer category from mutable live catalogue or free-form notes.
    snapshot=booking.get("assignment_service_snapshot")
    if not isinstance(snapshot,dict) or not isinstance(snapshot.get("category_id"),str) or not snapshot["category_id"]:
        return None
    title=normalized(snapshot.get("title"))
    if not title or title!=normalized(booking.get("service_title")):
        return None
    try:
        if cash_booking.expected_amount(snapshot.get("price"))!=cash_booking.expected_amount(booking.get("price")):return None
    except HTTPException:return None
    category=normalized(snapshot.get("category_name"))
    if category in {"car & bike care","car and bike care"} and title in CAR_TITLES:return "car_wash"
    if category in {"home cleaning","home & daily need services","home and daily need services"} and title in HOME_TITLES:return "home_cleaning"
    return None

def adverse(booking):
    # Fail closed on any refund/dispute/reversal/cancellation evidence; no
    # automatic funding or medical/financial assertions in reminder copy.
    for name in ("refund_id","refunded_at","refund_verified_at","refund_amount_paise","refund_amount","refund","refund_record",
                 "refund_status","reversal_id","reversed_at","cancelled_at","canceled_at","cash_dispute"):
        value=booking.get(name)
        if value not in (None,False,0,"","none","not_requested"):return True
    timeline=booking.get("timeline")
    if timeline is not None and not isinstance(timeline,list):return True
    for event in timeline or []:
        if isinstance(event,dict) and event.get("status") in ("cancelled","canceled","rejected","refunded","refund_pending","disputed"):
            return True
    return False

def completed_time(booking,at):
    if booking.get("status")!="completed":return None
    stamp=utc_stamp(booking.get("completed_at"))
    if not stamp or stamp>at:return None
    # Require a committed completion event, not a supplied appointment date.
    timeline=booking.get("timeline")
    if not isinstance(timeline,list):return None
    # Existing status route writes completed_at and timeline.at in the same
    # atomic update but calls the clock twice; accept ≤1s of clock difference.
    committed=[utc_stamp(row.get("at")) for row in timeline if isinstance(row,dict) and row.get("status")=="completed"]
    if not any(point is not None and point<=at and abs((point-stamp).total_seconds())<=1 for point in committed):return None
    return stamp

async def qualifying_payment(db,booking,complete,at):
    if adverse(booking):return False
    mode=booking.get("payment_mode")
    try:price=cash_booking.expected_amount(booking.get("price"))
    except HTTPException:return False
    if mode=="cash":
        if booking.get("payment_status") not in (cash_booking.ACKNOWLEDGED,cash_booking.RECONCILED):return False
        if any(booking.get(key) is not None for key in cash_booking.PAYMENT_LINK_KEYS):return False
        if type(booking.get("cash_expected_amount_paise")) is not int or booking["cash_expected_amount_paise"]!=price:return False
        provider=booking.get("provider_id")
        customer=booking.get("customer_id")
        if not provider or not customer:return False
        report=booking.get("cash_provider_report")
        ack=booking.get("cash_customer_acknowledgement")
        if not cash_booking.event_matches(report,provider,price) or not cash_booking.event_matches(ack,customer,price,"confirm"):return False
        report_at=utc_stamp(report.get("at"));ack_at=utc_stamp(ack.get("at"))
        if not report_at or not ack_at or not complete<=report_at<=ack_at<=at:return False
        if booking.get("payment_status")==cash_booking.RECONCILED:
            reconciliation=booking.get("cash_admin_reconciliation")
            if not isinstance(reconciliation,dict) or not reconciliation.get("actor_id") or reconciliation.get("amount_paise")!=price:return False
            reconciled_at=utc_stamp(reconciliation.get("at"))
            if not reconciled_at or not ack_at<=reconciled_at<=at:return False
        return not await cash_booking.linked_payment(db,booking)
    # Sandbox PAID, legacy/unpaid or unknown payment records never qualify.
    if mode!="cashfree_production" or booking.get("payment_status")!="paid":return False
    # Future online support requires an immutable booked category already
    # accepted above, plus independent verified production ledger evidence.
    key=booking.get("payment_order_id")
    if not isinstance(key,str) or not re.fullmatch(r"epl_[a-f0-9]{32}",key):return False
    if type(booking.get("payment_amount_paise")) is not int or booking["payment_amount_paise"]!=price:return False
    ledger=await db.cashfree_live_orders.find_one({"_id":key,"mode":"production","kind":"booking","status":"fulfilled","user_id":booking.get("customer_id"),"reference":booking["_id"],"amount_paise":price,"currency":"INR"})
    if not ledger or adverse(ledger):return False
    verified_at=utc_stamp(ledger.get("verified_paid_at"))
    if not verified_at or verified_at>complete:return False
    stored=ledger.get("booking")
    if not isinstance(stored,dict) or stored.get("provider_id")!=booking.get("provider_id") or stored.get("service_id")!=booking.get("service_id") or stored.get("customer_id")!=booking.get("customer_id"):return False
    try:return cash_booking.expected_amount(stored.get("price"))==price
    except HTTPException:return False

def preference_id(uid,category):
    return hashlib.sha256(("service-reminder\0"+uid+"\0"+category).encode()).hexdigest()

async def preferences(db,uid):
    rows=await db.service_reminder_preferences.find({"user_id":uid,"category":{"$in":list(CATEGORIES)}}).limit(len(CATEGORIES)+1).to_list(len(CATEGORIES)+1)
    result={}
    if len(rows)>len(CATEGORIES):return result # inconsistent state, fail closed
    for row in rows:
        category=row.get("category")
        if category in CATEGORIES and row.get("_id")==preference_id(uid,category) and row.get("enabled") is True:
            stamp=utc_stamp(row.get("consented_at"))
            if stamp and stamp<=now():result[category]=stamp
    return result

def present(enabled,selected):
    return {"available":enabled,"categories":{k:k in selected for k in CATEGORIES},
            "delay_days":DELAY_DAYS,"display_days":VISIBLE_DAYS,"in_app_only":True}

class PreferenceWrite(BaseModel):
    model_config=ConfigDict(extra="forbid")
    category: Literal["car_wash","home_cleaning"]
    enabled: StrictBool

async def update_preference(db,uid,category,enable):
    ident=preference_id(uid,category)
    selector={"_id":ident,"user_id":uid,"category":category}
    store=db.service_reminder_preferences
    if enable:
        # Idempotent opt-in: repeat request never resets grant timestamp. A
        # fresh re-enable uses a new grant so old due reminders cannot reappear.
        try:
            await store.update_one({**selector,"enabled":{"$ne":True}},
               {"$set":{"enabled":True,"consented_at":now().isoformat()},"$setOnInsert":{"user_id":uid,"category":category}},upsert=True)
        except DuplicateKeyError:
            if not await store.find_one({**selector,"enabled":True},{"_id":1}):
                raise HTTPException(409,"Reminder preference changed; please retry.")
    else:
        await store.update_one(selector,{"$set":{"enabled":False},"$unset":{"consented_at":""}})
    return await preferences(db,uid)

async def reminder_rows(db,user):
    """Returns (source,kind,message,due ISO) for existing inbox event builder."""
    if user.get("role")!="customer" or not feature_enabled():return []
    uid=user.get("sub")
    if not isinstance(uid,str) or not uid or await account_deletion.pending(db,uid):return []
    selected=await preferences(db,uid)
    if not selected:return []
    at=now()
    oldest=at-timedelta(days=DELAY_DAYS+VISIBLE_DAYS)
    # Bounded owner-scoped scan; no customer/partner address, phone, notes.
    fields={key:1 for key in ("_id","customer_id","provider_id","service_id","service_title","price","assignment_service_snapshot",
        "status","completed_at","timeline","payment_mode","payment_status","payment_order_id","payment_id","cashfree_order_id",
        "payment_amount_paise","cash_expected_amount_paise","cash_provider_report","cash_customer_acknowledgement","cash_admin_reconciliation",
        "refund_id","refunded_at","refund_verified_at","refund_amount_paise","refund_amount","refund","refund_record","refund_status","reversal_id","reversed_at","cancelled_at","canceled_at","cash_dispute")}
    completed=await db.bookings.find({"customer_id":uid,"status":"completed","completed_at":{"$gte":oldest.isoformat()}},fields).sort("completed_at",-1).limit(MAX_SCAN+1).to_list(MAX_SCAN+1)
    if len(completed)>MAX_SCAN:return []
    active=await db.bookings.find({"customer_id":uid,"status":{"$in":list(ACTIVE_STATES)}},fields).limit(MAX_SCAN+1).to_list(MAX_SCAN+1)
    if len(active)>MAX_SCAN:return []
    blocked={category_for(b) for b in active}
    latest={}
    for b in completed:
        category=category_for(b)
        stamp=completed_time(b,at)
        if category in selected and not stamp:
            blocked.add(category) # ambiguous newer completion is not a marketing opportunity
        if category in selected and stamp and (category not in latest or (stamp,str(b.get("_id")))>(latest[category][0],str(latest[category][1].get("_id")))):
            # A newer completed but disputed/unconfirmed service suppresses
            # older reminders in that category, avoiding requests while unresolved.
            latest[category]=(stamp,b)
    rows=[]
    for category,(stamp,b) in latest.items():
        due=stamp+timedelta(days=DELAY_DAYS)
        if category in blocked or due>at or due<at-timedelta(days=VISIBLE_DAYS) or due<selected[category]:continue
        if not await qualifying_payment(db,b,stamp,at):continue
        # Source is stable but only opaque event id and generic text leave server.
        rows.append(({"_id":f"{category}:{b['_id']}"}, "service_reminder", MESSAGES[category],due.isoformat(),category))
    # Re-check opt-out/account-deletion changes after payment/booking reads.
    current=await preferences(db,uid) if feature_enabled() else {}
    if await account_deletion.pending(db,uid):return []
    return [row[:4] for row in rows if current.get(row[4])==selected[row[4]]]

def install(router,db_getter,auth):
    def check(user,response):
        response.headers["Cache-Control"]="no-store"
        if user.get("role")!="customer":raise HTTPException(403,"Customer reminder preferences only")
        return user["sub"]
    @router.get("/notifications/reminders/preferences")
    async def get_preferences(response:Response,user:dict=Depends(auth)):
        uid=check(user,response);db=db_getter()
        allowed=feature_enabled() and not await account_deletion.pending(db,uid)
        return present(allowed,await preferences(db,uid))
    @router.put("/notifications/reminders/preferences")
    async def set_preference(data:PreferenceWrite,response:Response,user:dict=Depends(auth)):
        uid=check(user,response);db=db_getter()
        allowed=feature_enabled() and not await account_deletion.pending(db,uid)
        if data.enabled and not allowed:raise HTTPException(403,"Service reminders are unavailable")
        return present(allowed,await update_preference(db,uid,data.category,data.enabled))
