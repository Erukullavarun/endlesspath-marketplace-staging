"""Fictional local regressions for active/approved provider boundary."""
import pytest
from bson import ObjectId
from uuid import uuid4
from test_functional import qa, run, h, LATER
from test_marketplace import gateway
import server

@pytest.fixture
def q(qa):
    qa.tokens={role:h(qa.token(role)) for role in ("customer","provider","admin")}
    return qa

def create(q,**extra):
    return q.c.post("/api/bookings",headers=q.tokens["customer"],json={"service_id":str(q.service),"scheduled_date":LATER,"service_address":"Fictional private address","notes":"Fictional private notes",**extra})
def booking(q,**extra):
    r=create(q,**extra);assert r.status_code==200,r.text;return r.json()
def status(q,b,new,role="provider"):
    return q.c.patch("/api/bookings/"+b["id"]+"/status",headers=q.tokens[role],json={"status":new})
def approval(q,new):
    r=q.c.patch("/api/admin/providers/"+str(q.ids["provider"])+"/status",params={"status":new},headers=q.tokens["admin"]);assert r.status_code==200,r.text
def view(q,b,role="provider"):
    response=q.c.get("/api/bookings/"+role+"/me",headers=q.tokens[role])
    assert response.status_code==200,response.text
    return next(row for row in response.json() if row["id"]==b["id"])
def stored(q,b):
    return run(q.db.bookings.find_one({"_id":ObjectId(b["id"])}))
def manual(q,b):
    return q.c.put("/api/bookings/"+b["id"]+"/location",headers=q.tokens["provider"],json={"latitude":0.123,"longitude":0.456,"consent":True})
def gps_start(q,b):
    return q.c.post("/api/bookings/"+b["id"]+"/live-location/start",headers=q.tokens["provider"],json={"consent":True,"precision":"precise"})

@pytest.mark.parametrize("revoked",["pending","rejected","blocked"])
def test_nonapproved_partner_cannot_take_work_or_view_sensitive_customer_data(q,revoked,monkeypatch):
    monkeypatch.setenv("FOREGROUND_GPS_ENABLED","1")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("STAGING_MODE","1")
    pending=booking(q)
    travelling=booking(q)
    assert status(q,travelling,"accepted").status_code==200
    assert status(q,travelling,"on_the_way").status_code==200
    assert manual(q,travelling).status_code==200
    gps=gps_start(q,travelling);assert gps.status_code==200,gps.text
    session=gps.json()["session_id"]
    pin={"latitude":0.123456,"longitude":0.654321,"accuracy_m":10,"consent":True,"expected_provider_id":str(q.ids["provider"])}
    assert q.c.put("/api/bookings/"+travelling["id"]+"/job-pin",headers=q.tokens["customer"],json=pin).status_code==200
    assert q.c.put("/api/bookings/"+travelling["id"]+"/live-location",headers=q.tokens["provider"],json={"latitude":0.123456,"longitude":0.654321,"accuracy_m":10,"consent":True,"session_id":session}).status_code==200
    approval(q,revoked)
    assert status(q,pending,"accepted").status_code==403
    assert status(q,pending,"rejected").status_code==403
    assert status(q,travelling,"in_progress").status_code==403
    assert status(q,travelling,"cancelled").status_code==403
    assert manual(q,travelling).status_code==403
    assert gps_start(q,travelling).status_code==403
    assert q.c.put("/api/bookings/"+travelling["id"]+"/live-location",headers=q.tokens["provider"],json={"latitude":0.123456,"longitude":0.654321,"accuracy_m":10,"consent":True,"session_id":session}).status_code==403
    assert q.c.put("/api/bookings/"+travelling["id"]+"/job-pin",headers=q.tokens["customer"],json=pin).status_code==409
    assert run(q.db.booking_job_pins.count_documents({}))==0 and run(q.db.booking_tracking_points.count_documents({}))==0
    row=view(q,travelling)
    assert row["provider_work_allowed"] is False and row["provider_access_restricted"] is True
    assert row["customer_id"]=="" and row["customer_name"]=="Customer details restricted"
    assert row["service_address"] is None and row["notes"] is None and row["provider_location"] is None and row["customer_job_pin"] is None
    assert row["provider_live_location"] is None and row["price"]==100
    c=view(q,travelling,"customer");assert c["assigned_provider_available"] is False and c["provider_location"] is None
    assert c["customer_job_pin"] is None and c["provider_live_location"] is None
    assert stored(q,travelling)["status"]=="on_the_way" and stored(q,travelling)["payment_status"]=="unpaid"
    assert q.c.get("/api/services").json()==[]
    assert all(x["service_count"]==0 for x in q.c.get("/api/categories").json())
    before=q.c.get("/api/auth/me",headers=q.tokens["customer"]).json()["credits"]
    assert create(q).status_code==409 and create(q,payment_method="cash").status_code==409
    assert q.c.get("/api/auth/me",headers=q.tokens["customer"]).json()["credits"]==before
    # Admin may resolve an unpaid existing obligation, never silently on block.
    assert status(q,pending,"cancelled","admin").status_code==200

