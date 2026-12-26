"""Offline synthetic QA of private phone-first customer pilot. No real SMS or provider call."""
from datetime import datetime,timedelta,timezone
import pytest
from test_functional import qa,run,PASS,h
import server,otp_login,phone_pilot

PHONE='+919000000000'
@pytest.fixture
def pilot(qa,monkeypatch):
    for k,v in {'OTP_PHONE_FIRST_PILOT':'1','STAGING_MODE':'1','ENDLESS_PATH_DEPLOYMENT':'preview','OTP_MODE':'sms','OTP_STAGING_PILOT_EMAIL':'customer@example.com','OTP_STAGING_ALLOWED_PHONE':PHONE,'STAGING_ACCESS_PASSWORD':'fictional-review-'+'x'*32,'OTP_SIGNING_SECRET':'fictional-signing-'+'x'*32,'OTP_SMS_PROVIDER':'messagecentral','MC_AUTH_TOKEN':'mock-only'}.items():monkeypatch.setenv(k,v)
    run(qa.db.users.update_one({'_id':qa.ids['customer']},{'$set':{'phone':'9000000000'}}))
    provider=[]
    async def fake(method,path,params):
        provider.append((method,path,params.copy()))
        if path=='/send':return True,{'responseCode':200,'data':{'verificationId':'123','timeout':60}}
        return True,{'responseCode':200 if params['code']=='123456' else 702,'data':{'verificationId':'123','verificationStatus':'VERIFICATION_COMPLETED' if params['code']=='123456' else 'VERIFICATION_FAILED'}}
    monkeypatch.setattr(otp_login,'mc_call',fake)
    async def no_test_delay(started):pass
    monkeypatch.setattr(phone_pilot,'wait_failed_window',no_test_delay)
    return qa,provider

def begin(q,phone=PHONE):
    r=q.c.post('/api/auth/phone-pilot/begin',json={'phone':phone,'consent':True});assert r.status_code==202,r.text
    ack=r.json();assert set(ack)=={'otp_required','challenge_id','channel','expires_in','message'} and ack['otp_required'] and ack['channel']=='sms';assert 'access_token' not in ack and PHONE not in str(ack)
    return ack

def verify(q,ch,code='123456',route='phone-pilot'):
    return q.c.post('/api/auth/'+route+'/verify',json={'challenge_id':ch,'code':code})

def test_default_off_and_no_production_activation(pilot,monkeypatch):
    q,c=pilot
    for k in ('OTP_PHONE_FIRST_PILOT','STAGING_MODE','ENDLESS_PATH_DEPLOYMENT','OTP_MODE','OTP_STAGING_PILOT_EMAIL','OTP_STAGING_ALLOWED_PHONE','STAGING_ACCESS_PASSWORD','OTP_SIGNING_SECRET','MC_AUTH_TOKEN'):
        with monkeypatch.context() as m:
            m.delenv(k,raising=False)
            assert q.c.get('/api/auth/phone-pilot/capability').json()=={'enabled':False}
            assert q.c.post('/api/auth/phone-pilot/begin',json={'phone':PHONE,'consent':True}).status_code==404
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','production')
    assert q.c.get('/api/auth/phone-pilot/capability').json()=={'enabled':False}
    assert q.c.post('/api/auth/phone-pilot/begin',json={'phone':PHONE,'consent':True}).status_code==404
    assert not c

def test_capability_shows_only_flag(pilot):
    q,c=pilot;r=q.c.get('/api/auth/phone-pilot/capability');assert r.json()=={'enabled':True} and 'no-store' in r.headers['cache-control'] and not c

def test_phone_normalization_and_success_only_after_provider_verification(pilot):
    q,c=pilot;ch=begin(q,'90000-00000')['challenge_id'];assert c[0][1]=='/send';assert q.c.get('/api/auth/me').status_code==401
    r=verify(q,ch);assert r.status_code==200 and r.json()['user']['role']=='customer';token=r.json()['access_token'];assert q.c.get('/api/auth/me',headers=h(token)).status_code==200;assert q.c.get('/api/bookings/customer/me',headers=h(token)).status_code==200;assert q.c.get('/api/bookings/provider/me',headers=h(token)).status_code==403
    assert verify(q,ch).status_code==400 and len(c)==2

