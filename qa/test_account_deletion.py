"""Local API request journey; synthetic records and fake gateway only."""
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4
import pytest
from test_functional import qa, run, h, PASS, NOW, LATER, register_data, server

URL='/api/auth/account-deletion'
CONFIRM='REQUEST_ACCOUNT_DELETION'
WITHDRAW='WITHDRAW_ACCOUNT_DELETION'

def request(qa, token, password=PASS, confirmation=CONFIRM):
    return qa.c.post(URL, headers=h(token), json={'password':password,'confirmation':confirmation})
def status(qa, token):
    r=qa.c.get(URL,headers=h(token)); assert r.status_code==200,r.text
    assert 'no-store' in r.headers['cache-control']
    return r.json()

def snapshot(qa, token):
    fields=['users','bookings','payments','subscriptions','services','provider_profiles','reviews','cashfree_orders']
    return {f:run(getattr(qa.db,f).find({}).to_list(100)) for f in fields}

def test_guest_cannot_submit_or_lookup(qa):
    assert qa.c.get(URL).status_code==401
    assert qa.c.post(URL,json={'password':PASS,'confirmation':CONFIRM}).status_code==401
    assert run(qa.db.account_deletion_requests.count_documents({}))==0

def test_invalid_password_and_missing_confirm_no_write(qa):
    t=qa.token('customer')
    assert request(qa,t,password='Wrong-fictional-password').status_code==403
    assert request(qa,t,confirmation='NO').status_code==422
    assert qa.c.post(URL,headers=h(t),json={'password':PASS,'confirmation':CONFIRM,'user_id':str(qa.ids['provider'])}).status_code==422
    assert run(qa.db.account_deletion_requests.count_documents({}))==0

def test_admin_cannot_self_service(qa):
    assert request(qa,qa.token('admin')).status_code==403
    assert run(qa.db.account_deletion_requests.count_documents({}))==0

def test_submit_idempotent_no_deletion_or_secret_persistence(qa):
    t=qa.token('customer');before=snapshot(qa,t)
    assert status(qa,t)['status']=='not_requested'
    a=request(qa,t);b=request(qa,t)
    assert a.status_code==202 and b.status_code==202
    assert a.json()['status']==b.json()['status']=='requested'
    assert a.json()['requested_at']==b.json()['requested_at']
    assert a.json()['deletion_completed'] is False and a.json()['finalisation_available'] is False
    assert snapshot(qa,t)==before
    rows=run(qa.db.account_deletion_requests.find({}).to_list(10)); assert len(rows)==1
    assert set(rows[0])=={'_id','status','requested_at','role'} and rows[0]['_id']==str(qa.ids['customer'])
    assert qa.c.get('/api/auth/me',headers=h(t)).status_code==200

def test_existing_terminal_booking_preserved_not_active_blocker(qa):
    t=qa.token('customer'); request(qa,t)
    assert 'active_booking' not in status(qa,t)['known_blockers']
    assert qa.c.get('/api/bookings/customer/me',headers=h(t)).status_code==200
    assert run(qa.db.bookings.count_documents({}))==1

def test_blocker_detected_on_active_booking_and_changes_after_terminal(qa):
    t=qa.token('customer')
    run(qa.db.bookings.update_one({'_id':qa.booking},{'$set':{'status':'accepted'}}))
    r=request(qa,t); assert r.status_code==202 and 'active_booking' in r.json()['known_blockers']
    assert r.json()['finalisation_available'] is False
    run(qa.db.bookings.update_one({'_id':qa.booking},{'$set':{'status':'completed'}}))
    assert 'active_booking' not in status(qa,t)['known_blockers']
    assert status(qa,t)['finalisation_available'] is False

def test_checkout_and_payment_and_subscription_blockers(qa):
    user=str(qa.ids['customer']);t=qa.token('customer')
    run(qa.db.cashfree_orders.insert_one({'_id':'local-mock-order','user_id':user,'status':'created'}))
    run(qa.db.payments.insert_one({'user_id':user,'status':'pending'}))
    run(qa.db.payments.insert_one({'user_id':user,'status':'success','purpose':'subscription','payment_id':'mock-not-fulfilled'}))
    run(qa.db.subscriptions.insert_one({'user_id':user,'is_active':True,'end_date':LATER}))
    assert request(qa,t).status_code==202
    assert set(status(qa,t)['known_blockers'])=={'unresolved_checkout','unresolved_payment','payment_fulfilment_review','active_subscription'}
    assert status(qa,t)['deletion_completed'] is False

