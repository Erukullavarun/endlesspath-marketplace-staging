"""Fictional-data contract tests; serialized shim is NOT a Mongo transaction test."""
import asyncio, os, sys, secrets
from datetime import datetime, timezone, timedelta
import pytest
from bson import ObjectId
from fastapi import HTTPException
from mongomock_motor import AsyncMongoMockClient
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import booking_dispatch as d
from models import BookingCreate

def run(c):return asyncio.run(c)
def data(service, key="test_dispatch_request_001", date=None, **kwargs):
    return BookingCreate(service_id=str(service),scheduled_date=(date or datetime.now(timezone.utc)+timedelta(hours=2)).isoformat(),
                         dispatch_preference="matched_partners",dispatch_request_key=key,notes="PRIVATE_NOTE",service_address="PRIVATE_ADDRESS",**kwargs)
def actor(uid,role="customer"):return {"sub":str(uid),"role":role}
def assert_http(status,operation):
    with pytest.raises(HTTPException) as caught:run(operation)
    assert caught.value.status_code==status

@pytest.fixture
def f(monkeypatch):
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("CASHFREE_MODE","sandbox")
    monkeypatch.setenv("MATCHED_DISPATCH_QA","enabled")
    db=AsyncMongoMockClient().dispatchqa
    now=datetime.now(timezone.utc); start=now+timedelta(hours=2)
    window=[{"start":(now+timedelta(hours=1)).isoformat(),"end":(now+timedelta(hours=5)).isoformat()}]
    customer=run(db.users.insert_one({"role":"customer","is_active":True,"credits":5,"full_name":"PRIVATE_CUSTOMER"})).inserted_id
    scope={"title":"Repair","description":"Exact offer","category_id":"cat1","category_name":"QA repairs","price":100.0,"duration_minutes":60,"location":"QA Zone","is_active":True}
    providers=[]
    for i in range(8):
        pid=run(db.users.insert_one({"role":"provider","is_active":True,"full_name":"Partner "+str(i)})).inserted_id
        run(db.provider_profiles.insert_one({"user_id":str(pid),"status":"approved","accepting_requests":True,"dispatch_availability":window}))
        sid=run(db.services.insert_one({**scope,"provider_id":str(pid),"location":"  qa    zone  " if i==1 else scope["location"]})).inserted_id
        providers.append((str(pid),sid))
    unrelated=run(db.users.insert_one({"role":"provider","is_active":True,"full_name":"No opt in"})).inserted_id
    run(db.provider_profiles.insert_one({"user_id":str(unrelated),"status":"approved","accepting_requests":False,"dispatch_availability":window}))
    run(db.services.insert_one({**scope,"provider_id":str(unrelated)}))
    mismatch=run(db.users.insert_one({"role":"provider","is_active":True,"full_name":"Different offer"})).inserted_id
    run(db.provider_profiles.insert_one({"user_id":str(mismatch),"status":"approved","accepting_requests":True,"dispatch_availability":window}))
    run(db.services.insert_one({**scope,"provider_id":str(mismatch),"price":101.0}))
    unavailable=run(db.users.insert_one({"role":"provider","is_active":True,"full_name":"Unavailable slot"})).inserted_id
    run(db.provider_profiles.insert_one({"user_id":str(unavailable),"status":"approved","accepting_requests":True,"dispatch_availability":[]}))
    run(db.services.insert_one({**scope,"provider_id":str(unavailable)}))
    # This serializes callbacks and tests domain logic; it deliberately does NOT
    # claim real Mongo isolation, rollback, retry, or write-conflict behavior.
    lock=asyncio.Lock()
    native=d.transaction
    async def serialized(_db,action):
        async with lock:return await action(None)
    monkeypatch.setattr(d,"transaction",serialized)
    return db,customer,providers,unrelated,mismatch,unavailable,start,native