def test_mismatched_numbers_generic_response_no_delivery(pilot):
    q,c=pilot
    for phone in ('not-a-number','8000000000','+918000000000'):
        ack=begin(q,phone);assert verify(q,ack['challenge_id']).status_code==400
    assert not c and run(q.db.users.count_documents({}))==3
    ok=begin(q);assert len(c)==1 and set(ok)==set(ack) and ok['message']==ack['message'] and ok['expires_in']==ack['expires_in']

@pytest.mark.parametrize('role',['provider','admin'])
def test_never_other_roles_even_if_config_email_and_phone_match(pilot,monkeypatch,role):
    q,c=pilot;monkeypatch.setenv('OTP_STAGING_PILOT_EMAIL',role+'@example.com');run(q.db.users.update_one({'_id':q.ids[role]},{'$set':{'phone':PHONE}}))
    assert verify(q,begin(q)['challenge_id']).status_code==400 and not c

def test_saved_phone_mismatch_and_inactive_user_no_delivery(pilot):
    q,c=pilot;run(q.db.users.update_one({'_id':q.ids['customer']},{'$set':{'phone':'8000000000'}}));assert verify(q,begin(q)['challenge_id']).status_code==400 and not c
    run(q.db.users.update_one({'_id':q.ids['customer']},{'$set':{'phone':PHONE,'is_active':False}}));assert verify(q,begin(q)['challenge_id']).status_code==400 and not c

def test_no_account_creation_on_unknown_email(pilot,monkeypatch):
    q,c=pilot;monkeypatch.setenv('OTP_STAGING_PILOT_EMAIL','missing@example.invalid');assert verify(q,begin(q)['challenge_id']).status_code==400 and not c and run(q.db.users.count_documents({}))==3

def test_password_otp_and_phone_pilot_challenges_cannot_cross(pilot):
    q,c=pilot;ch=begin(q)['challenge_id'];assert verify(q,ch,route='otp').status_code==400 and len(c)==1
    assert verify(q,ch).status_code==200
    run(q.db.otp_challenges.update_one({'_id':str(q.ids['customer'])},{'$set':{'next_send':datetime.now(timezone.utc)-timedelta(seconds=1)}}))
    p=q.c.post('/api/auth/login',json={'email':'customer@example.com','password':PASS});assert p.status_code==200 and p.json()['otp_required']
    pwd=p.json()['challenge_id'];assert verify(q,pwd).status_code==400;assert verify(q,pwd,route='otp').status_code==200

def test_attempt_limit_and_cooldown(pilot):
    q,c=pilot;ch=begin(q)['challenge_id'];decoy=begin(q)['challenge_id'];assert ch!=decoy and len(c)==1
    assert verify(q,decoy).status_code==400
    for _ in range(5):assert verify(q,ch,'000000').status_code==400
    assert verify(q,ch).status_code==400 and len(c)==6

def test_expired_and_destination_change_reject_without_provider(pilot):
    q,c=pilot;ch=begin(q)['challenge_id'];run(q.db.otp_challenges.update_one({'challenge_id':ch},{'$set':{'expires_at':datetime.now(timezone.utc)-timedelta(seconds=1)}}));assert verify(q,ch).status_code==400 and len(c)==1
    run(q.db.otp_challenges.update_one({'challenge_id':ch},{'$set':{'expires_at':datetime.now(timezone.utc)+timedelta(seconds=59)}}));run(q.db.users.update_one({'_id':q.ids['customer']},{'$set':{'phone':'8000000000'}}));assert verify(q,ch).status_code==400 and len(c)==1

