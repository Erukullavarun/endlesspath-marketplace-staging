"""Fictional isolated ₹1 sandbox/order state regression. No merchant calls."""
from datetime import datetime, timezone, timedelta
from uuid import uuid4
import pytest
from bson import ObjectId
from test_functional import qa, run, LATER
from test_marketplace import gateway,headers
from test_cashfree_webhook import event,post
import cashfree_checkout as checkout

def seed_one(q):
    run(q.db.services.update_one({"_id":q.service},{"$set":{"price":1.0}}))
def eligibility(q):
    return q.c.get("/api/cashfree/eligibility/"+str(q.service),headers=headers(q,"customer"))
def payload(q,**extra):
    return {"request_id":str(uuid4()),"kind":"booking","service_id":str(q.service),"scheduled_date":LATER,"expected_amount_paise":100,**extra}
def create(q,body):
    return q.c.post("/api/cashfree/checkout",headers=headers(q,"customer"),json=body)
def confirm(q,key):
    return q.c.post("/api/cashfree/checkout/"+key+"/confirm",headers=headers(q,"customer"))
def resume(q,key):
    return q.c.post("/api/cashfree/checkout/"+key+"/resume",headers=headers(q,"customer"))
def order(q,key):
    return run(q.db.cashfree_orders.find_one({"_id":key}))
def count(q,key):
    return run(q.db.bookings.count_documents({"payment_order_id":key}))

def test_one_rupee_provider_quote_and_signed_webhook_duplicate_once(qa,gateway,monkeypatch):
    seed_one(qa)
    assert eligibility(qa).json()=={"allowed":True,"mode":"sandbox","amount_paise":100}
    body=payload(qa,price=9999,amount=9999)
    r=create(qa,body);assert r.status_code==200,r.text
    key=r.json()["order_id"]
    assert gateway[0].call_args.args[0]["order_amount"]==1.0
    assert order(qa,key)["amount_paise"]==100
    gateway[1].return_value={"order_id":key,"order_amount":1,"order_currency":"INR","order_status":"PAID"}
    secret="fictional-webhook-test-key";monkeypatch.setenv("CASHFREE_SANDBOX_SECRET",secret)
    raw,h=event(key,secret)
    assert post(qa,raw,h).json()["status"]=="paid"
    assert post(qa,raw,h).json()["status"]=="paid"
    assert confirm(qa,key).json()["status"]=="paid"
    assert create(qa,body).json()["status"]=="paid"
    assert gateway[0].await_count==1 and count(qa,key)==1
    b=run(qa.db.bookings.find_one({"payment_order_id":key}))
    assert b["price"]==1 and b["payment_mode"]=="cashfree_sandbox"
    stats=qa.c.get("/api/admin/stats",headers=headers(qa,"admin")).json()
    assert stats["total_revenue"]==0 and stats["sandbox_payment_total"]==1

def test_disagreeing_quote_no_gateway_or_record(qa,gateway):
    seed_one(qa)
    r=create(qa,payload(qa,expected_amount_paise=500))
    assert r.status_code==409 and gateway[0].await_count==0
    assert run(qa.db.cashfree_orders.count_documents({}))==0

def test_sandbox_service_customer_eligibility_fail_closed(qa,gateway):
    seed_one(qa)
    run(qa.db.services.update_one({"_id":qa.service},{"$set":{"price":0.99}}))
    assert not eligibility(qa).json()["allowed"]
    assert create(qa,payload(qa)).status_code==422
    seed_one(qa)
    run(qa.db.provider_profiles.update_one({"user_id":str(qa.ids["provider"])},{"$set":{"status":"blocked"}}))
    assert not eligibility(qa).json()["allowed"]
    assert create(qa,payload(qa)).status_code==409
    assert gateway[0].await_count==0
    assert qa.c.get("/api/cashfree/eligibility/"+str(qa.service),headers=headers(qa,"provider")).json()=={"allowed":False}

def test_same_key_reconciliation_no_second_order_after_sdk_timeout(qa,gateway):
    seed_one(qa);body=payload(qa)
    first=create(qa,body).json();key=first["order_id"]
    gateway[1].return_value={"order_id":key,"order_status":"ACTIVE"}
    assert create(qa,body).json()==first and gateway[0].await_count==1
    gateway[1].return_value={"order_id":key,"order_amount":1,"order_currency":"INR","order_status":"PAID"}
    replay=create(qa,body).json()
    assert replay["status"]=="paid" and "payment_session_id" not in replay
    assert count(qa,key)==1 and gateway[0].await_count==1

@pytest.mark.parametrize("amount,currency",[(2,"INR"),(1,"USD"),("bad","INR")])
def test_mismatch_review_cannot_be_reopened_or_fulfilled(qa,gateway,amount,currency):
    seed_one(qa);body=payload(qa);key=create(qa,body).json()["order_id"]
    gateway[1].return_value={"order_id":key,"order_amount":amount,"order_currency":currency,"order_status":"PAID"}
    assert confirm(qa,key).json()["status"]=="review"
    assert order(qa,key)["status"]=="payment_mismatch_review" and count(qa,key)==0
    items=qa.c.get("/api/cashfree/checkouts",headers=headers(qa,"customer")).json()
    assert items[0]["can_resume"] is False and items[0]["can_check"] is True
    assert resume(qa,key).status_code==404
    assert create(qa,body).json()["status"]=="review"
    gateway[1].return_value={"order_id":key,"order_amount":1,"order_currency":"INR","order_status":"PAID"}
    assert confirm(qa,key).json()["status"]=="review"
    assert count(qa,key)==0 and gateway[0].await_count==1

def test_expiry_then_late_capture_held_review(qa,gateway):
    seed_one(qa);body=payload(qa);key=create(qa,body).json()["order_id"]
    gateway[1].return_value={"order_id":key,"order_status":"EXPIRED"}
    assert confirm(qa,key).json()["status"]=="expired"
    assert create(qa,body).json()["status"]=="expired" and count(qa,key)==0
    gateway[1].return_value={"order_id":key,"order_amount":1,"order_currency":"INR","order_status":"PAID"}
    assert confirm(qa,key).json()["status"]=="review"
    assert order(qa,key)["status"]=="paid_pending_review" and count(qa,key)==0

def test_failed_attempt_pending_recover_existing_order(qa,gateway,monkeypatch):
    seed_one(qa);body=payload(qa);key=create(qa,body).json()["order_id"]
    secret="fictional-webhook-key";monkeypatch.setenv("CASHFREE_SANDBOX_SECRET",secret)
    raw,h=event(key,secret,"PAYMENT_FAILED_WEBHOOK")
    gateway[1].return_value={"order_id":key,"order_status":"ACTIVE"}
    assert post(qa,raw,h).json()["status"]=="pending"
    assert count(qa,key)==0
    assert resume(qa,key).json()["order_id"]==key and gateway[0].await_count==1
    raw,h=event(key,secret)
    modified=raw+b" "
    assert post(qa,modified,h).status_code==401
    assert count(qa,key)==0

def test_verified_record_resumes_fulfilment_after_interruption(qa,gateway):
    seed_one(qa);body=payload(qa);key=create(qa,body).json()["order_id"]
    run(qa.db.cashfree_orders.update_one({"_id":key},{"$set":{"status":"paid_verified","test_verified_at":datetime.now(timezone.utc).isoformat()}}))
    assert confirm(qa,key).json()["status"]=="paid"
    assert confirm(qa,key).json()["status"]=="paid"
    assert count(qa,key)==1 and gateway[1].await_count==0
