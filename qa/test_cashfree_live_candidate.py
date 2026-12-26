"""QA only. Every provider call is mocked; no actual credentials, database or network."""
import base64
import hashlib
import hmac
import json
from uuid import uuid4
from unittest.mock import AsyncMock
from datetime import timedelta

import httpx
import pytest
from bson import ObjectId
from mongomock_motor import AsyncMongoMockClient
from fastapi import HTTPException
from test_functional import qa, run, LATER, h
from test_marketplace import headers as base_headers
import server
import cashfree_live as live

ORIGIN='https://payments.fictional-endless-path.org'  # synthetic string, not accessed
DB_NAME='endlesspath_production_candidate'

def headers(q,role):return {**base_headers(q,role),'Origin':ORIGIN}

@pytest.fixture
def prod(qa,monkeypatch):
    db=AsyncMongoMockClient()[DB_NAME]
    for name in ('users','provider_profiles','categories','services','bookings'):
        docs=run(qa.db[name].find({}).to_list(100))
        if docs: run(db[name].insert_many(docs))
    monkeypatch.setattr(server,'db',db)
    qa.db=db
    vals={'DB_NAME':DB_NAME,'CASHFREE_LIVE_DB_NAME':DB_NAME,'CASHFREE_MODE':'production',
          'ENDLESS_PATH_DEPLOYMENT':'production','STAGING_MODE':'0',
          'CASHFREE_LIVE_RELEASE':'approved-physical-services-v1', 'CASHFREE_LIVE_SETTLEMENT_MODEL':'merchant-of-record-reviewed','CASHFREE_LIVE_NEW_CHECKOUTS':'1',
          'CASHFREE_LIVE_PUBLIC_ORIGIN':ORIGIN,'CASHFREE_LIVE_WEBHOOK_URL':ORIGIN+'/api/cashfree/live/webhook',
          'CASHFREE_LIVE_APP_ID':'fictional-live-app-id','CASHFREE_LIVE_SECRET':'fictional-local-signing-secret',
          'CASHFREE_LIVE_TERMS_URL':ORIGIN+'/terms','CASHFREE_LIVE_REFUND_POLICY_URL':ORIGIN+'/refund-policy','CASHFREE_LIVE_POLICY_VERSION':'2026-12-26-v1',
          **{flag:'1' for flag in live.APPROVALS}}
    for k,v in vals.items(): monkeypatch.setenv(k,v)
    run(db.payment_release_metadata.insert_one({'_id':'cashfree-live-v1','environment':'production','database':DB_NAME,
        'public_origin':ORIGIN,'approval':'physical-services-reviewed','policy_version':'2026-12-26-v1','settlement_model':'merchant-of-record-reviewed',
        'merchant_app_id_sha256':hashlib.sha256(b'fictional-live-app-id').hexdigest(),
        'terms_url':ORIGIN+'/terms','refund_policy_url':ORIGIN+'/refund-policy'}))
    run(db.users.update_one({'_id':qa.ids['customer']},{'$set':{'payment_environment':'production','payment_review_status':'approved'}}))
    run(db.users.update_one({'_id':qa.ids['provider']},{'$set':{'payment_environment':'production'}}))
    run(db.provider_profiles.update_one({'user_id':str(qa.ids['provider'])},{'$set':{'payment_environment':'production','settlement_review_status':'approved'}}))
    run(db.services.update_one({'_id':qa.service},{'$set':{'is_active':True,'payment_environment':'production','billing_class':'physical_service','payment_review_status':'approved'}}))
    create=AsyncMock(side_effect=lambda payload,key:{'order_id':payload['order_id'],'cf_order_id':'100123456','payment_session_id':'fictional-live-session'})
    get=AsyncMock()
    monkeypatch.setattr(live.LiveGateway,'create_order',create)
    monkeypatch.setattr(live.LiveGateway,'get_order',get)
    qa.create_mock=create;qa.get_mock=get
    return qa

