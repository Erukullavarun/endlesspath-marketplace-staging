"""Synthetic staging-only provisioning tests; no real account or provider traffic."""
import asyncio
import json
from types import SimpleNamespace
import pytest
from bson import ObjectId
from test_functional import qa,run,server
from test_direct_phone_pilot import stage
import phone_pilot_provision as provision
import phone_binding_diagnostics
import phone_pilot
import otp_login

PHONE="+919000008321"
SUFFIX="8321"
GATE="fictional-no-log-review-"*3
MC_TOKEN="fictional-provider-token-no-network"
SIGNING="fictional-no-log-signing-"*3

@pytest.fixture
def closed(qa,monkeypatch,caplog):
    values={
      provision.FLAG:"1",provision.SUFFIX_FLAG:SUFFIX,
      "STAGING_MODE":"1","ENDLESS_PATH_DEPLOYMENT":"preview",
      "STAGING_ACCESS_PASSWORD":GATE,"OTP_SIGNING_SECRET":SIGNING,
      "OTP_PHONE_FIRST_PILOT":"0","OTP_DIRECT_PHONE_PILOT":"0","OTP_MODE":"off",
      "OTP_STAGING_PILOT_EMAIL":provision.EMAIL,"OTP_STAGING_ALLOWED_PHONE":PHONE,
      "MC_AUTH_TOKEN":MC_TOKEN,"OTP_SMS_PROVIDER":"messagecentral",
      "ADMIN_EMAIL":"","ADMIN_PASSWORD":"",phone_binding_diagnostics.FLAG:"0",
    }
    for key,value in values.items():monkeypatch.setenv(key,value)
    caplog.set_level("INFO",logger=provision.__name__)
    async def forbidden(*args,**kwargs):raise AssertionError("Unexpected OTP provider call")
    for name in ("mc_call","mc_begin","mc_confirm","deliver","begin"):
        monkeypatch.setattr(otp_login,name,forbidden)
    monkeypatch.setattr(phone_pilot,"eligible_user",forbidden)
    run(qa.db.users.create_index("email",unique=True))
    return qa

def status(caplog):
    lines=[r.getMessage() for r in caplog.records if r.name==provision.__name__]
    assert len(lines)==1
    line=lines[0]
    assert line.startswith(provision.LOG_PREFIX)
    for secret in (PHONE,SUFFIX,provision.EMAIL,provision.EMAIL_2,GATE,SIGNING,MC_TOKEN,"private-db-exception","private-hash"):
        assert secret not in line
    result=json.loads(line.removeprefix(provision.LOG_PREFIX))
    assert all(type(v) is bool for k,v in result.items() if k!="reason")
    return result

def invoke(closed,caplog,login_only=True):
    caplog.clear()
    assert run(provision.run_on_startup(closed.db,login_only)) is None
    return status(caplog)

def count(q):return run(q.db.users.count_documents({}))

def test_insert_exact_one_with_strong_unreleased_hash_and_idempotence(closed,caplog):
    q=closed
    before=run(q.db.users.find({}).to_list(20))
    result=invoke(q,caplog)
    assert result["reason"]=="DEDICATED_CUSTOMER_CREATED" and result["created"]
    customer=run(q.db.users.find_one({"email":provision.EMAIL}))
    assert customer["phone"]==PHONE and customer["role"]=="customer" and customer["credits"]==5
    assert customer[provision.MARKER_FIELD]==provision.MARKER and customer["is_active"] is True
    assert customer["password"].startswith("$2") and customer["password"] not in str(caplog.records)
    assert not server.verify_password("guessable-password",customer["password"])
    assert not customer.get("sms_verified")
    assert invoke(q,caplog)["reason"]=="DEDICATED_CUSTOMER_ALREADY_EXISTS"
    assert count(q)==4 and run(q.db.users.find_one({"email":provision.EMAIL}))==customer
    for user in before:assert run(q.db.users.find_one({"_id":user["_id"]}))==user
    assert run(q.db.otp_challenges.count_documents({}))==0 and run(q.db.otp_limits.count_documents({}))==0

