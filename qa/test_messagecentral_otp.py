"""Synthetic tests; all provider calls mocked, no real SMS."""
from datetime import datetime, timedelta, timezone
import pytest
from test_functional import qa,run,PASS,h
from test_otp_login import otpqa,begin,verify
import otp_login

@pytest.fixture
def mc(otpqa,monkeypatch):
    q,c=otpqa
    monkeypatch.setenv("OTP_MODE","sms")
    monkeypatch.setenv("OTP_SMS_PROVIDER","messagecentral")
    monkeypatch.setenv("MC_AUTH_TOKEN","mock-only")
    run(q.db.users.update_one({"_id":q.ids["customer"]},{"$set":{"phone":"9000000000"}}))
    requests=[]
    async def request(method,path,params):
        requests.append((method,path,params.copy()))
        if path=="/send":return True,{"responseCode":200,"data":{"verificationId":"123","timeout":"60"}}
        return True,{"responseCode":200 if params["code"]=="123456" else 702,"data":{"verificationId":"123","verificationStatus":"VERIFICATION_COMPLETED" if params["code"]=="123456" else "VERIFICATION_FAILED"}}
    monkeypatch.setattr(otp_login,"mc_call",request)
    return q,requests

def test_mc_success_uses_provider_verification(mc):
    q,c=mc;ch=begin(q)
    assert c[0]==("POST","/send",{"countryCode":"91","mobileNumber":"9000000000","flowType":"SMS","otpLength":"6"})
    record=run(q.db.otp_challenges.find_one({"challenge_id":ch}))
    assert record["provider_id"]=="123" and record["code_digest"] is None
    assert verify(q,ch,"123456").status_code==200
    assert c[1]==("GET","/validateOtp",{"verificationId":"123","code":"123456"})
    assert verify(q,ch,"123456").status_code==400

def test_mc_wrong_code_rejected(mc):
    q,c=mc;ch=begin(q)
    assert verify(q,ch,"000000").status_code==400
    assert verify(q,ch,"123456").status_code==200

def test_mc_expired_no_remote_request(mc):
    q,c=mc;ch=begin(q)
    run(q.db.otp_challenges.update_one({"challenge_id":ch},{"$set":{"expires_at":datetime.now(timezone.utc)-timedelta(seconds=1)}}))
    assert verify(q,ch,"123456").status_code==400 and len(c)==1

def test_mc_staging_pilot_scoped(mc,monkeypatch):
    q,c=mc;monkeypatch.setenv("STAGING_MODE","1")
    monkeypatch.setenv("OTP_STAGING_PILOT_EMAIL","customer@example.com")
    monkeypatch.setenv("OTP_STAGING_ALLOWED_PHONE","+919000000000")
    ch=begin(q)
    assert verify(q,ch,"123456").status_code==200
    assert not otp_login.required_for({"email":"admin@example.com"})
    monkeypatch.delenv("STAGING_MODE")
    assert otp_login.required_for({"email":"admin@example.com"})

def test_mc_wrong_provider_id_denied(mc,monkeypatch):
    q,c=mc;ch=begin(q)
    async def fake(*args):return True,{"responseCode":200,"data":{"verificationId":"999","verificationStatus":"VERIFICATION_COMPLETED"}}
    monkeypatch.setattr(otp_login,"mc_call",fake)
    assert verify(q,ch,"123456").status_code==400

def test_mc_provider_send_failure(mc,monkeypatch):
    q,c=mc
    async def fake(*args):return False,{"responseCode":500}
    monkeypatch.setattr(otp_login,"mc_call",fake)
    r=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS})
    assert r.status_code==503
    rec=run(q.db.otp_challenges.find_one({"_id":str(q.ids["customer"])}))
    assert rec and not rec["delivered"]

def test_mc_pilot_requires_verified_session_but_preserves_demo_admin(mc,monkeypatch):
    q,requests=mc
    monkeypatch.setenv("OTP_MODE","off")
    old=q.token("customer")
    admin=q.token("admin")
    monkeypatch.setenv("OTP_MODE","sms")
    monkeypatch.setenv("STAGING_MODE","1")
    monkeypatch.setenv("OTP_STAGING_PILOT_EMAIL","customer@example.com")
    monkeypatch.setenv("OTP_STAGING_ALLOWED_PHONE","+919000000000")
    assert q.c.get("/api/auth/me",headers=h(old)).status_code==401
    assert q.c.get("/api/auth/me",headers=h(admin)).status_code==200
    assert len(requests)==0
    ch=begin(q)
    r=verify(q,ch,"123456")
    assert r.status_code==200
    assert q.c.get("/api/auth/me",headers=h(r.json()["access_token"])).status_code==200
