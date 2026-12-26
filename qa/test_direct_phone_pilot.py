"""Direct-stage OTP: actual ASGI middleware plus mock provider and fictional data."""
from datetime import datetime,timedelta,timezone
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_phone_pilot import pilot,PHONE
from test_functional import qa,run,PASS,h,server,LATER
from staging_gate import install_staging_gate
from auth import decode_token
import phone_pilot
import otp_login

NONCE="fictional-run-only-"+"x"*32

def expiry(seconds=600):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")

def stage():
    app=FastAPI();app.include_router(server.api_router)
    async def authorize(token):
        claims=decode_token(token)
        if "phone_pilot_binding" in claims and not str(claims["phone_pilot_binding"]).startswith("direct:"):
            from fastapi import HTTPException
            raise HTTPException(401,"Sign-in unavailable")
        return await server.get_current_user(claims)
    install_staging_gate(app,login_only=True,authorize=authorize,direct_pilot_enabled=phone_pilot.direct_activation)
    return TestClient(app,base_url="https://synthetic.testserver",raise_server_exceptions=False)

@pytest.fixture
def direct(pilot,monkeypatch):
    q,calls=pilot
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT","1")
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_NONCE",NONCE)
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC",expiry())
    return q,calls,stage()

def ids(c,client="a"*64):
    return {"activation_id":c.get("/api/auth/phone-pilot/capability").json().get("activation_id","a"*64),"client_request_id":client}

def begin(c,phone=PHONE,client="a"*64):
    r=c.post("/api/auth/phone-pilot/begin",json={"phone":phone,"consent":True,**ids(c,client)})
    assert r.status_code==202,r.text
    assert "no-store" in r.headers["Cache-Control"] and "noindex" in r.headers["X-Robots-Tag"]
    b=r.json()
    assert set(b)=={"otp_required","challenge_id","channel","expires_in","message"} and b["otp_required"] is True and PHONE not in repr(b)
    return b["challenge_id"]

def verify(c,challenge,code="123456",client="a"*64):
    return c.post("/api/auth/phone-pilot/verify",json={"challenge_id":challenge,"code":code,**ids(c,client)})

def count_sends(calls):return sum(x[1]=="/send" for x in calls)

def test_direct_defaults_off_and_every_required_flag(direct,monkeypatch):
    q,calls,c=direct
    for key in ("OTP_DIRECT_PHONE_PILOT","OTP_DIRECT_PHONE_PILOT_NONCE","OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC","OTP_PHONE_FIRST_PILOT","OTP_SIGNING_SECRET","MC_AUTH_TOKEN","STAGING_ACCESS_PASSWORD","STAGING_MODE","ENDLESS_PATH_DEPLOYMENT","OTP_STAGING_PILOT_EMAIL","OTP_STAGING_ALLOWED_PHONE"):
        with monkeypatch.context() as m:
            m.delenv(key,raising=False)
            assert c.get("/api/auth/phone-pilot/capability").json()=={"enabled":False,"login_only":True}
            assert c.post("/api/auth/phone-pilot/begin",json={"phone":PHONE,"consent":True}).status_code==403
            assert verify(c,"a"*43).status_code==403
    for key,value in (("ENDLESS_PATH_DEPLOYMENT","production"),("OTP_SMS_PROVIDER","2factor"),("OTP_DIRECT_PHONE_PILOT_NONCE","short"),("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC",expiry(-1)),("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC",expiry(1200)),("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC","invalid")):
        with monkeypatch.context() as m:
            m.setenv(key,value)
            assert c.get("/api/auth/phone-pilot/capability").json()=={"enabled":False,"login_only":True}
    assert not calls

def test_actual_direct_gate_customer_otp_then_roles(direct):
    q,calls,c=direct
    assert c.get("/api/auth/phone-pilot/capability").json()=={"enabled":True,"login_only":True,"activation_id":phone_pilot.direct_activation()}
    assert c.get("/",follow_redirects=False).headers["location"]=="/login"
    assert c.post("/__review",data={"code":"x"}).status_code==404
    assert c.post("/api/auth/register",json={}).status_code==403
    assert c.post("/api/auth/otp/verify",json={}).status_code==403
    assert c.get("/api/services").status_code==401
    assert c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS}).status_code==403
    assert not calls
    ch=begin(c,"90000-00000")
    assert count_sends(calls)==1 and c.get("/api/auth/me").status_code==401
    assert verify(c,ch,"000000").status_code==400
    result=verify(c,ch)
    assert result.status_code==200,result.text
    assert result.json()["user"]["role"]=="customer" and "no-store" in result.headers["cache-control"]
    chdr=h(result.json()["access_token"])
    assert c.get("/api/auth/me",headers=chdr).status_code==200
    assert c.get("/api/bookings/customer/me",headers=chdr).status_code==200
    assert c.get("/api/bookings/provider/me",headers=chdr).status_code==403
    assert c.get("/api/admin/users",headers=chdr).status_code==403
    booking=c.post("/api/bookings",headers=chdr,json={"service_id":str(q.service),"scheduled_date":LATER,"service_address":"Fictional","payment_method":"cash"})
    assert booking.status_code==200,booking.text
    assert verify(c,ch).status_code==400
    for role in ("provider","admin"):
        response=c.post("/api/auth/login",json={"email":role+"@example.com","password":PASS})
        assert response.status_code==200,response.text
        assert response.json()["user"]["role"]==role
    assert count_sends(calls)==1

