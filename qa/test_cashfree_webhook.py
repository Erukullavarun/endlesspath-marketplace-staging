"""Local mock provider callbacks; no external payment requests."""
import base64,hashlib,hmac,json,secrets
import pytest
from test_functional import qa,run
from test_marketplace import gateway,start,confirm,headers

@pytest.fixture
def hook(gateway,monkeypatch):
    secret=secrets.token_hex(32);monkeypatch.setenv("CASHFREE_SANDBOX_SECRET",secret)
    return gateway,secret

def event(order,secret,kind="PAYMENT_SUCCESS_WEBHOOK"):
    raw=json.dumps({"type":kind,"data":{"order":{"order_id":order},"payment":{"payment_status":"SUCCESS"}}},separators=(",",":")).encode()
    timestamp="1798200000000"
    sig=base64.b64encode(hmac.new(secret.encode(),timestamp.encode()+raw,hashlib.sha256).digest()).decode()
    return raw,{"x-webhook-signature":sig,"x-webhook-timestamp":timestamp,"content-type":"application/json"}

def post(q,raw,h):return q.c.post("/api/cashfree/webhook",content=raw,headers=h)

def test_signed_callback_reconciles_and_fulfils_once(qa,hook):
    provider,secret=hook;o=start(qa);key=o["order_id"]
    provider[1].return_value={"order_id":key,"order_status":"PAID","order_amount":100,"order_currency":"INR"}
    raw,h=event(key,secret)
    assert post(qa,raw,h).json()["status"]=="paid"
    assert post(qa,raw,h).json()["status"]=="paid"
    assert run(qa.db.bookings.count_documents({"payment_order_id":key}))==1

def test_callback_requires_matching_provider_amount(qa,hook):
    provider,secret=hook;o=start(qa);key=o["order_id"]
    provider[1].return_value={"order_id":key,"order_status":"PAID","order_amount":200,"order_currency":"INR"}
    raw,h=event(key,secret)
    assert post(qa,raw,h).json()["status"]=="review"
    assert run(qa.db.cashfree_orders.find_one({"_id":key}))["status"]=="payment_mismatch_review"
    assert run(qa.db.bookings.count_documents({"payment_order_id":key}))==0

def test_callback_does_not_fulfil_pending_payment(qa,hook):
    provider,secret=hook;o=start(qa);key=o["order_id"]
    provider[1].return_value={"order_id":key,"order_status":"ACTIVE"}
    raw,h=event(key,secret,"PAYMENT_FAILED_WEBHOOK")
    assert post(qa,raw,h).json()["status"]=="pending"
    assert run(qa.db.bookings.count_documents({"payment_order_id":key}))==0

def test_callback_signature_required(qa,hook):
    provider,secret=hook;o=start(qa);key=o["order_id"];raw,h=event(key,secret)
    assert post(qa,raw,{}).status_code==400
    assert provider[1].await_count==0

def test_expired_checkout_not_fulfilled(qa,gateway):
    o=start(qa);key=o["order_id"];gateway[1].return_value={"order_id":key,"order_status":"EXPIRED"}
    assert confirm(qa,o).json()["status"]=="expired"
    assert run(qa.db.bookings.count_documents({"payment_order_id":key}))==0
    assert qa.c.get("/api/cashfree/checkouts",headers=headers(qa,"customer")).json()==[]

def test_sandbox_payments_not_real_revenue(qa,gateway):
    o=start(qa);key=o["order_id"]
    gateway[1].return_value={"order_id":key,"order_status":"PAID","order_amount":100,"order_currency":"INR"}
    assert confirm(qa,o).json()["status"]=="paid"
    stats=qa.c.get("/api/admin/stats",headers=headers(qa,"admin")).json()
    assert stats["total_revenue"]==0 and stats["sandbox_payment_total"]==100