def create(f,key="test_dispatch_request_001",service=None,date=None):
    db,c,p,*_=f
    return run(d.matched_create(db,data(service or p[0][1],key,date or f[6]),actor(c)))
def action():return d.OfferAction(expected_version=0)
def count_credits(db,c):return run(db.users.find_one({"_id":c}))["credits"]

def test_production_gate(f,monkeypatch):
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","production")
    assert not d.enabled()
    assert_http(503,d.matched_create(f[0],data(f[2][0][1],date=f[6]),actor(f[1])))

def test_no_transaction_backend_fails_closed(f,monkeypatch):
    db,c,p,*_=f
    monkeypatch.setattr(d,"transaction",f[7])
    assert_http(503,d.matched_create(db,data(p[0][1],date=f[6]),actor(c)))
    assert run(db.bookings.count_documents({}))==0
    assert count_credits(db,c)==5

def test_matched_pending_cap_and_exclusions(f):
    b=create(f);db,c,p,unrelated,mismatch,unavailable,*_=f
    assert b["provider_id"] is None and b["provider_name"] is None and b["status"]=="pending"
    assert len(b["dispatch_offers"])==5
    ids={o["provider_id"] for o in b["dispatch_offers"]}
    assert ids <= {x[0] for x in p}
    assert not ids & {str(unrelated),str(mismatch),str(unavailable)}
    assert count_credits(db,c)==5

def test_idempotent_create_no_debit(f):
    b=create(f); second=create(f)
    assert b["_id"]==second["_id"] and run(f[0].bookings.count_documents({}))==1
    assert count_credits(f[0],f[1])==5
    assert_http(409,d.matched_create(f[0],data(f[2][1][1],date=f[6]),actor(f[1])))

def test_redacted_offers(f):
    b=create(f);db=f[0]
    pid=b["dispatch_offers"][0]["provider_id"]
    offers=run(d.offer_list(db,pid));assert len(offers)==1
    offer=offers[0]
    assert set(offer)=={"booking_id","offer_id","expected_version","service_title","category","description","price","duration_minutes","service_zone","scheduled_date","expires_at"}
    assert "PRIVATE_" not in str(offers)
    assert not run(d.offer_list(db,str(f[3])))

def test_one_winner_and_credit(f):
    b=create(f);db,c=f[:2]
    o1,o2=b["dispatch_offers"][:2]
    async def race():
        return await asyncio.gather(*[d.accept(db,o["provider_id"],b["_id"],o["offer_id"],action()) for o in (o1,o2)],return_exceptions=True)
    results=run(race());assert sum(isinstance(x,dict) for x in results)==1
    assert [x.status_code for x in results if isinstance(x,HTTPException)]==[409]
    saved=run(db.bookings.find_one({"_id":b["_id"]}))
    assert saved["status"]=="accepted" and saved["dispatch_state"]=="assigned"
    assert sum(o["state"]=="accepted" for o in saved["dispatch_offers"])==1
    assert saved["service_address"]=="PRIVATE_ADDRESS" and saved["provider_id"] in (o1["provider_id"],o2["provider_id"])
    assert count_credits(db,c)==4

def test_wrong_offer_actor_rejected(f):
    b=create(f);o=b["dispatch_offers"][0]
    assert_http(404,d.accept(f[0],str(f[3]),b["_id"],o["offer_id"],action()))
    assert count_credits(f[0],f[1])==5

def test_decline_own_offer_and_exclude(f):
    b=create(f);o=b["dispatch_offers"][0]
    assert_http(404,d.decline(f[0],str(f[3]),b["_id"],o["offer_id"],action()))
    assert run(d.decline(f[0],o["provider_id"],b["_id"],o["offer_id"],action()))["status"]=="declined"
    assert_http(409,d.accept(f[0],o["provider_id"],b["_id"],o["offer_id"],action()))
    assert count_credits(f[0],f[1])==5