def test_single_send_durable_restart_and_failed_provider(direct,monkeypatch):
    q,calls,c=direct
    async def fail(method,path,params):
        calls.append((method,path,dict(params)))
        return False,{"responseCode":500}
    monkeypatch.setattr(otp_login,"mc_call",fail)
    ch=begin(c)
    assert count_sends(calls)==1
    assert verify(c,ch).status_code==400
    # Simulate stage restart: same persistent DB and same nonce.
    c2=stage()
    ch2=begin(c2);assert ch2==ch and count_sends(calls)==1
    assert verify(c2,ch2).status_code==400
    doc=run(q.db.otp_limits.find_one({"direct_send_claimed":True}))
    assert doc and NONCE not in repr(doc) and PHONE not in repr(doc) and "expires_at" not in doc

def test_unknown_mobile_generic_then_single_eligible_send(direct):
    q,calls,c=direct
    invalid=begin(c,"8000000000")
    assert count_sends(calls)==0
    assert verify(c,invalid).status_code==400
    valid=begin(c);assert valid!=invalid and count_sends(calls)==1
    assert verify(c,valid).status_code==200
    assert run(q.db.users.count_documents({}))==3

def test_run_change_and_expiry_invalidate_challenge_and_session(direct,monkeypatch):
    q,calls,c=direct
    old=begin(c);r=verify(c,old);assert r.status_code==200
    hdr=h(r.json()["access_token"])
    assert c.get("/api/auth/me",headers=hdr).status_code==200
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_NONCE","other-run-"+"y"*32)
    assert c.get("/api/auth/me",headers=hdr).status_code==401
    assert verify(c,old).status_code==400
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC",expiry(-1))
    assert c.get("/api/auth/me",headers=hdr).status_code==401
    assert c.get("/api/auth/phone-pilot/capability").json()["enabled"] is False

def test_expired_or_rebound_challenge_cannot_confirm_before_use(direct,monkeypatch):
    q,calls,c=direct
    ch=begin(c);assert count_sends(calls)==1
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_NONCE","new-activation-"+"y"*32)
    assert verify(c,ch).status_code==400
    assert len(calls)==1

def test_begin_request_bounds_privacy_and_no_sms(direct):
    q,calls,c=direct
    url="/api/auth/phone-pilot/begin"
    for kwargs in [
        {"json":{"phone":PHONE}},
        {"json":{"phone":PHONE,"consent":"true"}},
        {"json":{"phone":PHONE,"consent":False}},
        {"json":{"phone":PHONE,"consent":True,"extra":"x"}},
        {"content":"x"*2050,"headers":{"content-type":"application/json"}},
        {"content":"not json","headers":{"content-type":"application/json"}},
        {"content":"x","headers":{"content-type":"text/plain"}},
    ]:
        response=c.post(url,**kwargs)
        assert response.status_code in (400,413),response.text
        assert PHONE not in response.text
    assert not calls

def test_peer_budgets_limit_begin_verify_without_provider_lookups(direct):
    q,calls,c=direct
    for _ in range(6):begin(c,"8000000000")
    assert c.post("/api/auth/phone-pilot/begin",json={"phone":PHONE,"consent":True,**ids(c)}).status_code==429
    for _ in range(12):assert verify(c,"a"*43).status_code==400
    assert verify(c,"a"*43).status_code==429
    assert not calls

def test_atomic_claim_with_concurrent_attempts(direct):
    q,calls,c=direct
    activation=phone_pilot.direct_run()
    with ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(lambda _:run(phone_pilot.claim_direct_send(q.db,activation)),range(12)))
    assert results.count(True)==1 and results.count(False)==11
    assert run(q.db.otp_limits.count_documents({"direct_send_claimed":True}))==1
    assert not calls

def test_revocation_immediately_before_provider_send_fails_closed(direct,monkeypatch):
    q,calls,c=direct
    actual_limit=otp_login.limit_daily
    async def limit_then_revoke(db,recipient,now):
        await actual_limit(db,recipient,now)
        # Revoke after claim/challenge write and before provider send.
        if recipient==PHONE:monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT","0")
    monkeypatch.setattr(otp_login,"limit_daily",limit_then_revoke)
    begin(c)
    assert not calls
    assert c.get("/api/auth/phone-pilot/capability").json()["enabled"] is False
    assert run(q.db.otp_limits.count_documents({"direct_send_claimed":True}))==1

def test_same_nonce_cannot_rearm_with_new_expiry_or_signing_key(direct,monkeypatch):
    q,calls,c=direct
    begin(c)
    assert count_sends(calls)==1
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC",expiry(750))
    monkeypatch.setenv("OTP_SIGNING_SECRET","different-fictional-signing-secret-"+"y"*32)
    # Single-send claim key is stable across key rotation and config changes.
    begin(c)
    assert count_sends(calls)==1

