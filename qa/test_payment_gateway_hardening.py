"""Local isolated regression; all HTTP transport and gateway orders simulated."""
from uuid import uuid4
import json
import httpx
import pytest
from fastapi import HTTPException
from test_functional import qa,run,LATER
from test_marketplace import gateway,headers
import cashfree_sandbox as sandbox
import commission
import coupon_quotes

ORDER='ep_'+'a'*32

def mock_http(monkeypatch,response):
    calls=[];options=[]
    real=httpx.AsyncClient
    def handler(req):
        calls.append(req)
        return response(req)
    def factory(**kwargs):
        options.append(kwargs)
        return real(transport=httpx.MockTransport(handler),**kwargs)
    monkeypatch.setattr(sandbox.httpx,"AsyncClient",factory)
    monkeypatch.setenv("CASHFREE_SANDBOX_APP_ID","fictional-local-test-id")
    monkeypatch.setenv("CASHFREE_SANDBOX_SECRET","fictional-local-test-secret")
    return calls,options

def test_adapter_exact_https_mock_scope_and_api_version(monkeypatch):
    calls,options=mock_http(monkeypatch,lambda req:httpx.Response(200,json={"order_id":ORDER,"payment_session_id":"fictional-test-session"}))
    body={"order_id":ORDER,"order_amount":1,"order_currency":"INR"}
    assert run(sandbox.create_order(body,"fictional-idempotency"))["order_id"]==ORDER
    assert run(sandbox.get_order(ORDER))["order_id"]==ORDER
    assert len(calls)==2
    assert str(calls[0].url)=="https://sandbox.cashfree.com/pg/orders"
    assert str(calls[1].url)=="https://sandbox.cashfree.com/pg/orders/"+ORDER
    assert calls[0].headers["x-api-version"]=="2025-01-01"
    assert calls[0].headers["x-idempotency-key"]=="fictional-idempotency"
    assert calls[0].headers["x-client-id"]=="fictional-local-test-id"
    assert all(o["follow_redirects"] is False and o["trust_env"] is False for o in options)
    assert json.loads(calls[0].content)==body

@pytest.mark.parametrize("payload",[[],None,"malformed",42])
def test_adapter_non_object_response_returns_safe_502(monkeypatch,payload):
    calls,_=mock_http(monkeypatch,lambda req:httpx.Response(200,json=payload))
    with pytest.raises(HTTPException) as error:run(sandbox.get_order(ORDER))
    assert error.value.status_code==502 and len(calls)==1

def test_adapter_redirect_is_never_followed(monkeypatch):
    calls,_=mock_http(monkeypatch,lambda req:httpx.Response(302,headers={"location":"https://example.invalid/redirect"}))
    with pytest.raises(HTTPException) as error:run(sandbox.get_order(ORDER))
    assert error.value.status_code==502 and len(calls)==1

@pytest.mark.parametrize("order",["epl_"+"a"*32,"ep_../../orders","ep_abc?x=1","https://example.invalid"])
def test_adapter_refuses_non_sandbox_id_before_transport(monkeypatch,order):
    calls,_=mock_http(monkeypatch,lambda req:httpx.Response(200,json={}))
    with pytest.raises(HTTPException) as error:run(sandbox.get_order(order))
    assert error.value.status_code==404
    with pytest.raises(HTTPException) as error:run(sandbox.create_order({"order_id":order},"fake"))
    assert error.value.status_code==422 and not calls

@pytest.mark.parametrize("value",[0.99,0,True,"1.001","NaN","Infinity","1E+999999999",10_000_001])
def test_checkout_price_bounds(value):
    with pytest.raises(HTTPException) as error:sandbox.paise(value)
    assert error.value.status_code==422

def test_checkout_bounds_and_rounding_same_canonical_split():
    assert sandbox.paise("1.00")==100 and sandbox.paise(10_000_000)==1_000_000_000
    for gross in (100,105,109,59999,999999999):
        quote=coupon_quotes.projection(gross,{"discount_kind":"percentage_bps","discount_value":1000})
        split=commission.calculate(gross)
        assert quote["proposed_gross_commission_paise"]==split["platform_paise"]
        assert quote["proposed_partner_share_paise"]==split["partner_paise"]
        assert quote["discount_paise"]<=gross//10
        assert quote["projected_customer_amount_paise"]==quote["proposed_partner_share_paise"]+quote["proposed_net_commission_paise"]
        assert quote["redeemable"] is False
    with pytest.raises(HTTPException):coupon_quotes.projection(105,{"discount_kind":"fixed_paise","discount_value":11})

def start(q):
    r=q.c.post("/api/cashfree/checkout",headers=headers(q,"customer"),json={"request_id":str(uuid4()),"kind":"booking","service_id":str(q.service),"scheduled_date":LATER})
    assert r.status_code==200,r.text
    return r.json()["order_id"]

def confirm(q,key):
    return q.c.post("/api/cashfree/checkout/"+key+"/confirm",headers=headers(q,"customer"))

def paid(key):
    return {"order_id":key,"order_currency":"INR","order_amount":100,"order_status":"PAID"}

def test_verified_order_malformed_local_booking_held_review(qa,gateway):
    key=start(qa);gateway[1].return_value=paid(key)
    run(qa.db.cashfree_orders.update_one({"_id":key},{"$set":{"booking.price":1}}))
    assert confirm(qa,key).json()["status"]=="review"
    assert run(qa.db.bookings.count_documents({"payment_order_id":key}))==0

def test_verified_order_collision_wrong_provider_never_reports_paid(qa,gateway):
    key=start(qa);gateway[1].return_value=paid(key)
    order=run(qa.db.cashfree_orders.find_one({"_id":key}))
    run(qa.db.bookings.insert_one({"_id":order["reference"],"payment_order_id":key,"payment_mode":"cashfree_sandbox","customer_id":order["user_id"],"provider_id":"fictional-other-provider","service_id":str(qa.service),"price":100,"payment_status":"paid"}))
    assert confirm(qa,key).json()["status"]=="review"
    assert run(qa.db.bookings.count_documents({"payment_order_id":key}))==1
    assert run(qa.db.bookings.find_one({"_id":order["reference"]}))["provider_id"]=="fictional-other-provider"

def test_missing_staged_keys_disable_without_provider_call(qa,monkeypatch):
    monkeypatch.setenv("CASHFREE_MODE","sandbox")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.delenv("CASHFREE_SANDBOX_APP_ID",raising=False)
    monkeypatch.delenv("CASHFREE_SANDBOX_SECRET",raising=False)
    def never(*a,**k):raise AssertionError("Must not contact gateway")
    monkeypatch.setattr(sandbox.httpx,"AsyncClient",never)
    assert qa.c.get("/api/cashfree/config").json()=={"mode":"disabled","booking":False,"subscription":False}
    r=qa.c.post("/api/cashfree/checkout",headers=headers(qa,"customer"),json={"request_id":str(uuid4()),"kind":"booking","service_id":str(qa.service),"scheduled_date":LATER})
    assert r.status_code==503
    assert run(qa.db.cashfree_orders.count_documents({}))==0
