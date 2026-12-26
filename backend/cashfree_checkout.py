from datetime import datetime, timezone, timedelta
from typing import Literal, Optional
from uuid import UUID
from fastapi import HTTPException
from pydantic import model_validator, BaseModel, Field, StrictInt
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from cashfree_sandbox import paise
from account_deletion import ensure_no_pending_request
import provider_access
import commission
import membership
import secrets
import os
from urllib.parse import urlsplit

PLAN={"monthly":9900,"yearly":119900}
class CheckoutRequest(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def no_coupon_checkout(cls, data):
        if isinstance(data, dict) and any(str(key).lower().startswith("coupon") for key in data):
            raise ValueError("Coupon quotes cannot be redeemed at checkout yet")
        return data

    request_id: UUID
    kind: Literal["booking","subscription"]
    plan: Optional[Literal["monthly","yearly","advance","elite"]]=None
    service_id: Optional[str]=None
    scheduled_date: Optional[str]=None
    notes: Optional[str]=Field(default=None,max_length=2000)
    service_address: Optional[str]=Field(default=None,max_length=500)
    accepted_policy_version: Optional[str]=Field(default=None,max_length=80)
    # Optional optimistic quote check, never the price charged by the server.
    expected_amount_paise: Optional[StrictInt]=Field(default=None,ge=100,le=1000000000)

def now():return datetime.now(timezone.utc)
def oid(v):return ObjectId(v) if ObjectId.is_valid(v) else v

async def sandbox_eligible(db,user,service_id):
    if user.get("role")!="customer":raise HTTPException(403,"Customer access required")
    await ensure_no_pending_request(db,user["sub"])
    customer=await db.users.find_one({"_id":oid(user["sub"]),"role":"customer","is_active":True})
    if not customer:raise HTTPException(409,"Customer account unavailable")
    svc=await db.services.find_one({"_id":oid(service_id or "")})
    if not svc or not svc.get("is_active",True):raise HTTPException(404,"Service unavailable")
    await ensure_no_pending_request(db,svc["provider_id"],provider=True)
    await provider_access.require_active_approved(db,svc["provider_id"],customer_context=True)
    amount=paise(svc["price"])
    return customer,svc,amount

def scheduled(value):
    try:
        dt=datetime.fromisoformat((value or "").replace("Z","+00:00"))
        if dt.tzinfo is None or dt<=now():raise ValueError()
        return dt
    except (ValueError,TypeError,OverflowError):raise HTTPException(422,"Select a future booking time")

def result(record,status):
    payload={"status":status,"kind":record["kind"],"mode":"sandbox","order_id":record["_id"]}
    if status=="paid":payload["reference_id"]=str(record["reference"])
    if status=="review":payload["detail"]="Sandbox payment record requires support review; do not pay again. No real money collected."
    return payload

def quote_matches(data,amount):
    if data.expected_amount_paise is not None and data.expected_amount_paise!=amount:
        raise HTTPException(409,"Service price changed; refresh your quote before checkout")

def request_payload(data):
    # Old persisted requests predate expected_amount_paise; omit when absent.
    return data.model_dump(mode="json",exclude={"accepted_policy_version"}|({"expected_amount_paise"} if data.expected_amount_paise is None else set()))

async def create_checkout(db,gateway,data,user):
    if user["role"]!="customer":raise HTTPException(403,"Customer access required")
    if not gateway.configured():raise HTTPException(503,"Cashfree sandbox is not configured")
    await ensure_no_pending_request(db,user["sub"])
    key="ep_"+data.request_id.hex
    payload=request_payload(data)
    record=await db.cashfree_orders.find_one({"_id":key,"user_id":user["sub"]})
    if data.kind=="subscription":
        # Old orders may be checked at /confirm but must never open another retired checkout.
        if not membership.sandbox_enabled() or data.plan not in membership.PLAN_AMOUNTS:
            raise HTTPException(403,"Membership purchase unavailable; no payment opened")
        if not record:
            if await membership.active_entitlement(db,user["sub"]):
                raise HTTPException(409,"A test membership is already active")
            pending=await db.cashfree_orders.find_one({"user_id":user["sub"],"kind":"subscription","plan":{"$in":list(membership.PLAN_AMOUNTS)},"status":{"$in":["created","paid_verified","fulfilling","paid_pending_review","payment_mismatch_review"]}},{"_id":1})
            if pending:raise HTTPException(409,"Check your existing membership checkout first")
    if record:
        if record["request"]!=payload:raise HTTPException(409,"Start a new checkout for changed details")
        if record["status"] in ("fulfilled","closed","paid_pending_review","payment_mismatch_review"):
            return result(record,{"fulfilled":"paid","closed":"expired","paid_pending_review":"review","payment_mismatch_review":"review"}[record["status"]])
        if record["status"] not in ("created","paid_verified","fulfilling"):
            raise HTTPException(409,"Check the existing checkout status before retrying")
        # A create/resume is not review authority. Pause new attempts immediately
        # for closed/deletion-pending/blocked providers; /confirm remains available.
        if record["kind"]=="booking" and record["status"]=="created":
            provider_id=record["booking"]["provider_id"]
            await ensure_no_pending_request(db,provider_id,provider=True)
            await provider_access.require_active_approved(db,provider_id,customer_context=True)
        # Reconcile a previously opened or verified order before returning its SDK session.
        if record.get("session") or record["status"]!="created":
            current=await confirm_checkout(db,gateway,key,user)
            if current["status"]!="pending":return current
            record=await db.cashfree_orders.find_one({"_id":key,"user_id":user["sub"]})
            if record["status"]!="created":return current
        if record["kind"]=="booking":
            _,svc,amount=await sandbox_eligible(db,user,record["booking"]["service_id"])
            if svc["provider_id"]!=record["booking"]["provider_id"] or amount!=record["amount_paise"]:
                raise HTTPException(409,"Existing order no longer matches this service. Check its status before retrying")
            scheduled(record["booking"]["scheduled_date"])
        if record.get("session"):return {"order_id":key,"payment_session_id":record["session"],"mode":"sandbox"}
    else:
        customer=await db.users.find_one({"_id":oid(user["sub"]),"role":"customer","is_active":True})
        if not customer:raise HTTPException(404,"Account unavailable")
        record={"_id":key,"user_id":user["sub"],"kind":data.kind,"request":payload,"status":"created","created_at":now().isoformat(),"reference":ObjectId()}
        if data.kind=="booking":
            customer,svc,amount=await sandbox_eligible(db,user,data.service_id)
            dt=scheduled(data.scheduled_date)
            quote_matches(data,amount)
            record["amount_paise"]=amount
            record["booking"]={"customer_id":user["sub"],"customer_name":customer["full_name"],"provider_id":svc["provider_id"],"provider_name":svc["provider_name"],"service_id":str(svc["_id"]),"service_title":svc["title"],"scheduled_date":dt.isoformat(),"notes":data.notes,"service_address":data.service_address,**commission.snapshot_fields(amount/100),"price":amount/100,"tracking_reference":"EP-"+secrets.token_hex(6).upper()}
        else:
            if data.plan not in membership.PLAN_AMOUNTS:raise HTTPException(422,"Select a membership plan")
            record["plan"]=data.plan
            record["amount_paise"]=membership.PLAN_AMOUNTS[data.plan]
            record["membership_open_owner"]=user["sub"]
            quote_matches(data,record["amount_paise"])
        record["customer_details"]={"customer_id":user["sub"],"customer_name":customer["full_name"],"customer_email":customer["email"],"customer_phone":customer["phone"]}
        try:await db.cashfree_orders.insert_one(record)
        except DuplicateKeyError:raise HTTPException(409,"Checkout is being prepared; retry the original request")
    await ensure_no_pending_request(db,user["sub"])
    if record["kind"]=="booking":
        await ensure_no_pending_request(db,record["booking"]["provider_id"],provider=True)
        await provider_access.require_active_approved(db,record["booking"]["provider_id"],customer_context=True)
    elif await membership.active_entitlement(db,user["sub"]):
        # If another checkout activated between our earlier check and the unique
        # sparse claim, do not open a second SDK session.
        if not record.get("session"):
            await db.cashfree_orders.update_one({"_id":key,"status":"created","session":{"$exists":False}},
                {"$set":{"status":"closed"},"$unset":{"membership_open_owner":""}})
        raise HTTPException(409,"A test membership is already active")
    order_payload={"order_id":key,"order_amount":record["amount_paise"]/100,"order_currency":"INR","customer_details":record["customer_details"]}
    notify=os.getenv("CASHFREE_SANDBOX_WEBHOOK_URL","")
    if notify:
        u=urlsplit(notify)
        if u.scheme!="https" or not u.hostname or u.path!="/api/cashfree/webhook" or u.query or u.fragment or u.username:
            raise HTTPException(503,"Sandbox webhook URL is invalid")
        order_payload["order_meta"]={"notify_url":notify}
    order=await gateway.create_order(order_payload,str(data.request_id))
    session=order.get("payment_session_id")
    if order.get("order_id")!=key or not isinstance(session,str) or not session or len(session)>4096:
        raise HTTPException(502,"Checkout session not returned")
    # A concurrent confirmation must not be overwritten by a late Create Order result.
    current=await db.cashfree_orders.update_one({"_id":key,"status":"created"},{"$set":{"session":session}})
    if not current.matched_count:
        raise HTTPException(409,"Check the existing checkout status; do not pay again")
    return {"order_id":key,"payment_session_id":session,"mode":"sandbox"}

async def finish_verified(db,record):
    key=record["_id"]; scope={"_id":key,"user_id":record["user_id"]}
    coll=db.cashfree_orders
    if record["status"]=="paid_verified":
        decision="fulfilling"
        if record["kind"]=="booking":
            existing=await db.bookings.find_one({"_id":record["reference"]},{"_id":1})
            if not existing:
                try:
                    scheduled(record["booking"]["scheduled_date"])
                    await provider_access.require_active_approved(db,record["booking"]["provider_id"],customer_context=True)
                except HTTPException:decision="paid_pending_review"
        await coll.update_one({**scope,"status":"paid_verified"},{"$set":{"status":decision}})
    record=await coll.find_one(scope)
    if record["status"] in ("paid_pending_review","payment_mismatch_review"):return result(record,"review")
    if record["status"]=="fulfilled":return result(record,"paid")
    if record["status"]!="fulfilling":return result(record,"pending")
    stamp=datetime.fromisoformat(record["test_verified_at"])
    if record["kind"]=="booking":
        target=db.bookings
        # A verified amount cannot finalize a malformed or mismatched local
        # order snapshot. Hold the verified payment for manual review.
        try:
            valid_price=paise(record["booking"].get("price"))==record["amount_paise"]
        except HTTPException:
            valid_price=False
        if not valid_price or record["booking"].get("customer_id")!=record["user_id"]:
            await coll.update_one({**scope,"status":"fulfilling"},{"$set":{"status":"paid_pending_review"}})
            return result(record,"review")
        payload={**record["booking"],"status":"pending","created_at":stamp.isoformat(),"completed_at":None,"payment_status":"paid","payment_mode":"cashfree_sandbox","payment_order_id":key,"timeline":[{"status":"pending","at":stamp.isoformat()}]}
        link={"payment_order_id":key,"payment_mode":"cashfree_sandbox","customer_id":record["user_id"],
              "provider_id":record["booking"]["provider_id"],"service_id":record["booking"]["service_id"],
              "price":record["booking"]["price"],"payment_status":"paid"}
    else:
        target=db.subscriptions
        plan=record["plan"]
        if plan in membership.PLAN_AMOUNTS:
            if record["amount_paise"]!=membership.PLAN_AMOUNTS[plan] or not membership.sandbox_enabled():
                await coll.update_one({**scope,"status":"fulfilling"},{"$set":{"status":"paid_pending_review"}})
                return result(record,"review")
            end=membership.six_months_after(stamp)
            extra={"membership_origin":membership.ORIGIN_SANDBOX}
        elif plan in PLAN and record["amount_paise"]==PLAN[plan]:
            # Old payments can complete reconciliation without new membership benefits.
            end=stamp+timedelta(days=30 if plan=="monthly" else 365)
            extra={}
        else:
            await coll.update_one({**scope,"status":"fulfilling"},{"$set":{"status":"paid_pending_review"}})
            return result(record,"review")
        payload={"user_id":record["user_id"],"plan_type":plan,"amount":record["amount_paise"]/100,"start_date":stamp.isoformat(),"end_date":end.isoformat(),"is_active":True,"payment_id":"cashfree:"+key,"created_at":stamp.isoformat(),**extra}
        link={"payment_id":"cashfree:"+key,"user_id":record["user_id"],"plan_type":plan,"amount":record["amount_paise"]/100,"start_date":stamp.isoformat(),"end_date":end.isoformat(),**extra}
    try:
        await target.update_one({"_id":record["reference"]},{"$setOnInsert":payload},upsert=True)
    except DuplicateKeyError:
        pass
    if not await target.find_one({"_id":record["reference"],**link},{"_id":1}):
        await coll.update_one({**scope,"status":"fulfilling"},{"$set":{"status":"paid_pending_review"}})
        return result(record,"review")
    await coll.update_one({**scope,"status":"fulfilling"},{"$set":{"status":"fulfilled"},"$unset":{"membership_open_owner":""}})
    record=await coll.find_one(scope)
    return result(record,"paid" if record["status"]=="fulfilled" else "review")

async def confirm_checkout(db,gateway,key,user):
    coll=db.cashfree_orders;scope={"_id":key,"user_id":user["sub"]}
    record=await coll.find_one(scope)
    if not record:raise HTTPException(404,"Checkout not found")
    if record["status"]=="fulfilled":return result(record,"paid")
    if record["status"] in ("paid_pending_review","payment_mismatch_review"):return result(record,"review")
    if record["status"] in ("paid_verified","fulfilling"):return await finish_verified(db,record)
    remote=await gateway.get_order(key)
    if remote.get("order_id")!=key:raise HTTPException(502,"Order not confirmed")
    remote_status=remote.get("order_status")
    if remote_status in ("EXPIRED","TERMINATED"):
        await coll.update_one({**scope,"status":"created"},{"$set":{"status":"closed"},"$unset":{"membership_open_owner":""}})
        record=await coll.find_one(scope)
        if record["status"] in ("paid_verified","fulfilling"):return await finish_verified(db,record)
        return result(record,"paid" if record["status"]=="fulfilled" else "review" if record["status"] in ("paid_pending_review","payment_mismatch_review") else "expired")
    if remote_status!="PAID":return result(record,"expired" if record["status"]=="closed" else "pending")
    stamp=now().isoformat()
    try:matches=remote.get("order_currency")=="INR" and paise(remote.get("order_amount"))==record["amount_paise"]
    except HTTPException:matches=False
    if not matches:
        await coll.update_one({**scope,"status":{"$in":["created","closed"]}},{"$set":{"status":"payment_mismatch_review","test_review_at":stamp}})
    elif record["status"]=="closed":
        # Late verified synthetic capture: preserve amount but no fresh obligation.
        await coll.update_one({**scope,"status":"closed"},{"$set":{"status":"paid_pending_review","test_verified_at":stamp}})
    else:
        await coll.update_one({**scope,"status":"created"},{"$set":{"status":"paid_verified","test_verified_at":stamp}})
    return await finish_verified(db,await coll.find_one(scope))
