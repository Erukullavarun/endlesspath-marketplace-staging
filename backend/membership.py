"""Authoritative membership catalogue and strictly nonproduction test entitlements."""
import calendar
import os
import re
from datetime import datetime, timezone
from bson import ObjectId
from fastapi import Depends, HTTPException, Response
import account_deletion
import cashfree_live

PLAN_AMOUNTS={"advance":29900,"elite":59900}
PLANS=(
    {"plan_type":"basic","name":"Basic","amount_paise":0,"duration_months":None,"normal_booking":True,"elite_rewards":False},
    {"plan_type":"advance","name":"Advance","amount_paise":29900,"duration_months":6,"normal_booking":True,"elite_rewards":False},
    {"plan_type":"elite","name":"Elite","amount_paise":59900,"duration_months":6,"normal_booking":True,"elite_rewards":True},
)
ORIGIN_SANDBOX="cashfree_sandbox"
ORIGIN_FIXTURE="fictional_qa_fixture"

def now():return datetime.now(timezone.utc)

def sandbox_enabled():
    return (os.getenv("ENDLESS_PATH_DEPLOYMENT")=="preview" and
            not cashfree_live.production_context() and cashfree_live.configured_mode()=="sandbox" and
            os.getenv("ENDLESSPATH_MEMBERSHIP_SANDBOX_ENABLED")=="1")

def fixture_enabled():
    return (os.getenv("ENDLESS_PATH_DEPLOYMENT")=="preview" and not cashfree_live.production_context()
            and os.getenv("ENDLESSPATH_MEMBERSHIP_QA_FIXTURES_ENABLED")=="1")

def date(value):
    try:
        if isinstance(value,str):value=datetime.fromisoformat(value.replace("Z","+00:00"))
        if not isinstance(value,datetime) or value.tzinfo is None:return None
        return value.astimezone(timezone.utc)
    except (ValueError,OverflowError,TypeError):return None

def six_months_after(stamp):
    stamp=date(stamp)
    if stamp is None:raise ValueError("Timezone-aware activation required")
    month_index=stamp.month-1+6
    year=stamp.year+month_index//12;month=month_index%12+1
    return stamp.replace(year=year,month=month,day=min(stamp.day,calendar.monthrange(year,month)[1]))

async def eligible_customer(db,uid):
    if not isinstance(uid,str) or not uid or not ObjectId.is_valid(uid):return False
    return bool(await db.users.find_one({"_id":ObjectId(uid),"role":"customer","is_active":True},{"_id":1})) and not await account_deletion.pending(db,uid)

async def verified_record(db,row,uid):
    """Validate provenance, amount, exact six-month interval and owned reference.
    No customer-supplied membership data can grant an entitlement.
    """
    if row.get("user_id")!=uid or row.get("is_active") is not True:return None
    plan=row.get("plan_type")
    if not isinstance(plan,str) or plan not in PLAN_AMOUNTS:return None
    amount=row.get("amount")
    if type(amount) not in (int,float) or amount!=PLAN_AMOUNTS[plan]/100:return None
    start=date(row.get("start_date"));end=date(row.get("end_date"))
    try:
        if not start or not end or end!=six_months_after(start):return None
    except (OverflowError,ValueError):return None
    origin=row.get("membership_origin")
    payment_id=row.get("payment_id")
    if origin==ORIGIN_FIXTURE:
        if not fixture_enabled() or not isinstance(payment_id,str) or not re.fullmatch(r"fictional-membership-[a-zA-Z0-9_-]{1,100}",payment_id):return None
    elif origin==ORIGIN_SANDBOX:
        if not sandbox_enabled() or not isinstance(payment_id,str) or not re.fullmatch(r"cashfree:ep_[a-f0-9]{32}",payment_id):return None
        order=await db.cashfree_orders.find_one({"_id":payment_id[len("cashfree:"):],"user_id":uid,"kind":"subscription",
            "plan":plan,"amount_paise":PLAN_AMOUNTS[plan],"status":"fulfilled","reference":row["_id"]},
            {"test_verified_at":1})
        if not order or date(order.get("test_verified_at"))!=start:return None
    else:return None
    return {"plan_type":plan,"start_date":start.isoformat(),"end_date":end.isoformat(),"origin":origin}

async def active_entitlement(db,customer_id):
    if not (sandbox_enabled() or fixture_enabled()) or not await eligible_customer(db,customer_id):return None
    stamp=now();rows=await db.subscriptions.find({"user_id":customer_id,"plan_type":{"$in":list(PLAN_AMOUNTS)},"is_active":True,
        "membership_origin":{"$in":[ORIGIN_FIXTURE,ORIGIN_SANDBOX]},"end_date":{"$gt":stamp.isoformat()}}).sort("end_date",-1).to_list(21)
    if len(rows)>20:return None
    active=[]
    for row in rows:
        right=await verified_record(db,row,customer_id)
        if right and date(right["start_date"])<=stamp<date(right["end_date"]):active.append(right)
    # Ambiguous overlapping intervals do not entitle until a verified configuration resolves them.
    return active[0] if len(active)==1 and await eligible_customer(db,customer_id) else None

async def active_elite(db,customer_id,completed_at=None):
    entitlement=await active_entitlement(db,customer_id)
    if not entitlement or entitlement["plan_type"]!="elite":return False
    if completed_at is None:return True
    point=date(completed_at)
    return bool(point and date(entitlement["start_date"])<=point<date(entitlement["end_date"]) and point<=now())

async def notices(db,uid,cutoff):
    if not (sandbox_enabled() or fixture_enabled()) or not await eligible_customer(db,uid):return []
    stamp=now()
    rows=await db.subscriptions.find({"user_id":uid,"plan_type":{"$in":list(PLAN_AMOUNTS)},"is_active":True,
        "membership_origin":{"$in":[ORIGIN_FIXTURE,ORIGIN_SANDBOX]},
        "$or":[{"start_date":{"$gte":cutoff.isoformat()}},{"end_date":{"$gte":cutoff.isoformat()}}]}).sort("end_date",-1).to_list(100)
    result=[]
    for row in rows:
        right=await verified_record(db,row,uid)
        if not right:continue
        start=date(right["start_date"]);end=date(right["end_date"]);name=right["plan_type"].capitalize()
        if cutoff<=start<=stamp:
            message=f"{name} membership confirmed in sandbox (test only)" if right["origin"]==ORIGIN_SANDBOX else f"{name} membership activated from fictional QA fixture"
            result.append((row,"membership_confirmed",message,start.isoformat()))
        if cutoff<=end<=stamp:
            result.append((row,"membership_expired",f"{name} test membership expired",end.isoformat()))
    return result

async def ensure_indexes(db):
    # At most one open new membership checkout per customer. Missing field for
    # physical bookings and historical records, so the sparse index is scoped.
    await db.cashfree_orders.create_index("membership_open_owner",unique=True,sparse=True)

def install(router,db_getter,auth):
    @router.get("/memberships")
    async def memberships(response:Response,user:dict=Depends(auth)):
        if user.get("role")!="customer":raise HTTPException(403,"Customer access required")
        response.headers["Cache-Control"]="no-store"
        db=db_getter();active=await active_entitlement(db,user["sub"])
        return {"plans":list(PLANS),"active":active,"current_plan":active["plan_type"] if active else "basic",
            "sandbox_checkout_enabled":sandbox_enabled(),"live_checkout_enabled":False,"auto_renew":False}
