from datetime import datetime, timezone, timedelta
from typing import Literal, Optional
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, Field
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from cashfree_sandbox import paise
from account_deletion import ensure_no_pending_request
import provider_access
import secrets
import os
from urllib.parse import urlsplit

PLAN={"monthly":9900,"yearly":119900}
class CheckoutRequest(BaseModel):
    request_id: UUID
    kind: Literal["booking","subscription"]
    plan: Optional[Literal["monthly","yearly"]]=None
    service_id: Optional[str]=None
    scheduled_date: Optional[str]=None
    notes: Optional[str]=Field(default=None,max_length=2000)
    service_address: Optional[str]=Field(default=None,max_length=500)
    accepted_policy_version: Optional[str]=Field(default=None,max_length=80)

def now():return datetime.now(timezone.utc)
def oid(v):return ObjectId(v) if ObjectId.is_valid(v) else v

async def create_checkout(db,gateway,data,user):
    if user["role"]!="customer":raise HTTPException(403,"Customer access required")
    if not gateway.configured():raise HTTPException(503,"Cashfree sandbox is not configured")
    # A previously-created session is still verifiable, but must not be reopened
    # to authorize a new test payment after a deletion request.
    await ensure_no_pending_request(db,user["sub"])
    key="ep_"+data.request_id.hex
    payload=data.model_dump(mode="json",exclude={"accepted_policy_version"})
    record=await db.cashfree_orders.find_one({"_id":key,"user_id":user["sub"]})
    if record:
        if record["request"]!=payload:raise HTTPException(409,"Start a new checkout for changed details")
        if record.get("kind")=="booking":
            provider_id=record.get("booking",{}).get("provider_id")
            if not provider_id:raise HTTPException(409,"Existing booking requires review")
            await ensure_no_pending_request(db,provider_id,provider=True)
            await provider_access.require_active_approved(db,provider_id,customer_context=True)
        if record.get("session"):return {"order_id":key,"payment_session_id":record["session"],"mode":"sandbox"}
    else:
        customer=await db.users.find_one({"_id":oid(user["sub"])})
        if not customer:raise HTTPException(404,"Account unavailable")
        record={"_id":key,"user_id":user["sub"],"kind":data.kind,"request":payload,"status":"created","created_at":now().isoformat(),"reference":ObjectId()}
        if data.kind=="booking":
            svc=await db.services.find_one({"_id":oid(data.service_id or "")})
            if not svc or not svc.get("is_active",True):raise HTTPException(404,"Service unavailable")
            await ensure_no_pending_request(db, svc["provider_id"], provider=True)
            await provider_access.require_active_approved(db,svc["provider_id"],customer_context=True)
            try:
                dt=datetime.fromisoformat((data.scheduled_date or "").replace("Z","+00:00"))
                if dt.tzinfo is None or dt<=now():raise ValueError()
            except (ValueError,TypeError):raise HTTPException(422,"Select a future booking time")
            record["amount_paise"]=paise(svc["price"])
            record["booking"]={"customer_id":user["sub"],"customer_name":customer["full_name"],"provider_id":svc["provider_id"],"provider_name":svc["provider_name"],"service_id":str(svc["_id"]),"service_title":svc["title"],"scheduled_date":dt.isoformat(),"notes":data.notes,"service_address":data.service_address,"price":svc["price"],"tracking_reference":"EP-"+secrets.token_hex(6).upper()}
        else:
            if data.plan not in PLAN:raise HTTPException(422,"Select a subscription plan")
            record["plan"]=data.plan
            record["amount_paise"]=PLAN[data.plan]
        record["customer_details"]={"customer_id":user["sub"],"customer_name":customer["full_name"],"customer_email":customer["email"],"customer_phone":customer["phone"]}
        try:await db.cashfree_orders.insert_one(record)
        except DuplicateKeyError:raise HTTPException(409,"Checkout is being prepared; retry")
    await ensure_no_pending_request(db,user["sub"])
    if record["kind"]=="booking":
        await ensure_no_pending_request(db,record["booking"]["provider_id"],provider=True)
        await provider_access.require_active_approved(db,record["booking"]["provider_id"],customer_context=True)
    order_payload={"order_id":key,"order_amount":record["amount_paise"]/100,"order_currency":"INR","customer_details":record["customer_details"]}
    notify=os.getenv("CASHFREE_SANDBOX_WEBHOOK_URL","")
    if notify:
        u=urlsplit(notify)
        if u.scheme!="https" or not u.hostname or u.path!="/api/cashfree/webhook" or u.query or u.fragment or u.username:
            raise HTTPException(503,"Sandbox webhook URL is invalid")
        order_payload["order_meta"]={"notify_url":notify}
    order=await gateway.create_order(order_payload,str(data.request_id))
    if order.get("order_id")!=key or not order.get("payment_session_id"):raise HTTPException(502,"Checkout session not returned")
    await db.cashfree_orders.update_one({"_id":key},{"$set":{"session":order["payment_session_id"]}})
    return {"order_id":key,"payment_session_id":order["payment_session_id"],"mode":"sandbox"}