def order_payload(q,**kw):
    return {'request_id':str(uuid4()),'kind':'booking','service_id':str(q.service),'scheduled_date':LATER,
            'service_address':'Fictional QA service address','accepted_policy_version':'2026-12-26-v1',**kw}

def start(q,body=None):
    r=q.c.post('/api/cashfree/checkout',headers=headers(q,'customer'),json=body or order_payload(q));assert r.status_code==200,r.text
    return r.json()

def confirm(q,key,role='customer'):
    return q.c.post('/api/cashfree/checkout/'+key+'/confirm',headers=headers(q,role))

def remote(key,amount=100,currency='INR',status='PAID',cf='100123456'):
    return {'order_id':key,'cf_order_id':cf,'order_status':status,'order_amount':amount,'order_currency':currency}

def signed(key,event='PAYMENT_SUCCESS_WEBHOOK',raw=None,secret='fictional-local-signing-secret'):
    raw=raw or json.dumps({'type':event,'data':{'order':{'order_id':key},'payment':{'payment_status':'SUCCESS'}}},separators=(',',':')).encode()
    ts='1798200000000'
    sig=base64.b64encode(hmac.new(secret.encode(),ts.encode()+raw,hashlib.sha256).digest()).decode()
    return raw,{'x-webhook-signature':sig,'x-webhook-timestamp':ts,'content-type':'application/json'}

def post_hook(q,raw,headers):return q.c.post('/api/cashfree/live/webhook',content=raw,headers=headers)

@pytest.mark.parametrize('flag',live.APPROVALS+('CASHFREE_LIVE_RELEASE','CASHFREE_LIVE_APP_ID','CASHFREE_LIVE_SECRET','CASHFREE_LIVE_SETTLEMENT_MODEL','CASHFREE_LIVE_TERMS_URL','CASHFREE_LIVE_REFUND_POLICY_URL','CASHFREE_LIVE_POLICY_VERSION'))
def test_all_external_release_flags_required(prod,monkeypatch,flag):
    monkeypatch.delenv(flag,raising=False)
    assert prod.c.get('/api/cashfree/config').json()=={'mode':'disabled','booking':False,'subscription':False}
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod))
    assert r.status_code==503
    assert prod.create_mock.await_count==prod.get_mock.await_count==0

@pytest.mark.parametrize('patch',[{'STAGING_MODE':'1'},{'ENDLESS_PATH_DEPLOYMENT':'preview'},
    {'CASHFREE_LIVE_DB_NAME':'staging_qa'},{'DB_NAME':'endlesspath_other_production'},
    {'CASHFREE_LIVE_PUBLIC_ORIGIN':'http://payments.fictional-endless-path.org'},
    {'CASHFREE_LIVE_PUBLIC_ORIGIN':'https://staging.fictional-endless-path.org'},
    {'CASHFREE_LIVE_WEBHOOK_URL':'https://different.fictional-endless-path.org/api/cashfree/live/webhook'},
    {'CASHFREE_SANDBOX_SECRET':'fictional-local-signing-secret'}, {'CASHFREE_MODE':'typo'}])
def test_misconfigured_production_never_falls_back(prod,monkeypatch,patch):
    for k,v in patch.items():monkeypatch.setenv(k,v)
    assert prod.c.get('/api/cashfree/config').json()['mode']=='disabled'
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod));assert r.status_code==503
    assert prod.create_mock.await_count==0

def test_dedicated_db_marker_required(prod):
    run(prod.db.payment_release_metadata.delete_many({}))
    assert prod.c.get('/api/cashfree/config').json()['mode']=='disabled'
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod));assert r.status_code==503
    assert prod.create_mock.await_count==0

