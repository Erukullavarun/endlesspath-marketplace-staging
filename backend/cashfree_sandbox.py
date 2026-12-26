"""Sandbox-only Cashfree adapter. No real-money endpoint is used."""
import os
import re
from decimal import Decimal, DecimalException
import httpx
from fastapi import HTTPException

SANDBOX_BASE = "https://sandbox.cashfree.com/pg"
API_VERSION = "2025-01-01"
ORDER_ID = re.compile(r"ep_[a-f0-9]{32}")
MAX_AMOUNT_PAISE = 1_000_000_000

def paise(value):
    try:
        n=Decimal(str(value))*100
        if not n.is_finite() or n != n.to_integral_value() or not 100 <= n <= MAX_AMOUNT_PAISE: raise ValueError()
        return int(n)
    except (DecimalException, ValueError, TypeError, OverflowError):
        raise HTTPException(422,"Price must be between ₹1 and the supported checkout maximum, with at most two decimal places")

def configured():
    return bool(os.getenv("CASHFREE_SANDBOX_APP_ID") and os.getenv("CASHFREE_SANDBOX_SECRET"))

async def request(method,path,payload=None,key=None):
    valid = (method == "POST" and path == "/orders" and isinstance(payload,dict)
             and isinstance(payload.get("order_id"),str) and ORDER_ID.fullmatch(payload["order_id"])) or (
             method == "GET" and isinstance(path,str) and path.startswith("/orders/")
             and ORDER_ID.fullmatch(path[len("/orders/"):]) and payload is None)
    if not valid: raise HTTPException(422,"Invalid sandbox payment request")
    if not configured(): raise HTTPException(503,"Cashfree sandbox is not configured")
    headers={"x-client-id":os.environ["CASHFREE_SANDBOX_APP_ID"],"x-client-secret":os.environ["CASHFREE_SANDBOX_SECRET"],"x-api-version":API_VERSION}
    if key: headers["x-idempotency-key"]=key
    try:
        async with httpx.AsyncClient(timeout=15,follow_redirects=False,trust_env=False) as c:
            r=await c.request(method,SANDBOX_BASE+path,json=payload,headers=headers)
            r.raise_for_status()
            data=r.json()
            if not isinstance(data,dict): raise ValueError()
            return data
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,"Cashfree sandbox unavailable; try again")

async def create_order(payload,key):return await request("POST","/orders",payload,key)
async def get_order(order_id):
    if not isinstance(order_id,str) or not ORDER_ID.fullmatch(order_id):
        raise HTTPException(404,"Checkout not found")
    return await request("GET","/orders/"+order_id)