async def confirm_checkout(db,gateway,key,user):
    record=await db.cashfree_orders.find_one({"_id":key,"user_id":user["sub"]})
    if not record:raise HTTPException(404,"Checkout not found")
    result={"status":"paid","kind":record["kind"],"reference_id":str(record["reference"])}
    if record["status"]=="fulfilled":return result
    if record["status"]=="paid_pending_review":return {"status":"review","kind":record["kind"],"mode":"sandbox","detail":"Sandbox payment recorded; booking requires support review. No real money collected."}
    remote=await gateway.get_order(key)
    if remote.get("order_id")!=key:raise HTTPException(502,"Order not confirmed")
    remote_status=remote.get("order_status")
    if remote_status in ("EXPIRED","TERMINATED"):
        await db.cashfree_orders.update_one({"_id":key,"status":"created"},{"$set":{"status":"closed"}})
        return {"status":"expired","kind":record["kind"]}
    if remote_status!="PAID":return {"status":"pending","kind":record["kind"]}
    if remote.get("order_currency")!="INR" or paise(remote.get("order_amount"))!=record["amount_paise"]:raise HTTPException(409,"Order needs manual review")
    stamp=now()
    if record["kind"]=="booking":
        if not await provider_access.active_approved(db,record["booking"]["provider_id"]):
            # Preserve the verified synthetic order, do not create new work or
            # misrepresent it as fulfilled. An existing booking is never erased.
            existing=await db.bookings.find_one({"_id":record["reference"]},{"_id":1})
            if not existing:
                await db.cashfree_orders.update_one({"_id":key,"status":{"$ne":"fulfilled"}},{"$set":{"status":"paid_pending_review","test_verified_at":stamp.isoformat()}})
                return {"status":"review","kind":"booking","mode":"sandbox","detail":"Sandbox payment recorded; booking requires support review. No real money collected."}
        booking={**record["booking"],"status":"pending","created_at":stamp.isoformat(),"completed_at":None,"payment_status":"paid","payment_mode":"cashfree_sandbox","payment_order_id":key,"timeline":[{"status":"pending","at":stamp.isoformat()}]}
        await db.bookings.update_one({"_id":record["reference"]},{"$setOnInsert":booking},upsert=True)
    else:
        sub={"user_id":record["user_id"],"plan_type":record["plan"],"amount":record["amount_paise"]/100,"start_date":stamp.isoformat(),"end_date":(stamp+timedelta(days=30 if record["plan"]=="monthly" else 365)).isoformat(),"is_active":True,"payment_id":"cashfree:"+key,"created_at":stamp.isoformat()}
        await db.subscriptions.update_one({"_id":record["reference"]},{"$setOnInsert":sub},upsert=True)
    await db.cashfree_orders.update_one({"_id":key},{"$set":{"status":"fulfilled"}})
    return result
