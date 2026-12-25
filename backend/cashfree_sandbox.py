"""Sandbox-only Cashfree adapter. No real-money endpoint is used."""
import os
from decimal import Decimal, InvalidOperation
import httpx
from fastapi import HTTPException

def paise(value):
    try:
        n=Decimal(str(value))*100
        if not n.is_finite() or n != n.to_integral_value() or n<100: raise ValueError()
        return int(n)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise HTTPException(422,"Price must be at least ₹1, with at most two decimal places")

def configured():
    return bool(os.getenv("CASHFREE_SANDBOX_APP_ID") and os.getenv("CASHFREE_SANDBOX_SECRET"))

async def request(method,path,payload=None,key=None):
    if not configured(): raise HTTPException(503,"Cashfree sandbox is not configured")
    headers={"x-client-id":os.environ["CASHFREE_SANDBOX_APP_ID"],"x-client-secret":os.environ["CASHFREE_SANDBOX_SECRET"],"x-api-version":"2025-01-01"}
    if key: headers["x-idempotency-key"]=key
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r=await c.request(method,"https://sandbox.cashfree.com/pg"+path,json=payload,headers=headers)
            r.raise_for_status()
            return r.json()
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,"Cashfree sandbox unavailable; try again")

async def create_order(payload,key):return await request("POST","/orders",payload,key)
async def get_order(order_id):return await request("GET","/orders/"+order_id)
