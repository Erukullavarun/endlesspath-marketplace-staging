"""Local synthetic OTP tests. Captured OTPs never leave this process."""
import asyncio, secrets
from datetime import datetime,timedelta,timezone
import pytest
from test_functional import qa,PASS,h,run
import server, otp_login

@pytest.fixture
def otpqa(qa,monkeypatch):
    monkeypatch.setenv("OTP_MODE","email")
    monkeypatch.setenv("OTP_SIGNING_SECRET",secrets.token_hex(32))
    monkeypatch.delenv("STAGING_MODE",raising=False)
    captured=[]
    async def send(channel,recipient,code,challenge):
        captured.append((channel,recipient,code,challenge))
    monkeypatch.setattr(otp_login,"deliver",send)
    return qa,captured

def begin(q):
    resp=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS})
    assert resp.status_code==200,resp.text
    result=resp.json();assert result.get("otp_required") is True and "access_token" not in result
    return result["challenge_id"]

def verify(q,ch,code):return q.c.post("/api/auth/otp/verify",json={"challenge_id":ch,"code":code})

def test_password_only_is_not_session(otpqa):
    q,c=otpqa;ch=begin(q)
    assert len(c)==1 and c[0][0]=="email" and c[0][1]=="customer@example.com" and len(c[0][2])==6
    assert q.c.get("/api/auth/me").status_code==401

def test_valid_code_issues_session(otpqa):
    q,c=otpqa;ch=begin(q);r=verify(q,ch,c[0][2])
    assert r.status_code==200 and r.json()["access_token"]
    assert q.c.get("/api/auth/me",headers=h(r.json()["access_token"])).status_code==200
    assert run(q.db.users.find_one({"_id":q.ids["customer"]}))["email_verified"] is True

def test_code_never_stored_plaintext(otpqa):
    q,c=otpqa;ch=begin(q)
    x=run(q.db.otp_challenges.find_one({"challenge_id":ch}))
    assert "code" not in x and x["code_digest"]!=c[0][2] and len(x["code_digest"])==64

def test_wrong_code_rejected_and_correct_still_works(otpqa):
    q,c=otpqa;ch=begin(q);right=c[0][2];wrong="000000" if right!="000000" else "000001"
    assert verify(q,ch,wrong).status_code==400
    assert verify(q,ch,right).status_code==200

def test_one_time_code_cannot_be_reused(otpqa):
    q,c=otpqa;ch=begin(q);assert verify(q,ch,c[0][2]).status_code==200;assert verify(q,ch,c[0][2]).status_code==400

def test_expired_code(otpqa):
    q,c=otpqa;ch=begin(q)
    run(q.db.otp_challenges.update_one({"challenge_id":ch},{"$set":{"expires_at":datetime.now(timezone.utc)-timedelta(seconds=1)}}))
    assert verify(q,ch,c[0][2]).status_code==400

def test_code_attempt_limit(otpqa):
    q,c=otpqa;ch=begin(q);right=c[0][2];wrong="000000" if right!="000000" else "000001"
    # Bounded normal negative tests against the local mock only, never deployed or third-party.
    for _ in range(5):assert verify(q,ch,wrong).status_code==400
    assert verify(q,ch,right).status_code==400

def test_send_cooldown(otpqa):
    q,c=otpqa;begin(q)
    r=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS})
    assert r.status_code==429 and len(c)==1

def test_wrong_password_does_not_send(otpqa):
    q,c=otpqa;r=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":"invalid"})
    assert r.status_code==401 and not c

def test_sms_channel_for_saved_phone(otpqa,monkeypatch):
    q,c=otpqa;monkeypatch.setenv("OTP_MODE","sms")
    run(q.db.users.update_one({"_id":q.ids["customer"]},{"$set":{"phone":"9000000000"}}))
    ch=begin(q);assert c[0][0]=="sms" and c[0][1]=="+919000000000"
    assert verify(q,ch,c[0][2]).status_code==200
    assert run(q.db.users.find_one({"_id":q.ids["customer"]}))["sms_verified"] is True

def test_staging_restricts_delivery(otpqa,monkeypatch):
    q,c=otpqa;monkeypatch.setenv("STAGING_MODE","1")
    monkeypatch.setenv("OTP_STAGING_ALLOWED_EMAIL","another@example.com")
    r=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS})
    assert r.status_code==403 and not c

def test_existing_password_session_rejected_when_otp_enabled(otpqa,monkeypatch):
    q,c=otpqa
    monkeypatch.setenv("OTP_MODE","off");t=q.token("customer");monkeypatch.setenv("OTP_MODE","email")
    assert q.c.get("/api/auth/me",headers=h(t)).status_code==401

def test_provider_failure_does_not_issue_session(otpqa,monkeypatch):
    q,c=otpqa
    async def fail(*args):raise otp_login.HTTPException(503,"Delivery unavailable")
    monkeypatch.setattr(otp_login,"deliver",fail)
    r=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS})
    assert r.status_code==503
    rec=run(q.db.otp_challenges.find_one({"_id":str(q.ids["customer"])}))
    assert rec and not rec["delivered"]

def test_daily_send_limit(otpqa):
    q,c=otpqa;now=datetime.now(timezone.utc); key=otp_login.digest("destination:customer@example.com:"+now.strftime("%Y-%m-%d"))
    run(q.db.otp_limits.insert_one({"_id":key,"count":10,"expires_at":now+timedelta(days=2)}))
    r=q.c.post("/api/auth/login",json={"email":"customer@example.com","password":PASS})
    assert r.status_code==429 and not c

@pytest.mark.parametrize('channel,endpoint,response_json', [
    ('email','https://api.resend.com/emails',{'id':'fictional-mail-id'}),
    ('sms','https://2factor.in/API/V1/OTP/SEND',{'status':'sent','session_id':'fictional-sms-id'}),
])
def test_delivery_adapter_contract_mock(monkeypatch,channel,endpoint,response_json):
    sent=[]
    from types import SimpleNamespace
    class MockClient:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return None
        async def post(self,url,json,headers):
            sent.append((url,json,headers))
            return SimpleNamespace(is_success=True,json=lambda:response_json)
    monkeypatch.setattr(otp_login.httpx,'AsyncClient',MockClient)
    monkeypatch.setenv('RESEND_API_KEY','fictional-only')
    monkeypatch.setenv('OTP_EMAIL_FROM','Fictional <qa@example.com>')
    monkeypatch.setenv('TWOFACTOR_API_KEY','fictional-only')
    monkeypatch.setenv('TWOFACTOR_OTP_TEMPLATE','LOGIN_OTP')
    recipient='qa@example.com' if channel=='email' else '+919000000000'
    run(otp_login.deliver(channel,recipient,'123456','fictional-challenge'))
    assert sent[0][0]==endpoint
    assert sent[0][1]['to']==([recipient] if channel=='email' else recipient)