@pytest.mark.parametrize('record', ['customer','service','provider','provider_user'])
def test_unreviewed_or_qa_records_cannot_reach_live_api(prod,record):
    target,query={'customer':(prod.db.users,{'_id':prod.ids['customer']}),'service':(prod.db.services,{'_id':prod.service}),
                  'provider':(prod.db.provider_profiles,{'user_id':str(prod.ids['provider'])}),
                  'provider_user':(prod.db.users,{'_id':prod.ids['provider']})}[record]
    run(target.update_one(query,{'$unset':{'payment_environment':''}}))
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod));assert r.status_code==409
    assert prod.create_mock.await_count==0


def test_provider_edit_requires_fresh_service_review(prod):
    svc=run(prod.db.services.find_one({'_id':prod.service}))
    body={'title':'Changed reviewed service','description':svc['description'],'category_id':str(prod.category),
          'price':100,'duration_minutes':60,'location':'Fictional service location'}
    r=prod.c.put('/api/services/'+str(prod.service),headers=headers(prod,'provider'),json=body);assert r.status_code==200,r.text
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod));assert r.status_code==409
    assert prod.create_mock.await_count==0


def test_customer_must_review_current_terms(prod):
    config=prod.c.get('/api/cashfree/config').json()
    assert config['terms_url']==ORIGIN+'/terms' and config['refund_policy_url']==ORIGIN+'/refund-policy'
    assert prod.c.get('/api/cashfree/eligibility/'+str(prod.service),headers=headers(prod,'customer')).json()['allowed'] is True
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod,accepted_policy_version='obsolete'))
    assert r.status_code==409 and prod.create_mock.await_count==0


def test_server_price_idempotent_and_separate_ledger(prod):
    body=order_payload(prod,order_amount=1,currency='USD',mode='sandbox')
    first=start(prod,body); second=start(prod,body)
    assert first==second and first['mode']=='production' and first['order_id'].startswith('epl_')
    assert prod.create_mock.await_count==1
    sent,idem=prod.create_mock.call_args.args
    assert sent['order_amount']==100 and sent['order_currency']=='INR' and idem==body['request_id']
    assert sent['order_meta']=={'notify_url':ORIGIN+'/api/cashfree/live/webhook'}
    assert run(prod.db.cashfree_orders.count_documents({}))==0
    assert run(prod.db.cashfree_live_orders.count_documents({}))==1
    assert prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json={**body,'notes':'changed'}).status_code==409


def test_production_subscription_and_legacy_payment_stays_blocked(prod):
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod,kind='subscription',plan='monthly'))
    assert r.status_code==403
    assert prod.c.post('/api/payments/create-order',headers=headers(prod,'customer'),json={'amount':9900,'currency':'INR','purpose':'subscription'}).status_code==403
    assert prod.c.post('/api/subscriptions',headers=headers(prod,'customer'),json={'plan_type':'monthly','amount':99,'payment_id':'fictional'}).status_code==403
    assert prod.create_mock.await_count==0
    assert prod.c.get('/api/subscriptions/me',headers=headers(prod,'customer')).json() is None


def test_pending_failed_remote_not_fulfilled(prod):
    order=start(prod); key=order['order_id'];prod.get_mock.return_value=remote(key,status='ACTIVE')
    r=confirm(prod,key);assert r.status_code==200 and r.json()['status']=='pending'
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0


@pytest.mark.parametrize('amount,currency',[(99,'INR'),(100,'USD'),(None,'INR')])
def test_wrong_amount_or_currency_never_fulfils(prod,amount,currency):
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key,amount,currency)
    r=confirm(prod,key);assert r.status_code==409
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0
    stats=prod.c.get('/api/admin/stats',headers=headers(prod,'admin')).json()
    assert stats['production_gross_confirmed']==0 and stats['production_payment_mismatch_count']==1


def test_wrong_provider_order_id_not_fulfilled(prod):
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key,cf='99999999')
    assert confirm(prod,key).status_code==409
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0