@pytest.mark.parametrize("key,value",[(provision.FLAG,"0"),("STAGING_MODE","0"),("ENDLESS_PATH_DEPLOYMENT","production"),("ENDLESS_PATH_DEPLOYMENT","")])
def test_disabled_nonpreview_no_log_read_or_write(closed,caplog,monkeypatch,key,value):
    monkeypatch.setenv(key,value)
    run(provision.run_on_startup(closed.db,True))
    assert count(closed)==3 and not [r for r in caplog.records if r.name==provision.__name__]

@pytest.mark.parametrize("key,value",[
 ("OTP_MODE","sms"),("OTP_PHONE_FIRST_PILOT","1"),("OTP_DIRECT_PHONE_PILOT","1"),
 ("OTP_STAGING_ALLOWED_PHONE","9000008321"),("OTP_STAGING_ALLOWED_PHONE","+91 9000008321"),
 (provision.SUFFIX_FLAG,"0000"),(provision.SUFFIX_FLAG,""),(provision.SUFFIX_FLAG,"bad"),
 ("OTP_STAGING_PILOT_EMAIL","someone@example.test"),("OTP_STAGING_PILOT_EMAIL",provision.EMAIL.upper()),
 ("STAGING_ACCESS_PASSWORD","short"),("ADMIN_EMAIL",provision.EMAIL)
])
def test_unsafe_configuration_no_insert(closed,caplog,monkeypatch,key,value):
    monkeypatch.setenv(key,value)
    assert invoke(closed,caplog)["reason"]=="CONFIGURATION_NOT_SAFE"
    assert count(closed)==3

def test_missing_login_only_gate_no_insert(closed,caplog):
    assert invoke(closed,caplog,False)["reason"]=="CONFIGURATION_NOT_SAFE"
    assert count(closed)==3

@pytest.mark.parametrize("phone",[
 PHONE,"9000008321"," 9-0 0-0-0-0-8-3-2-1 "," + -9 1 -9 0 0 0 0 0 8 3 2 1 ",
 "9\u00a000\u200300\u001c08321",9000008321
])
@pytest.mark.parametrize("role,active",[("provider",True),("admin",False),("customer",False)])
def test_any_matching_phone_role_active_or_inactive_conflicts(closed,caplog,phone,role,active):
    q=closed
    row={"_id":ObjectId(),"email":"unrelated-qa@example.test","phone":phone,"role":role,"is_active":active,"password":"private-hash"}
    run(q.db.users.insert_one(row))
    result=invoke(q,caplog)
    assert result["reason"]=="CUSTOMER_CONFLICT" and result["conflict_found"]
    assert run(q.db.users.find_one({"_id":row["_id"]}))==row and count(q)==4
    assert not run(q.db.users.find_one({"email":provision.EMAIL}))

@pytest.mark.parametrize("email",[provision.EMAIL,provision.EMAIL.upper()," "+provision.EMAIL+" "])
def test_existing_email_never_overwritten(closed,caplog,email):
    q=closed
    row={"_id":ObjectId(),"email":email,"phone":"9000000000","role":"customer","is_active":True,"password":"private-hash"}
    run(q.db.users.insert_one(row))
    assert invoke(q,caplog)["reason"]=="CUSTOMER_CONFLICT"
    assert run(q.db.users.find_one({"_id":row["_id"]}))==row and count(q)==4

def test_exact_marked_record_with_other_phone_match_is_conflict(closed,caplog):
    q=closed
    invoke(q,caplog)
    duplicate={"email":"legacy@example.test","phone":"9000008321","role":"provider","is_active":False}
    run(q.db.users.insert_one(duplicate))
    result=invoke(q,caplog)
    assert result["reason"]=="CUSTOMER_CONFLICT" and not result["existing_dedicated_customer"]
    assert count(q)==5