def test_all_declined_no_winner(f):
    b=create(f)
    for o in b["dispatch_offers"]:
        run(d.decline(f[0],o["provider_id"],b["_id"],o["offer_id"],action()))
    row=run(f[0].bookings.find_one({"_id":b["_id"]}))
    assert row["dispatch_state"]=="no_available_partner" and row["provider_id"] is None
    assert count_credits(f[0],f[1])==5

def test_expiry(f):
    b=create(f);db,c=f[:2];o=b["dispatch_offers"][0]
    expired=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    run(db.bookings.update_one({"_id":b["_id"]},{"$set":{"dispatch_expires_at":expired}}))
    row=run(db.bookings.find_one({"_id":b["_id"]}))
    assert d.display_state(row)=="expired"
    assert_http(409,d.accept(db,o["provider_id"],b["_id"],o["offer_id"],action()))
    assert run(d.expire(db,b["_id"],actor(c)))["status"]=="expired"
    assert count_credits(db,c)==5

def test_linked_payment_fail_closed(f):
    b=create(f);db,c=f[:2];o=b["dispatch_offers"][0]
    run(db.payments.insert_one({"reference_id":b["_id"],"status":"created"}))
    assert_http(409,d.accept(db,o["provider_id"],b["_id"],o["offer_id"],action()))
    assert count_credits(db,c)==5

def test_status_and_version_cas(f):
    b=create(f);o=b["dispatch_offers"][0]
    assert_http(409,d.accept(f[0],o["provider_id"],b["_id"],o["offer_id"],d.OfferAction(expected_version=1)))
    run(f[0].bookings.update_one({"_id":b["_id"]},{"$set":{"status":"cancelled"}}))
    assert_http(409,d.accept(f[0],o["provider_id"],b["_id"],o["offer_id"],action()))
    assert count_credits(f[0],f[1])==5

def test_slot_overlap_after_offer_fails_closed(f):
    b=create(f);db,c=f[:2];o=b["dispatch_offers"][0];start=d.dt(b["scheduled_date"])
    run(db.bookings.insert_one({"provider_id":o["provider_id"],"status":"accepted","scheduled_date":start.isoformat(),
                                "dispatch_slot_start":start.isoformat(),"dispatch_slot_end":(start+timedelta(minutes=60)).isoformat()}))
    assert_http(409,d.accept(db,o["provider_id"],b["_id"],o["offer_id"],action()))
    assert count_credits(db,c)==5

def test_selected_acceptance_also_checks_shared_slot(f):
    b=create(f);db=f[0];o=b["dispatch_offers"][0]
    run(d.accept(db,o["provider_id"],b["_id"],o["offer_id"],action()))
    direct={"provider_id":o["provider_id"],"status":"pending","scheduled_date":b["scheduled_date"],"assignment_version":0}
    direct["_id"]=run(db.bookings.insert_one(direct)).inserted_id
    assert_http(409,d.accept_selected(db,direct,o["provider_id"]))

def test_changed_service_scope_rejected(f):
    b=create(f);o=b["dispatch_offers"][0]
    run(f[0].services.update_one({"_id":d.oid(o["service_id"])},{"$set":{"price":200}}))
    assert_http(409,d.accept(f[0],o["provider_id"],b["_id"],o["offer_id"],action()))

def test_provider_opt_out_after_offer_rejected(f):
    b=create(f);o=b["dispatch_offers"][0]
    run(f[0].provider_profiles.update_one({"user_id":o["provider_id"]},{"$set":{"accepting_requests":False}}))
    assert_http(409,d.accept(f[0],o["provider_id"],b["_id"],o["offer_id"],action()))

def test_no_available_match_does_not_charge(f):
    db,c,p,*_=f
    run(db.provider_profiles.update_many({},{"$set":{"accepting_requests":False}}))
    b=create(f)
    assert b["dispatch_state"]=="no_available_partner" and b["provider_id"] is None and not b["dispatch_offers"]
    assert count_credits(db,c)==5
