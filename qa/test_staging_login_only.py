"""Real ASGI routes using fictional accounts, no external OTP/gateway or Atlas."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_functional import qa, h, PASS, run, server, LATER
from staging_gate import install_staging_gate
from auth import decode_token
from datetime import datetime,timezone,timedelta

SECRET='Fictional-private-qa-login-test-key-do-not-use'

def stage(qa,monkeypatch):
    monkeypatch.setenv('STAGING_MODE','1');monkeypatch.setenv('STAGING_ACCESS_PASSWORD',SECRET)
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','preview');monkeypatch.setenv('OTP_MODE','off');monkeypatch.setenv('CASHFREE_MODE','sandbox');monkeypatch.delenv('FOREGROUND_GPS_ENABLED',raising=False);monkeypatch.delenv('MATCHED_DISPATCH_QA',raising=False)
    app=FastAPI();app.include_router(server.api_router)
    async def authorize(token):return await server.get_current_user(decode_token(token))
    install_staging_gate(app,login_only=True,authorize=authorize)
    return TestClient(app,base_url='https://testserver',raise_server_exceptions=False)

def login(c,role):
    r=c.post('/api/auth/login',json={'email':role+'@example.com','password':PASS});assert r.status_code==200,r.text
    assert 'ep_review' not in r.cookies and 'access_token' in r.json()
    return h(r.json()['access_token'])

def test_direct_login_and_all_private_data_requires_auth(qa,monkeypatch):
    c=stage(qa,monkeypatch)
    root=c.get('/',follow_redirects=False);assert root.status_code==303 and root.headers['location']=='/login'
    assert c.post('/__review',data={'code':SECRET}).status_code==404
    assert c.get('/docs').status_code==404
    for path in ['/api/services','/api/categories','/api/admin/bookings','/api/admin/users','/api/bookings/customer/me','/api/bookings/provider/me','/api/notifications']:
        r=c.get(path);assert r.status_code==401,path
        assert r.headers['x-robots-tag']=='noindex,nofollow' and 'no-store' in r.headers['cache-control']
    assert c.get('/api/services',headers={'Authorization':'Bearer forged'}).status_code==401
    for path in ['/api/auth/register','/api/auth/otp/verify','/api/auth/phone-pilot/begin','/api/auth/phone-pilot/verify']:
        assert c.post(path,json={}).status_code==403
    assert c.get('/api/auth/phone-pilot/capability').json()=={'enabled':False,'login_only':True}
    ch=login(c,'customer');ph=login(c,'provider');ah=login(c,'admin')
    assert c.get('/api/auth/me',headers=ch).json()['role']=='customer'
    assert c.get('/api/categories',headers=ch).status_code==200
    assert c.get('/api/admin/bookings',headers=ch).status_code==403
    assert c.get('/api/bookings/provider/me',headers=ch).status_code==403
    assert c.get('/api/admin/users',headers=ph).status_code==403
    assert c.get('/api/admin/bookings',headers=ah).status_code==200
    run(qa.db.users.update_one({'_id':qa.ids['provider']},{'$set':{'is_active':False}}));assert c.get('/api/services',headers=ph).status_code==401

def test_login_limit_is_atomic_and_not_storing_email(qa,monkeypatch):
    c=stage(qa,monkeypatch)
    for i in range(10):
        r=c.post('/api/auth/login',json={'email':'customer@example.com','password':'wrong'});assert r.status_code==401,r.text
    r=c.post('/api/auth/login',json={'email':'customer@example.com','password':PASS});assert r.status_code==429,r.text
    rows=run(qa.db.staging_login_limits.find({}).to_list(10));assert len(rows)==3 and all('customer@example.com' not in str(x) for x in rows)
    assert all('expires_at' in x for x in rows)
    assert login(c,'provider')

def test_no_otp_provider_even_if_flag_misconfigured(qa,monkeypatch):
    c=stage(qa,monkeypatch);monkeypatch.setenv('OTP_MODE','sms');monkeypatch.setenv('OTP_STAGING_PILOT_EMAIL','customer@example.com');monkeypatch.setenv('OTP_PHONE_FIRST_PILOT','1')
    async def should_not_send(*args,**kwargs):raise AssertionError('Unexpected provider call')
    monkeypatch.setattr(server.otp_login,'begin',should_not_send)
    r=c.post('/api/auth/login',json={'email':'customer@example.com','password':PASS});assert r.status_code==403,r.text
    assert c.get('/api/auth/phone-pilot/capability').json()=={'enabled':False,'login_only':True}
    assert c.post('/api/auth/phone-pilot/begin',json={'phone':'+919999999999','consent':True}).status_code==403
    assert login(c,'provider')

def test_end_to_end_roles_and_cash_without_review_cookie(qa,monkeypatch):
    c=stage(qa,monkeypatch);ch=login(c,'customer');ph=login(c,'provider');ah=login(c,'admin')
    r=c.post('/api/bookings',headers=ch,json={'service_id':str(qa.service),'scheduled_date':LATER,'service_address':'Fictional address','payment_method':'cash'});assert r.status_code==200,r.text;bid=r.json()['id'];assert r.json()['payment_status']=='cash_due'
    assert any(b['id']==bid for b in c.get('/api/bookings/provider/me',headers=ph).json());assert any(b['id']==bid for b in c.get('/api/admin/bookings',headers=ah).json())
    for step in ['accepted','on_the_way','in_progress','completed']:
        resp=c.patch('/api/bookings/'+bid+'/status',headers=ph,json={'status':step});assert resp.status_code==200,resp.text
    b=next(b for b in c.get('/api/bookings/customer/me',headers=ch).json() if b['id']==bid);assert b['status']=='completed' and b['payment_status']=='cash_due'
    r=c.patch('/api/bookings/'+bid+'/cash/report',headers=ph,json={'amount_paise':10000});assert r.status_code==200,r.text
    assert r.json()['cash_verified'] is False
    assert c.get('/api/notifications',headers=ch).status_code==200
    assert c.get('/api/notifications',headers=ph).status_code==200
    assert c.post('/api/cashfree/live/webhook',content=b'{}').status_code==401