def test_projected_matching_query_privacy(closed,caplog,monkeypatch):
    q=closed
    actual=q.db.users
    calls=[]
    class Spy:
        def find(self,query,projection):
            calls.append((query,projection))
            return actual.find(query,projection)
        def __getattr__(self,name):return getattr(actual,name)
    run(provision.run_on_startup(SimpleNamespace(users=Spy()),True))
    assert len(calls)==1
    selector,projection=calls[0]
    assert "$or" in selector and len(selector["$or"])==3
    assert projection=={"_id":0,"email":1,"phone":1,"role":1,"is_active":1,provision.MARKER_FIELD:1}
    assert status(caplog)["created"]

def test_forced_concurrent_prechecks_empty_unique_insert_is_idempotent(closed,caplog,monkeypatch):
    q=closed
    original=provision.matching_rows
    async def race():
        reads=0
        both_checked=asyncio.Event()
        async def barrier(db,phone,email):
            nonlocal reads
            rows=await original(db,phone,email)
            if reads<2:
                assert not rows
                reads+=1
                if reads==2:both_checked.set()
                await asyncio.wait_for(both_checked.wait(),2)
            return rows
        monkeypatch.setattr(provision,"matching_rows",barrier)
        await asyncio.gather(provision.run_on_startup(q.db,True),provision.run_on_startup(q.db,True))
    run(race())
    lines=[json.loads(r.getMessage().removeprefix(provision.LOG_PREFIX)) for r in caplog.records if r.name==provision.__name__]
    assert {l["reason"] for l in lines}=={"DEDICATED_CUSTOMER_CREATED","DEDICATED_CUSTOMER_ALREADY_EXISTS"}
    assert count(q)==4

def test_read_error_opaque_and_no_insert(closed,caplog,monkeypatch):
    async def broken(*args,**kwargs):raise RuntimeError("private-db-exception "+PHONE)
    monkeypatch.setattr(provision,"matching_rows",broken)
    assert invoke(closed,caplog)["reason"]=="CUSTOMER_SETUP_INCOMPLETE_REVIEW"
    assert count(closed)==3

def test_actual_startup_gate_blocks_registration_and_sms(closed,caplog,monkeypatch):
    q=closed
    monkeypatch.setattr(server.app.state,"staging_login_only",True,raising=False)
    run(server.startup_event())
    assert status(caplog)["reason"]=="DEDICATED_CUSTOMER_CREATED"
    assert count(q)==4 and not phone_pilot.enabled()
    c=stage()
    assert c.get("/api/auth/phone-pilot/capability").json()=={"enabled":False,"login_only":True}
    assert c.post("/api/auth/register",json={}).status_code==403
    assert c.post("/api/auth/phone-pilot/begin",json={"phone":PHONE,"consent":True}).status_code==403
    assert c.post("/api/auth/phone-pilot/verify",json={}).status_code==403
    assert c.get("/api/auth/me").status_code==401
    assert run(q.db.otp_challenges.count_documents({}))==0 and run(q.db.otp_limits.count_documents({}))==0
    assert not any("provision" in getattr(route,"path","") for route in server.app.routes)

SECOND_PHONE="+919000008327"
SECOND_SUFFIX="8327"

def select_second(monkeypatch,phone=SECOND_PHONE,suffix=SECOND_SUFFIX):
    monkeypatch.setenv("OTP_STAGING_PILOT_EMAIL",provision.EMAIL_2)
    monkeypatch.setenv("OTP_STAGING_ALLOWED_PHONE",phone)
    monkeypatch.setenv(provision.SUFFIX_FLAG,suffix)

