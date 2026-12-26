"""Fictional local ASGI/mock-Mongo regression only; no gateway, live messages or live DB."""
from datetime import datetime, timezone, timedelta
import asyncio
import copy
import pytest
from bson import ObjectId
import test_functional as tf
from test_functional import qa
import server
import booking_assignment as assignment

run = tf.run
h = tf.h

def setup_partner(qa, *, name="New Partner", active=True, role="provider", status="approved", service_active=True, **service_overrides):
    partner = run(qa.db.users.insert_one({"email":f"{ObjectId()}@example.com","password":server.get_password_hash(tf.PASS),
        "full_name":name,"phone":"0000000000","role":role,"credits":5,"is_active":active,"created_at":tf.NOW})).inserted_id
    row = run(qa.db.users.find_one({"_id":partner}))
    run(qa.db.provider_profiles.insert_one({"user_id":str(partner),"status":status,"rating":0,"completed_jobs":0,"total_earnings":0}))
    old = run(qa.db.services.find_one({"_id":qa.service}))
    service = copy.deepcopy(old)
    service.pop("_id")
    service.update({"provider_id":str(partner),"provider_name":name,"is_active":service_active,**service_overrides})
    target = run(qa.db.services.insert_one(service)).inserted_id
    return str(partner),str(target),row["email"]

def create(qa, consent=True, extra=None):
    payload = {"service_id":str(qa.service),"scheduled_date":tf.LATER,"notes":"Fictional booking","service_address":"Fictional address"}
    if consent is not None: payload["allow_partner_reassignment"] = consent
    if extra:payload.update(extra)
    r=qa.c.post("/api/bookings",headers=h(qa.token("customer")),json=payload)
    assert r.status_code==200,r.text
    return r.json()

def options(qa, booking, actor="admin"):
    return qa.c.get("/api/admin/bookings/"+booking["id"]+"/assignment-options",headers=h(qa.token(actor)))

def action(qa, booking, target, *, actor="admin", expected=None, version=0):
    return qa.c.patch("/api/admin/bookings/"+booking["id"]+"/assignment",headers=h(qa.token(actor)),
        json={"target_service_id":target,"expected_provider_id":expected or booking["provider_id"],"expected_assignment_version":version})

def change(qa, booking, fields):
    return run(qa.db.bookings.update_one({"_id":ObjectId(booking["id"])},{"$set":fields}))

def record(qa, booking):
    return run(qa.db.bookings.find_one({"_id":ObjectId(booking["id"])}))

def provider_rows(qa, token):
    return qa.c.get("/api/bookings/provider/me",headers=h(token)).json()

def customer_rows(qa):
    return qa.c.get("/api/bookings/customer/me",headers=h(qa.token("customer"))).json()

def test_assignment_opt_in_and_immutable_booking_scope(qa):
    b=create(qa)
    partner,target,email=setup_partner(qa)
    opt=options(qa,b);assert opt.status_code==200,opt.text
    data=opt.json()
    assert data["expected_provider_id"]==b["provider_id"] and data["expected_assignment_version"]==0
    assert data["options"]==[{"target_service_id":target,"provider_id":partner,"provider_name":"New Partner","service_title":b["service_title"]}]
    old=b["provider_id"]
    assert any(x["id"]==b["id"] for x in provider_rows(qa,qa.token("provider")))
    assert all(x["id"]!=b["id"] for x in provider_rows(qa,tf.login(qa.c,email)))
    assert options(qa,b,"provider").status_code==403
    assert options(qa,b,"customer").status_code==403
    assert action(qa,b,target,actor="customer").status_code==403
    assert action(qa,b,target,actor="provider").status_code==403
    admin_rows=qa.c.get("/api/admin/bookings",headers=h(qa.token("admin"))).json()
    row=next(x for x in admin_rows if x["id"]==b["id"])
    assert row["assignment_eligible"] and row["allow_partner_reassignment"] and row["assignment_version"]==0
    r=action(qa,b,target);assert r.status_code==200,r.text
    assert r.json()=={"booking_id":b["id"],"provider_id":partner,"provider_name":"New Partner","assignment_version":1,"partner_assigned_by_admin":True}
    x=next(x for x in customer_rows(qa) if x["id"]==b["id"])
    for field in ["id","tracking_reference","price","service_title","notes","service_address","scheduled_date","payment_status","status","timeline"]:
        assert x[field]==b[field],field
    assert x["provider_id"]==partner and x["service_id"]==target and x["partner_assigned_by_admin"]
    customer_fields=x.keys()
    assert not {"assignment_audit","assignment_service_snapshot","assignment_version"}.intersection(customer_fields)
    assert all(x["id"]!=b["id"] for x in provider_rows(qa,qa.token("provider")))
    p=next(x for x in provider_rows(qa,tf.login(qa.c,email)) if x["id"]==b["id"])
    assert p["partner_assigned_by_admin"] and "assignment_audit" not in p and "assignment_service_snapshot" not in p
    row=record(qa,b)
    audit=row["assignment_audit"][0]
    assert audit["previous_provider_id"]==old and audit["target_provider_id"]==partner
    assert audit["admin_id"]==str(qa.ids["admin"]) and audit["version"]==1
    assert row["assignment_service_snapshot"]["description"]=="Fictional repair"
    assert action(qa,b,target).status_code==409
    endpoint="/api/bookings/"+b["id"]+"/status"
    assert qa.c.patch(endpoint,headers=h(qa.token("provider")),json={"status":"accepted"}).status_code==403
    assert qa.c.patch(endpoint,headers=h(tf.login(qa.c,email)),json={"status":"accepted"}).status_code==200
    assert record(qa,b)["status"]=="accepted"
    assert qa.c.get("/api/auth/me",headers=h(qa.token("customer"))).json()["credits"]==4

