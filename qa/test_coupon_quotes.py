"""Synthetic authorization, server price and quote-only regression against real membership helper."""
from datetime import datetime, timezone, timedelta
import pytest
from test_functional import qa, run, h, LATER
import membership
import coupon_quotes
from uuid import uuid4

@pytest.fixture
def ready(qa,monkeypatch):
    for key,val in {"COUPON_QUOTE_QA_ENABLED":"1","ENDLESS_PATH_DEPLOYMENT":"preview","STAGING_MODE":"1","ENDLESSPATH_MEMBERSHIP_QA_FIXTURES_ENABLED":"1","CASHFREE_MODE":"off"}.items():monkeypatch.setenv(key,val)
    grant(qa,"advance")
    return qa

def grant(qa,plan,expired=False,origin="fictional_qa_fixture"):
    uid=str(qa.ids["customer"])
    run(qa.db.subscriptions.delete_many({"user_id":uid}))
    start=datetime.now(timezone.utc)-timedelta(days=220 if expired else 3)
    run(qa.db.subscriptions.insert_one({"user_id":uid,"plan_type":plan,"amount":membership.PLAN_AMOUNTS.get(plan,9900)/100,"start_date":start.isoformat(),"end_date":membership.six_months_after(start).isoformat(),"is_active":True,"membership_origin":origin,"payment_id":"fictional-membership-coupon-fixture"}))

def create(qa,token,**kw):
    data={"code":"TESTSAVE","discount_kind":"percentage_bps","discount_value":500,"expires_at":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),"max_uses":2,"audience":"paid",**kw}
    return qa.c.post("/api/admin/coupons",headers=h(token),json=data)

def activate(qa,token,code="TESTSAVE"):
    return qa.c.post("/api/admin/coupons/"+code+"/activate",headers=h(token),json={"confirmation":"ACTIVATE_QUOTE_ONLY"})

def quote(qa,token,**kw):
    return qa.c.post("/api/coupons/quote",headers=h(token),json={"code":"testsave","service_id":str(qa.service),**kw})

def prepared(qa,**kw):
    a,c=qa.token("admin"),qa.token("customer")
    assert create(qa,a,**kw).status_code==201
    assert activate(qa,a,kw.get("code","TESTSAVE")).status_code==200
    return a,c

def test_default_off_and_production(ready,monkeypatch):
    a,c=ready.token("admin"),ready.token("customer")
    for envs in [{"COUPON_QUOTE_QA_ENABLED":"0"},{"COUPON_QUOTE_QA_ENABLED":"1","ENDLESS_PATH_DEPLOYMENT":"production"},{"ENDLESS_PATH_DEPLOYMENT":"preview","STAGING_MODE":"0"}]:
        for k,v in envs.items():monkeypatch.setenv(k,v)
        assert create(ready,a).status_code==403
        assert quote(ready,c).status_code==403
        assert ready.c.get("/api/coupons/capability",headers=h(c)).json()["quote_enabled"] is False

def test_role_authorization_and_deliberate_activation(ready):
    a,c,p=ready.token("admin"),ready.token("customer"),ready.token("provider")
    assert ready.c.get("/api/admin/coupons").status_code==401
    assert create(ready,c).status_code==403 and create(ready,p).status_code==403
    assert quote(ready,a).status_code==403 and quote(ready,p).status_code==403
    assert create(ready,a).json()["active"] is False
    assert quote(ready,c).status_code==409
    assert activate(ready,c).status_code==403
    assert ready.c.post("/api/admin/coupons/TESTSAVE/activate",headers=h(a),json={"confirmation":"YES"}).status_code==422
    assert activate(ready,a).json()["active"] is True
    assert activate(ready,a).json()["active"] is True
    assert create(ready,a).status_code==409
    assert ready.c.post("/api/admin/coupons/TESTSAVE/deactivate",headers=h(a),json={"confirmation":"DEACTIVATE_QUOTE_ONLY"}).json()["active"] is False
    assert quote(ready,c).status_code==409