def test_legacy_review_pilot_token_does_not_cross_direct_gate(direct):
    q,calls,c=direct
    legacy=TestClient(server.app,raise_server_exceptions=False)
    ack=legacy.post("/api/auth/phone-pilot/begin",json={"phone":PHONE,"consent":True})
    assert ack.status_code==202
    result=legacy.post("/api/auth/phone-pilot/verify",json={"challenge_id":ack.json()["challenge_id"],"code":"123456"})
    assert result.status_code==200,result.text
    assert c.get("/api/auth/me",headers=h(result.json()["access_token"])).status_code==401
    # Legacy OTP can never mint a direct binding.
    assert verify(c,ack.json()["challenge_id"]).status_code==400

def test_run_global_budgets_persist_without_raw_peer_or_phone(direct):
    q,calls,c=direct
    activation=phone_pilot.direct_run()
    from fastapi import HTTPException
    for i in range(12):
        run(phone_pilot.consume_direct_attempt(q.db,activation,"begin",f"203.0.113.{i+1}"))
    with pytest.raises(HTTPException) as err:
        run(phone_pilot.consume_direct_attempt(q.db,activation,"begin","203.0.113.99"))
    assert err.value.status_code==429
    docs=run(q.db.otp_limits.find({}).to_list(100))
    assert all("203.0.113." not in repr(x) and NONCE not in repr(x) and PHONE not in repr(x) for x in docs)
    assert not calls


def test_same_client_retry_restart_reuses_original_sent_challenge(direct):
    q,calls,c=direct
    original=begin(c,"90000-00000")
    assert count_sends(calls)==1
    # Browser may have lost response, restarted, or resubmitted after correcting formatting.
    repeated=begin(c,PHONE)
    assert repeated==original
    assert count_sends(calls)==1
    c2=stage()
    restarted=begin(c2,"9000000000")
    assert restarted==original
    assert count_sends(calls)==1
    result=verify(c2,restarted)
    assert result.status_code==200,result.text
    assert result.json()["user"]["role"]=="customer"
    assert begin(c)==original
    assert verify(c,original).status_code==400
    assert count_sends(calls)==1

def test_wrong_client_cannot_resume_or_verify_original_challenge(direct):
    q,calls,c=direct
    original=begin(c)
    other=begin(c,client="b"*64)
    assert original!=other and count_sends(calls)==1
    assert verify(c,other,client="b"*64).status_code==400
    assert verify(c,original,client="b"*64).status_code==400
    assert len(calls)==1
    assert verify(c,original).status_code==200
    assert count_sends(calls)==1

def test_parallel_same_mobile_same_client_retries_one_send_same_id(direct):
    q,calls,c=direct
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids_out=list(pool.map(lambda _:begin(stage(),PHONE),range(2)))
    assert ids_out[0]==ids_out[1]
    assert count_sends(calls)==1
    assert verify(c,ids_out[0]).status_code==200

def test_unknown_mobile_same_client_repeat_generic_distinct_from_original(direct):
    q,calls,c=direct
    unknown=begin(c,"8000000000")
    same_unknown=begin(c,"+9180000-00000")
    malformed=begin(c,"malformed")
    malformed_again=begin(c,"malformed")
    original=begin(c,PHONE)
    assert unknown==same_unknown and malformed==malformed_again
    assert len({unknown,malformed,original})==3
    assert all(len(ch)==64 for ch in (unknown,malformed,original))
    assert count_sends(calls)==1
    assert verify(c,unknown).status_code==400
    assert verify(c,original).status_code==200

def test_provider_expired_otp_duplicate_preserves_id_no_new_send(direct):
    q,calls,c=direct
    original=begin(c)
    run(q.db.otp_challenges.update_one({"challenge_id":original},{"$set":{"expires_at":datetime.now(timezone.utc)-timedelta(seconds=1)}}))
    assert begin(c)==original
    assert verify(c,original).status_code==400
    assert count_sends(calls)==1

def test_stale_activation_and_missing_client_id_cannot_send(direct,monkeypatch):
    q,calls,c=direct
    prior=ids(c)
    monkeypatch.setenv("OTP_DIRECT_PHONE_PILOT_NONCE","new-run-"+"z"*32)
    assert c.get("/api/auth/phone-pilot/capability").json()["activation_id"]!=prior["activation_id"]
    assert c.post("/api/auth/phone-pilot/begin",json={"phone":PHONE,"consent":True,**prior}).status_code==403
    assert c.post("/api/auth/phone-pilot/begin",json={"phone":PHONE,"consent":True}).status_code==400
    assert not calls
    current=begin(c);assert count_sends(calls)==1
    assert c.post("/api/auth/phone-pilot/verify",json={"challenge_id":current,"code":"123456",**prior}).status_code==403
    assert len(calls)==1
    assert verify(c,current).status_code==200