def test_delivery_failure_generic_no_session(pilot,monkeypatch):
    q,c=pilot
    async def fail(*args):return False,{'responseCode':500}
    monkeypatch.setattr(otp_login,'mc_call',fail);ch=begin(q)['challenge_id'];assert verify(q,ch).status_code==400
    rec=run(q.db.otp_challenges.find_one({'challenge_id':ch}));assert rec and not rec['delivered']

def test_daily_global_cap_and_destination_limit(pilot):
    q,c=pilot
    for _ in range(10):begin(q,'8000000000')
    assert verify(q,begin(q)['challenge_id']).status_code==400 and not c

def test_revoked_feature_rejects_existing_phone_session(pilot,monkeypatch):
    q,c=pilot;ch=begin(q)['challenge_id'];r=verify(q,ch);assert r.status_code==200;t=r.json()['access_token'];assert q.c.get('/api/auth/me',headers=h(t)).status_code==200
    monkeypatch.setenv('OTP_PHONE_FIRST_PILOT','0');assert q.c.get('/api/auth/me',headers=h(t)).status_code==401
    assert verify(q,ch).status_code==404

def test_password_login_unchanged_for_nonpilot_role(pilot):
    q,c=pilot;r=q.c.post('/api/auth/login',json={'email':'admin@example.com','password':PASS});assert r.status_code==200 and r.json()['access_token'] and not c

def test_otp_record_does_not_store_number_or_code(pilot):
    q,c=pilot;ch=begin(q)['challenge_id'];r=run(q.db.otp_challenges.find_one({'challenge_id':ch}));assert r['purpose']=='phone_pilot' and len(r['recipient_binding'])==64 and r['code_digest'] is None and PHONE not in repr(r) and '123456' not in repr(r)

def test_explicit_sms_consent_required(pilot):
    q,c=pilot
    assert q.c.post('/api/auth/phone-pilot/begin',json={'phone':PHONE}).status_code==422
    assert q.c.post('/api/auth/phone-pilot/begin',json={'phone':PHONE,'consent':False}).status_code==422
    for value in (1,'true','1',None):
        assert q.c.post('/api/auth/phone-pilot/begin',json={'phone':PHONE,'consent':value}).status_code==422
    assert not c

def test_failure_padding_called_for_wrong_number_and_wrong_code(pilot,monkeypatch):
    q,c=pilot;windows=[]
    async def observe(started):windows.append(started)
    monkeypatch.setattr(phone_pilot,'wait_failed_window',observe)
    assert verify(q,begin(q,'8000000000')['challenge_id']).status_code==400
    assert verify(q,begin(q)['challenge_id'],'000000').status_code==400
    assert len(windows)==2

def test_review_gate_enforces_private_phone_endpoints(pilot,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from staging_gate import install_staging_gate
    q,calls=pilot
    app=FastAPI();app.include_router(server.api_router);install_staging_gate(app)
    client=TestClient(app,base_url='https://synthetic.testserver',raise_server_exceptions=False)
    request={'phone':PHONE,'consent':True}
    assert client.get('/api/auth/phone-pilot/capability').status_code==401
    assert client.post('/api/auth/phone-pilot/begin',json=request).status_code==401
    assert client.post('/api/auth/phone-pilot/verify',json={'challenge_id':'a'*43,'code':'123456'}).status_code==401
    assert not calls
    response=client.post('/__review',data={'code':'fictional-review-'+'x'*32},follow_redirects=False)
    assert response.status_code==303
    assert client.get('/api/auth/phone-pilot/capability').json()=={'enabled':True}
    ack=client.post('/api/auth/phone-pilot/begin',json=request);assert ack.status_code==202 and 'access_token' not in ack.json()
    result=client.post('/api/auth/phone-pilot/verify',json={'challenge_id':ack.json()['challenge_id'],'code':'123456'})
    assert result.status_code==200 and len(calls)==2 and 'no-store' in result.headers['cache-control']
    assert client.get('/api/auth/me',headers=h(result.json()['access_token'])).json()['role']=='customer'