def test_inactive_provider_token_revoked_and_catalogue_unavailable(q):
    b=booking(q)
    run(q.db.users.update_one({"_id":q.ids["provider"]},{"$set":{"is_active":False}}))
    assert q.c.get("/api/bookings/provider/me",headers=q.tokens["provider"]).status_code==401
    assert status(q,b,"accepted").status_code==401
    assert q.c.get("/api/services").json()==[]
    assert create(q).status_code==409
    assert view(q,b,"customer")["assigned_provider_available"] is False
    r=q.c.patch("/api/admin/providers/"+str(q.ids["provider"])+"/status",params={"status":"approved"},headers=q.tokens["admin"])
    assert r.status_code==409

def test_revoked_partner_cannot_complete_started_job_but_reapproval_is_fresh(q):
    b=booking(q)
    for v in ("accepted","on_the_way","in_progress"):assert status(q,b,v).status_code==200
    assert manual(q,b).status_code==200
    approval(q,"blocked")
    assert status(q,b,"completed").status_code==403
    assert stored(q,b)["status"]=="in_progress"
    approval(q,"approved")
    assert view(q,b)["provider_work_allowed"] is True
    assert view(q,b,"customer")["provider_location"] is None
    assert status(q,b,"completed").status_code==200

def test_completed_cash_obligation_access_survives_profile_block(q):
    b=booking(q,payment_method="cash")
    for v in ("accepted","on_the_way","in_progress","completed"):assert status(q,b,v).status_code==200
    approval(q,"blocked")
    row=view(q,b)
    assert row["provider_access_restricted"] and row["provider_work_allowed"] is False
    assert row["payment_mode"]=="cash" and row["payment_status"]=="cash_due"
    report=q.c.patch("/api/bookings/"+b["id"]+"/cash/report",headers=q.tokens["provider"],json={"amount_paise":10000})
    assert report.status_code==200 and report.json()["cash_verified"] is False
    ack=q.c.patch("/api/bookings/"+b["id"]+"/cash/acknowledge",headers=q.tokens["customer"],json={"amount_paise":10000,"decision":"dispute"})
    assert ack.status_code==200 and ack.json()["payment_status"]=="cash_disputed"
    result=q.c.patch("/api/admin/bookings/"+b["id"]+"/cash/reconcile",headers=q.tokens["admin"],json={"amount_paise":10000})
    assert result.status_code==409
    assert stored(q,b)["payment_status"]=="cash_disputed"

def test_existing_paid_record_never_auto_cancelled_after_block(q):
    b=booking(q)
    run(q.db.bookings.update_one({"_id":ObjectId(b["id"])},{"$set":{"payment_status":"paid","payment_mode":"cashfree_production","payment_order_id":"epl_"+("a"*32)}}))
    approval(q,"blocked")
    assert status(q,b,"rejected").status_code==403
    assert status(q,b,"cancelled","admin").status_code==409
    assert status(q,b,"cancelled","customer").status_code==409
    assert stored(q,b)["payment_status"]=="paid" and stored(q,b)["status"]=="pending"

def test_sandbox_captured_after_revocation_preserved_in_review_no_new_work(q,gateway):
    checkout=q.c.post("/api/cashfree/checkout",headers=q.tokens["customer"],json={"request_id":str(uuid4()),"kind":"booking","service_id":str(q.service),"scheduled_date":LATER}).json()
    assert checkout["mode"]=="sandbox"
    approval(q,"blocked")
    key=checkout["order_id"]
    assert q.c.get("/api/cashfree/checkouts",headers=q.tokens["customer"]).json()[0]["can_resume"] is False
    assert q.c.post("/api/cashfree/checkout/"+key+"/resume",headers=q.tokens["customer"]).status_code==409
    assert gateway[0].await_count==1
    gateway[1].return_value={"order_id":key,"order_amount":100,"order_currency":"INR","order_status":"PAID"}
    r=q.c.post("/api/cashfree/checkout/"+key+"/confirm",headers=q.tokens["customer"])
    assert r.status_code==200 and r.json()["status"]=="review"
    row=run(q.db.cashfree_orders.find_one({"_id":key}))
    assert row["status"]=="paid_pending_review" and row["amount_paise"]==10000
    assert run(q.db.bookings.count_documents({}))==1
    assert q.c.post("/api/cashfree/checkout/"+key+"/confirm",headers=q.tokens["customer"]).json()["status"]=="review"

def test_revocation_epoch_blocks_queued_provider_status_cas(q,monkeypatch):
    b=booking(q)
    collection=type(q.db.bookings)
    original=collection.update_one
    async def race(self,selector,update,*args,**kwargs):
        if update.get("$set",{}).get("status")=="accepted":
            await q.db.provider_profiles.update_one({"user_id":str(q.ids["provider"])},{"$set":{"status":"blocked"}})
            await server.provider_access.fence_existing_work(q.db,str(q.ids["provider"]))
        return await original(self,selector,update,*args,**kwargs)
    monkeypatch.setattr(collection,"update_one",race)
    r=status(q,b,"accepted")
    assert r.status_code==409,r.text
    assert stored(q,b)["status"]=="pending" and stored(q,b)["provider_work_epoch"]==1