def test_default_no_consent_and_boolean_is_strict(qa):
    b=create(qa,None)
    partner,target,email=setup_partner(qa)
    assert not b["allow_partner_reassignment"]
    assert options(qa,b).status_code==409
    assert action(qa,b,target).status_code==409
    r=qa.c.post("/api/bookings",headers=h(qa.token("customer")),json={"service_id":str(qa.service),"scheduled_date":tf.LATER,"allow_partner_reassignment":"true"})
    assert r.status_code==422
    assert qa.c.get("/api/auth/me",headers=h(qa.token("customer"))).json()["credits"]==4

@pytest.mark.parametrize("fields",[
    {"payment_status":"paid"},{"payment_status":"pending"},{"payment_status":None},
    {"payment_order_id":"local-test-order"},{"payment_mode":"cashfree_sandbox"},{"payment_id":"local-id"},
    {"status":"accepted"},{"status":"cancelled"},{"status":"rejected"},{"status":"completed"},
    {"scheduled_date":(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()},
    {"assignment_service_snapshot":None},
])
def test_ineligible_booking_rejected(qa,fields):
    b=create(qa); _,target,_=setup_partner(qa)
    change(qa,b,fields)
    assert options(qa,b).status_code==409
    assert action(qa,b,target).status_code==409
    assert record(qa,b)["provider_id"]==b["provider_id"]

@pytest.mark.parametrize("collection,field",[
    ("payments","reference_id"),("cashfree_orders","reference"),("cashfree_live_orders","booking_id")])
def test_linked_payment_records_block_even_unpaid(qa,collection,field):
    b=create(qa);_,target,_=setup_partner(qa)
    run(qa.db[collection].insert_one({field:ObjectId(b["id"]) if field=="reference" else b["id"],"status":"created"}))
    assert options(qa,b).status_code==409
    assert action(qa,b,target).status_code==409

@pytest.mark.parametrize("overrides",[
    {"title":"Different title"},{"description":"Changed scope"},{"category_id":"different"},
    {"category_name":"Different category"},{"price":101},{"duration_minutes":61},{"location":"Other city"},
    {"service_active":False},{"active":False},{"role":"customer"},{"status":"pending"},
])
def test_ineligible_target_not_listed_or_assigned(qa,overrides):
    b=create(qa);_,target,_=setup_partner(qa,**overrides)
    assert options(qa,b).json()["options"]==[]
    assert action(qa,b,target).status_code==409
    assert record(qa,b)["provider_id"]==b["provider_id"]

def test_pending_deletion_and_unchanged_or_nonexistent_provider(qa):
    b=create(qa);partner,target,_=setup_partner(qa)
    run(qa.db.account_deletion_requests.insert_one({"_id":partner,"status":"requested"}))
    assert options(qa,b).json()["options"]==[]
    assert action(qa,b,target).status_code==409
    run(qa.db.services.update_one({"_id":qa.service},{"$set":{"is_active":True}}))
    assert action(qa,b,str(qa.service)).status_code==409
    assert action(qa,b,str(ObjectId())).status_code==409

def test_snapshot_protects_booked_scope_after_original_listing_changes(qa):
    b=create(qa);_,target,_=setup_partner(qa)
    run(qa.db.services.update_one({"_id":qa.service},{"$set":{"description":"Edited after booking","price":999}}))
    assert options(qa,b).json()["options"][0]["target_service_id"]==target
    assert action(qa,b,target).status_code==200
    assert record(qa,b)["price"]==b["price"]

def test_stale_version_prevents_aba_reassignment(qa):
    b=create(qa);partner,target,_=setup_partner(qa)
    run(qa.db.services.update_one({"_id":qa.service},{"$set":{"is_active":True}}))
    assert action(qa,b,target,version=1).status_code==409
    assert action(qa,b,target,expected=str(ObjectId())).status_code==409
    assert action(qa,b,target).status_code==200
    assert action(qa,b,str(qa.service),expected=partner,version=1).status_code==200
    assert action(qa,b,target,version=0).status_code==409
    assert record(qa,b)["assignment_version"]==2 and len(record(qa,b)["assignment_audit"])==2

@pytest.mark.parametrize("change_type",["service","profile","user","deletion"])
def test_assigned_partner_eligibility_is_rechecked_before_acceptance(qa,change_type):
    b=create(qa);partner,target,email=setup_partner(qa)
    assert action(qa,b,target).status_code==200
    token=tf.login(qa.c,email)
    if change_type=="service":
        run(qa.db.services.update_one({"_id":ObjectId(target)},{"$set":{"description":"Changed after assignment"}}))
    if change_type=="profile":
        run(qa.db.provider_profiles.update_one({"user_id":partner},{"$set":{"status":"blocked"}}))
    if change_type=="user":
        run(qa.db.users.update_one({"_id":ObjectId(partner)},{"$set":{"is_active":False}}))
    if change_type=="deletion":
        run(qa.db.account_deletion_requests.insert_one({"_id":partner,"status":"requested"}))
    r=qa.c.patch("/api/bookings/"+b["id"]+"/status",headers=h(token),json={"status":"accepted"})
    # Central active/approved gate now rejects unapproved profiles with 403
    # before assignment-specific eligibility returns 409. Still no mutation.
    assert r.status_code in (401,403,409),r.text
    assert record(qa,b)["status"]=="pending"

# Mock the exact boundary between observed assignment eligibility and booking CAS.
# Only fictional local records are mutated in these deterministic race tests.
def test_assignment_cas_refuses_booking_already_accepted(qa,monkeypatch):
    b=create(qa);_,target,_=setup_partner(qa)
    collection_type=type(qa.db.bookings); original=collection_type.update_one
    async def race(self,selector,update,*args,**kwargs):
        if update.get("$push",{}).get("assignment_audit"):
            await original(self,{"_id":ObjectId(b["id"])},{"$set":{"status":"accepted"}})
        return await original(self,selector,update,*args,**kwargs)
    monkeypatch.setattr(collection_type,"update_one",race)
    r=action(qa,b,target)
    assert r.status_code==409,r.text
    x=record(qa,b);assert x["provider_id"]==b["provider_id"] and "assignment_audit" not in x

def test_old_provider_status_cas_refuses_concurrent_assignment(qa,monkeypatch):
    b=create(qa);partner,target,_=setup_partner(qa)
    collection_type=type(qa.db.bookings); original=collection_type.update_one
    async def race(self,selector,update,*args,**kwargs):
        if update.get("$set",{}).get("status")=="accepted":
            data=server.BookingAssignmentRequest(target_service_id=target,expected_provider_id=b["provider_id"],expected_assignment_version=0)
            await assignment.assign(qa.db,b["id"],data,str(qa.ids["admin"]))
        return await original(self,selector,update,*args,**kwargs)
    monkeypatch.setattr(collection_type,"update_one",race)
    r=qa.c.patch("/api/bookings/"+b["id"]+"/status",headers=h(qa.token("provider")),json={"status":"accepted"})
    assert r.status_code==409,r.text
    x=record(qa,b);assert x["status"]=="pending" and x["provider_id"]==partner and x["assignment_version"]==1


def test_pending_customer_request_pauses_new_assignment_and_withdraw_resumes(qa):
    b=create(qa); _,target,_=setup_partner(qa)
    assert options(qa,b).status_code==200
    run(qa.db.account_deletion_requests.insert_one({"_id":str(qa.ids["customer"]),"status":"requested"}))
    assert options(qa,b).status_code==409
    assert action(qa,b,target).status_code==409
    assert record(qa,b)["provider_id"]==b["provider_id"]
    run(qa.db.account_deletion_requests.update_one({"_id":str(qa.ids["customer"])},{"$set":{"status":"withdrawn"}}))
    assert action(qa,b,target).status_code==200