def test_webhook_signature_and_mode_separation(prod):
    key=start(prod)['order_id'];raw,hdr=signed(key)
    assert post_hook(prod,raw,{}).status_code==400
    assert post_hook(prod,raw+b' ',hdr).status_code==401
    sandbox_raw,sandbox_hdr=signed('ep_'+uuid4().hex)
    assert post_hook(prod,sandbox_raw,sandbox_hdr).json()['status']=='ignored'
    assert prod.c.post('/api/cashfree/webhook',content=raw,headers=hdr).status_code==503
    assert confirm(prod,'ep_'+uuid4().hex).status_code==404
    assert prod.get_mock.await_count==0


def test_signed_paid_callback_exactly_once_and_revenue_separation(prod):
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key)
    raw,hdr=signed(key)
    assert post_hook(prod,raw,hdr).json()['status']=='paid'
    assert post_hook(prod,raw,hdr).json()['status']=='paid'
    a=confirm(prod,key).json();assert a['status']=='paid' and a['mode']=='production'
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==1
    b=run(prod.db.bookings.find_one({'payment_order_id':key}));assert b['payment_mode']=='cashfree_production' and b['settlement_status']=='not_reconciled'
    run(prod.db.cashfree_orders.insert_one({'_id':'ep_fictional','status':'fulfilled','amount_paise':9900}))
    stats=prod.c.get('/api/admin/stats',headers=headers(prod,'admin')).json()
    assert stats['total_revenue']==0 and stats['production_gross_confirmed']==100 and stats['sandbox_payment_total']==99
    assert prod.create_mock.await_count==1 and prod.get_mock.await_count==1
    # Paid booking cancellation/rejection must go through a verified refund review, not a status-only change.
    assert prod.c.patch('/api/bookings/'+str(b['_id'])+'/status',headers=headers(prod,'customer'),json={'status':'cancelled'}).status_code==409
    assert prod.c.patch('/api/bookings/'+str(b['_id'])+'/status',headers=headers(prod,'provider'),json={'status':'rejected'}).status_code==409
    assert run(prod.db.bookings.find_one({'_id':b['_id']}))['status']=='pending'


def test_service_unavailable_after_payment_manual_review_not_auto_refund(prod):
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key)
    run(prod.db.services.update_one({'_id':prod.service},{'$set':{'is_active':False}}))
    assert confirm(prod,key).json()['status']=='review'
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0
    assert run(prod.db.cashfree_live_orders.find_one({'_id':key}))['status']=='paid_pending_review'
    stats=prod.c.get('/api/admin/stats',headers=headers(prod,'admin')).json()
    assert stats['production_paid_review_count']==1 and stats['production_gross_confirmed']==100 and stats['total_revenue']==0


def test_new_payments_paused_existing_reconciliation_available(prod,monkeypatch):
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key)
    monkeypatch.setenv('CASHFREE_LIVE_NEW_CHECKOUTS','0')
    config=prod.c.get('/api/cashfree/config').json();assert config['mode']=='production' and not config['booking'] and not config['subscription']
    assert prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod)).status_code==503
    assert confirm(prod,key).json()['status']=='paid'


def test_mock_transport_exact_production_host_and_idempotency(monkeypatch):
    calls=[]
    key='epl_'+uuid4().hex
    config=live.LiveConfig('fictional-id','fictional-secret',ORIGIN,ORIGIN+'/api/cashfree/live/webhook',DB_NAME,ORIGIN+'/terms',ORIGIN+'/refund-policy','2026-12-26-v1')
    orig=httpx.AsyncClient
    def handler(request):
        calls.append((request.method,str(request.url),request.headers.get('x-idempotency-key')))
        assert request.headers['x-api-version']=='2025-01-01'
        return httpx.Response(200,json=remote(key))
    monkeypatch.setattr(live.httpx,'AsyncClient',lambda **kw:orig(transport=httpx.MockTransport(handler),**kw))
    gateway=live.LiveGateway(config);idem=str(uuid4())
    run(gateway.create_order({'order_id':key},idem)); run(gateway.get_order(key))
    assert calls==[('POST','https://api.cashfree.com/pg/orders',idem),('GET','https://api.cashfree.com/pg/orders/'+key,None)]
    with pytest.raises(HTTPException):run(gateway.get_order('ep_'+uuid4().hex))
    assert len(calls)==2