def test_authoritative_integer_projection_no_side_effects(ready):
    _,c=prepared(ready)
    before={name:run(ready.db[name].count_documents({})) for name in ["bookings","payments","cashfree_orders","cashfree_live_orders","coupon_redemptions"]}
    for _ in range(2):
        r=quote(ready,c)
        assert r.status_code==200,r.text
        d=r.json()
        assert r.headers["cache-control"]=="no-store"
        assert d["listed_amount_paise"]==10000 and d["discount_paise"]==500
        assert d["projected_customer_amount_paise"]==9500 and d["proposed_partner_share_paise"]==9000
        assert d["proposed_net_commission_paise"]==500 and d["redeemable"] is False
    assert before=={name:run(ready.db[name].count_documents({})) for name in before}
    assert quote(ready,c,amount_paise=1).status_code==422
    assert quote(ready,c,discount_value=99).status_code==422

def test_over_discount_expiry_fixed_and_invalid_codes(ready):
    a,c=prepared(ready,discount_kind="fixed_paise",discount_value=1001)
    assert quote(ready,c).status_code==409
    assert create(ready,a,code="EXCESS",discount_value=1001).status_code==422
    assert create(ready,a,code="EXPIRED",expires_at=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()).status_code==422
    assert create(ready,a,code="BAD!",discount_value=5).status_code==422
    assert create(ready,a,code="FIXED",discount_kind="fixed_paise",discount_value=1000).status_code==201
    assert activate(ready,a,"FIXED").status_code==200
    assert quote(ready,c,code="FIXED").json()["discount_paise"]==1000
    run(ready.db.coupon_quotes.update_one({"_id":"FIXED"},{"$set":{"expires_at":"2000-01-01T00:00:00+00:00"}}))
    assert quote(ready,c,code="FIXED").status_code==409

def test_membership_and_audience_fail_closed(ready):
    a,c=prepared(ready,audience="elite")
    assert quote(ready,c).status_code==409
    grant(ready,"elite")
    assert quote(ready,c).status_code==200
    grant(ready,"elite",expired=True)
    assert quote(ready,c).status_code==403
    grant(ready,"elite",origin="unverified")
    assert quote(ready,c).status_code==403
    run(ready.db.subscriptions.delete_many({}))
    assert ready.c.get("/api/coupons/capability",headers=h(c)).json()["quote_enabled"] is False
    assert quote(ready,c).status_code==403

def test_usage_limits_and_own_duplicate(ready):
    _,c=prepared(ready)
    run(ready.db.coupon_redemptions.insert_one({"coupon_code":"TESTSAVE","customer_id":str(ready.ids["customer"]),"status":"redeemed"}))
    assert quote(ready,c).status_code==409
    run(ready.db.coupon_redemptions.delete_many({}))
    for subject in ["fictional-one","fictional-two"]:
        run(ready.db.coupon_redemptions.insert_one({"coupon_code":"TESTSAVE","customer_id":subject,"status":"redeemed"}))
    assert quote(ready,c).status_code==409

def test_old_booking_and_checkout_never_accept_coupon(ready):
    _,c=prepared(ready)
    booking={"service_id":str(ready.service),"scheduled_date":LATER,"coupon_code":"TESTSAVE"}
    for mode in [None,"cash"]:
        assert ready.c.post("/api/bookings",headers=h(c),json={**booking,"payment_method":mode}).status_code==422
    assert ready.c.post("/api/cashfree/checkout",headers=h(c),json={"request_id":str(uuid4()),"kind":"booking",**booking}).status_code==422
    assert run(ready.db.cashfree_orders.count_documents({}))==0
    assert run(ready.db.bookings.count_documents({}))==1
    assert not ready.razorpay_client if hasattr(ready,"razorpay_client") else True

def test_server_price_change_and_unavailable_partner(ready):
    _,c=prepared(ready)
    run(ready.db.services.update_one({"_id":ready.service},{"$set":{"price":123.45}}))
    assert quote(ready,c).json()["listed_amount_paise"]==12345
    run(ready.db.services.update_one({"_id":ready.service},{"$set":{"is_active":False}}))
    assert quote(ready,c).status_code==404

def test_rounding_floor_and_funding_constraint():
    result=coupon_quotes.projection(59999,{"discount_kind":"percentage_bps","discount_value":1000})
    assert result["discount_paise"]==5999
    assert result["proposed_gross_commission_paise"]==6000
    assert result["proposed_partner_share_paise"]==53999
    assert result["proposed_net_commission_paise"]==1