def test_provider_direct_and_inflight_checkout_blocker(qa):
    user=str(qa.ids['provider']);t=qa.token('provider')
    run(qa.db.cashfree_orders.insert_one({'_id':'local-mock-order','user_id':str(qa.ids['customer']),'booking':{'provider_id':user},'status':'created'}))
    assert 'unresolved_checkout' in request(qa,t).json()['known_blockers']
    assert qa.c.get('/api/services').json()==[]
    assert qa.c.get('/api/categories').json()[0]['service_count']==0
    other=qa.token('customer')
    r=qa.c.post('/api/bookings',headers=h(other),json={'service_id':str(qa.service),'scheduled_date':LATER})
    assert r.status_code==409 and 'unavailable' in r.json()['detail'].lower()
    assert qa.c.get('/api/auth/me',headers=h(other)).json()['credits']==5
    # Provider's existing booking and service record still present.
    assert len(qa.c.get('/api/bookings/provider/me',headers=h(t)).json())==1
    assert run(qa.db.services.count_documents({}))==1

def test_pending_customer_stops_new_bookings_and_legacy_orders(qa):
    t=qa.token('customer');request(qa,t)
    r=qa.c.post('/api/bookings',headers=h(t),json={'service_id':str(qa.service),'scheduled_date':LATER}); assert r.status_code==409
    r=qa.c.post('/api/payments/create-order',headers=h(t),json={'amount':9900,'currency':'INR','purpose':'subscription'}); assert r.status_code==409
    assert not server.razorpay_client.order.create.called
    assert qa.c.get('/api/auth/me',headers=h(t)).json()['credits']==5

def test_cashfree_new_checkout_blocked_without_gateway_request(qa, monkeypatch):
    monkeypatch.setattr(server.cashfree_sandbox,'configured',lambda:True)
    api=AsyncMock();monkeypatch.setattr(server.cashfree_sandbox,'create_order',api)
    t=qa.token('customer');request(qa,t)
    r=qa.c.post('/api/cashfree/checkout',headers=h(t),json={'request_id':str(uuid4()),'kind':'subscription','plan':'monthly'})
    assert r.status_code==409 and not api.await_count
    assert run(qa.db.cashfree_orders.count_documents({}))==0

def test_existing_mock_cashfree_fulfilment_kept_while_requested(qa,monkeypatch):
    t=qa.token('customer'); key='ep_'+uuid4().hex
    from bson import ObjectId
    reference=ObjectId()
    run(qa.db.cashfree_orders.insert_one({'_id':key,'user_id':str(qa.ids['customer']),'kind':'subscription','plan':'monthly','amount_paise':9900,'status':'created','reference':reference}))
    request(qa,t)
    fake=AsyncMock(return_value={'order_id':key,'order_status':'PAID','order_currency':'INR','order_amount':99})
    monkeypatch.setattr(server.cashfree_sandbox,'get_order',fake)
    a=qa.c.post('/api/cashfree/checkout/'+key+'/confirm',headers=h(t)); b=qa.c.post('/api/cashfree/checkout/'+key+'/confirm',headers=h(t))
    assert a.status_code==b.status_code==200 and a.json()==b.json()
    assert run(qa.db.subscriptions.count_documents({}))==1
    assert 'active_subscription' in status(qa,t)['known_blockers'] and 'unresolved_checkout' not in status(qa,t)['known_blockers']

def test_withdraw_restores_availability_and_re_request(qa):
    t=qa.token('provider'); first=request(qa,t);assert qa.c.get('/api/services').json()==[]
    invalid=qa.c.post(URL+'/withdraw',headers=h(t),json={'password':'bad','confirmation':WITHDRAW});assert invalid.status_code==403
    r=qa.c.post(URL+'/withdraw',headers=h(t),json={'password':PASS,'confirmation':WITHDRAW});assert r.status_code==200 and r.json()['status']=='withdrawn'
    assert len(qa.c.get('/api/services').json())==1
    new=request(qa,t);assert new.status_code==202 and new.json()['status']=='requested'
    assert run(qa.db.account_deletion_requests.count_documents({}))==1

def test_duplicate_registration_does_not_grant_credits_or_replace_id(qa):
    t=qa.token('customer');request(qa,t)
    r=qa.c.post('/api/auth/register',json=register_data('customer@example.com','customer'))
    assert r.status_code==400
    data=qa.c.get('/api/auth/me',headers=h(t)).json();assert data['credits']==5 and data['id']==str(qa.ids['customer'])
    assert run(qa.db.users.count_documents({'email':'customer@example.com'}))==1

def test_admin_queue_and_other_account_isolation(qa):
    t=qa.token('customer');request(qa,t)
    provider=qa.token('provider')
    assert status(qa,provider)['status']=='not_requested'
    url='/api/admin/account-deletion/requests'
    assert qa.c.get(url,headers=h(t)).status_code==403
    r=qa.c.get(url,headers=h(qa.token('admin')));assert r.status_code==200 and 'no-store' in r.headers['cache-control'];d=r.json()
    assert d['total']==1 and d['requests'][0]['account_id']==str(qa.ids['customer'])
    assert 'email' not in d['requests'][0] and 'password' not in d['requests'][0]

def test_stale_inactive_token_cannot_submit(qa):
    t=qa.token('customer');run(qa.db.users.update_one({'_id':qa.ids['customer']},{'$set':{'is_active':False}}))
    assert request(qa,t).status_code==401
    assert run(qa.db.account_deletion_requests.count_documents({}))==0