def test_second_fixture_actual_startup_preserves_first_and_gate(closed,caplog,monkeypatch):
    q=closed
    monkeypatch.setattr(server.app.state,"staging_login_only",True,raising=False)
    run(server.startup_event())
    assert status(caplog)["reason"]=="DEDICATED_CUSTOMER_CREATED"
    first=run(q.db.users.find_one({"email":provision.EMAIL}))
    select_second(monkeypatch)
    caplog.clear()
    run(server.startup_event())
    result=status(caplog)
    assert result["reason"]=="DEDICATED_CUSTOMER_CREATED" and result["first_fixture_present"]
    second=run(q.db.users.find_one({"email":provision.EMAIL_2}))
    assert second["_id"]!=first["_id"] and second[provision.MARKER_FIELD]==provision.MARKER_2
    assert second["phone"]==SECOND_PHONE and second["role"]=="customer" and second["credits"]==5
    assert second["password"]!=first["password"]
    assert run(q.db.users.find_one({"email":provision.EMAIL}))==first
    assert count(q)==5
    assert invoke(q,caplog)["reason"]=="DEDICATED_CUSTOMER_ALREADY_EXISTS"
    assert run(q.db.users.find_one({"email":provision.EMAIL_2}))==second
    latest=caplog.records[-1].getMessage()
    assert SECOND_PHONE not in latest and SECOND_SUFFIX not in latest and second["password"] not in latest
    c=stage()
    assert c.get("/api/auth/phone-pilot/capability").json()=={"enabled":False,"login_only":True}
    assert c.post("/api/auth/phone-pilot/begin",json={"phone":SECOND_PHONE,"consent":True}).status_code==403
    assert c.post("/api/auth/phone-pilot/verify",json={}).status_code==403
    assert c.post("/api/auth/register",json={}).status_code==403
    assert run(q.db.otp_challenges.count_documents({}))==0 and run(q.db.otp_limits.count_documents({}))==0

def test_second_before_first_or_unmarked_first_fails_closed(closed,caplog,monkeypatch):
    q=closed;select_second(monkeypatch)
    assert invoke(q,caplog)["reason"]=="FIRST_FIXTURE_REQUIRED"
    unmarked={"email":provision.EMAIL,"phone":PHONE,"role":"customer","is_active":True}
    rid=run(q.db.users.insert_one(unmarked)).inserted_id
    assert invoke(q,caplog)["reason"]=="FIRST_FIXTURE_REQUIRED"
    assert count(q)==4 and provision.MARKER_FIELD not in run(q.db.users.find_one({"_id":rid}))
    assert not run(q.db.users.find_one({"email":provision.EMAIL_2}))

def test_second_reused_first_phone_blocked_and_first_unchanged(closed,caplog,monkeypatch):
    q=closed;invoke(q,caplog)
    first=run(q.db.users.find_one({"email":provision.EMAIL}))
    select_second(monkeypatch,PHONE,SUFFIX)
    assert invoke(q,caplog)["reason"]=="CUSTOMER_CONFLICT"
    assert count(q)==4 and run(q.db.users.find_one({"email":provision.EMAIL}))==first

def test_second_conflicts_with_other_role_and_arbitrary_third_email_denied(closed,caplog,monkeypatch):
    q=closed;invoke(q,caplog)
    other={"email":"fictional-provider@example.test","phone":"90000-08327","role":"provider","is_active":False}
    rid=run(q.db.users.insert_one(other)).inserted_id
    select_second(monkeypatch)
    assert invoke(q,caplog)["reason"]=="CUSTOMER_CONFLICT"
    assert run(q.db.users.find_one({"_id":rid}))["phone"]==other["phone"]
    monkeypatch.setenv("OTP_STAGING_PILOT_EMAIL","ep-private-otp-customer-3@example.invalid")
    assert invoke(q,caplog)["reason"]=="CONFIGURATION_NOT_SAFE"
    assert count(q)==5

def test_second_wrong_marker_not_idempotent(closed,caplog,monkeypatch):
    q=closed;invoke(q,caplog)
    select_second(monkeypatch)
    wrong={"email":provision.EMAIL_2,"phone":SECOND_PHONE,"role":"customer","is_active":True,provision.MARKER_FIELD:provision.MARKER}
    rid=run(q.db.users.insert_one(wrong)).inserted_id
    assert invoke(q,caplog)["reason"]=="CUSTOMER_CONFLICT"
    assert run(q.db.users.find_one({"_id":rid}))[provision.MARKER_FIELD]==provision.MARKER
