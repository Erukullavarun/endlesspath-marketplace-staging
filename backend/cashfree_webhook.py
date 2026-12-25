"""Sandbox-only payment callbacks. Every accepted event is authenticated and reconciled."""
import base64
import hashlib
import hmac
import json
import os
import re
from fastapi import HTTPException
from cashfree_checkout import confirm_checkout

MAX_BODY=64*1024

async def handle(db,gateway,raw,signature,timestamp):
    secret=os.getenv("CASHFREE_SANDBOX_SECRET","")
    if not secret or not gateway.configured():
        raise HTTPException(503,"Cashfree sandbox is not configured")
    if not signature or not timestamp or not re.fullmatch(r"[0-9]{10,16}",timestamp) or len(raw)>MAX_BODY:
        raise HTTPException(400,"Invalid webhook")
    expected=base64.b64encode(hmac.new(secret.encode(),timestamp.encode()+raw,hashlib.sha256).digest()).decode()
    if not hmac.compare_digest(expected,signature):
        raise HTTPException(401,"Webhook verification failed")
    try:
        event=json.loads(raw)
        kind=event["type"]
        order=event["data"]["order"]["order_id"]
    except (TypeError,KeyError,ValueError):
        raise HTTPException(400,"Invalid webhook")
    if not isinstance(order,str) or not re.fullmatch(r"ep_[a-f0-9]{32}",order):
        return {"received":True,"status":"ignored"}
    if kind not in ("PAYMENT_SUCCESS_WEBHOOK","PAYMENT_FAILED_WEBHOOK","PAYMENT_USER_DROPPED_WEBHOOK"):
        return {"received":True,"status":"ignored"}
    record=await db.cashfree_orders.find_one({"_id":order})
    if not record:
        return {"received":True,"status":"ignored"}
    # Never trust payment data in events alone. Confirm the current order directly
    # against the sandbox API, including its immutable local amount and currency.
    result=await confirm_checkout(db,gateway,order,{"sub":record["user_id"]})
    return {"received":True,"status":result["status"]}