def test_same_order_concurrent_confirmation_is_idempotent(prod):
    import asyncio
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key)
    async def race():
        cfg=live.get_config(prod.db); gateway=live.LiveGateway(cfg)
        return await asyncio.gather(*(live.confirm_checkout(prod.db,gateway,key,str(prod.ids['customer'])) for _ in range(8)))
    results=run(race());assert all(r['status']=='paid' for r in results),results
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==1

def test_failed_create_retry_same_request_and_provider_payload(prod):
    body=order_payload(prod); key='epl_'+body['request_id'].replace('-','')
    prod.create_mock.side_effect=[HTTPException(502,'fictional timeout'),{'order_id':key,'cf_order_id':'100123456','payment_session_id':'fictional-live-session'}]
    r=prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=body);assert r.status_code==502
    assert start(prod,body)['order_id']==key
    first,second=prod.create_mock.call_args_list
    assert first.args==second.args
    assert run(prod.db.cashfree_live_orders.count_documents({}))==1


def test_actual_verified_public_origin_required(prod):
    assert prod.c.post('/api/cashfree/checkout',headers=base_headers(prod,'customer'),json=order_payload(prod)).status_code==403
    assert prod.c.post('/api/cashfree/checkout',headers={**base_headers(prod,'customer'),'Origin':'https://unverified.fictional-endless-path.org'},json=order_payload(prod)).status_code==403
    assert start(prod)['mode']=='production'
    assert prod.create_mock.await_count==1


def test_changed_merchant_identity_requires_fresh_release_verification(prod,monkeypatch):
    monkeypatch.setenv('CASHFREE_LIVE_APP_ID','other-fictional-merchant-id')
    assert prod.c.get('/api/cashfree/config').json()['mode']=='disabled'
    assert prod.c.post('/api/cashfree/checkout',headers=headers(prod,'customer'),json=order_payload(prod)).status_code==503
    assert prod.create_mock.await_count==0


@pytest.mark.parametrize('mismatch',[remote('unused',amount=99),remote('unused',cf='99999999')])
def test_manual_review_never_auto_fulfills_on_later_matching_gateway_response(prod,mismatch):
    key=start(prod)['order_id'];prod.get_mock.return_value={**mismatch,'order_id':key}
    assert confirm(prod,key).status_code==409
    prod.get_mock.return_value=remote(key)
    assert confirm(prod,key).json()['status']=='review'
    raw,hdr=signed(key);assert post_hook(prod,raw,hdr).json()['status']=='review'
    assert prod.get_mock.await_count==1
    row=run(prod.db.cashfree_live_orders.find_one({'_id':key}))
    assert row['status']=='payment_mismatch_review' and 'verified_paid_at' not in row
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0

def test_late_verified_capture_after_expiry_stays_for_support_review(prod):
    key=start(prod)['order_id'];prod.get_mock.return_value=remote(key,status='EXPIRED')
    assert confirm(prod,key).json()['status']=='expired'
    prod.get_mock.return_value=remote(key)
    assert confirm(prod,key).json()['status']=='review'
    raw,hdr=signed(key);assert post_hook(prod,raw,hdr).json()['status']=='review'
    row=run(prod.db.cashfree_live_orders.find_one({'_id':key}))
    assert row['status']=='paid_pending_review' and row['settlement_status']=='not_reconciled' and row['verified_paid_at']
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0
    assert prod.get_mock.await_count==2
    assert prod.c.get('/api/cashfree/checkouts',headers=headers(prod,'customer')).json()[0]['can_resume'] is False
