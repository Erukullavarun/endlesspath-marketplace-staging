"""Coexistence checks: request-only deletion plus gated live/sandbox payments.
No external provider/network/credentials; all Mongo data are generated mock fixtures.
"""
from uuid import uuid4
from datetime import datetime, timezone
from unittest.mock import AsyncMock
import asyncio
import pytest
from fastapi import HTTPException
from test_functional import qa, run, h, PASS, LATER, server
from test_account_deletion import request, status, URL, WITHDRAW
from test_cashfree_live_candidate import prod, order_payload, start as live_start, confirm as live_confirm, headers as live_headers, signed, post_hook, remote
from test_marketplace import gateway, start as sandbox_start, confirm as sandbox_confirm, headers
import account_deletion as deletion
import cashfree_live


@pytest.mark.parametrize('role',['customer','provider'])
def test_pending_deletion_blocks_fresh_production_checkout(prod,role):
    actor=prod.token(role)
    result=request(prod,actor)
    assert result.status_code==202 and result.json()['status']=='requested'
    assert not result.json()['finalisation_available'] and not result.json()['deletion_completed']
    allowed=prod.c.get('/api/cashfree/eligibility/'+str(prod.service),headers=live_headers(prod,'customer'))
    assert allowed.json()=={'allowed':False}
    denied=prod.c.post('/api/cashfree/checkout',headers=live_headers(prod,'customer'),json=order_payload(prod))
    assert denied.status_code==409 and prod.create_mock.await_count==0
    assert run(prod.db.cashfree_live_orders.count_documents({}))==0
    assert run(prod.db.users.count_documents({}))==3


@pytest.mark.parametrize('role',['customer','provider'])
def test_inflight_live_payment_deletion_retains_receipt_and_requires_review(prod,role):
    before=run(prod.db.bookings.count_documents({}))
    body=order_payload(prod); order=live_start(prod,body); key=order['order_id']
    actor=prod.token(role)
    r=request(prod,actor);assert r.status_code==202 and 'unresolved_live_checkout' in r.json()['known_blockers']
    result=prod.c.get('/api/cashfree/checkouts',headers=live_headers(prod,'customer')).json()
    assert result[0]['order_id']==key and result[0]['has_session'] and not result[0]['can_resume']
    assert prod.c.post('/api/cashfree/checkout',headers=live_headers(prod,'customer'),json=body).status_code==409
    assert prod.c.post('/api/cashfree/checkout/'+key+'/resume',headers=live_headers(prod,'customer')).status_code==409
    assert prod.create_mock.await_count==1
    # Simulate money confirmed by Cashfree for a session already opened before the request.
    # No provider call leaves the process: the gateway method is an AsyncMock.
    prod.get_mock.return_value=remote(key)
    raw,hdr=signed(key)
    assert post_hook(prod,raw,hdr).json()['status']=='review'
    assert post_hook(prod,raw,hdr).json()['status']=='review'
    assert live_confirm(prod,key).json()['status']=='review'
    row=run(prod.db.cashfree_live_orders.find_one({'_id':key}))
    assert row['status']=='paid_pending_review' and row['settlement_status']=='not_reconciled'
    assert run(prod.db.bookings.count_documents({}))==before
    blockers=status(prod,actor)['known_blockers']
    assert {'unresolved_live_checkout','live_payment_reconciliation'}.issubset(blockers)
    queue=prod.c.get('/api/admin/account-deletion/requests',headers=h(prod.token('admin'))).json()['requests']
    assert len(queue)==1 and {'unresolved_live_checkout','live_payment_reconciliation'}.issubset(queue[0]['known_blockers'])
    assert set(queue[0])=={'account_id','role','requested_at','known_blockers','deletion_completed','finalisation_available'}
    assert run(prod.db.users.count_documents({}))==3 and prod.get_mock.await_count==1
    gross=prod.c.get('/api/admin/stats',headers=h(prod.token('admin'))).json()
    assert gross['production_gross_confirmed']==100 and gross['total_revenue']==0 and gross['production_paid_review_count']==1


def test_completed_paid_booking_retained_as_unresolved_financial_obligation(prod):
    key=live_start(prod)['order_id'];prod.get_mock.return_value=remote(key)
    result=live_confirm(prod,key).json();assert result['status']=='paid'
    booking=run(prod.db.bookings.find_one({'payment_order_id':key}))
    # Synthetic fixture state, not a real provider/customer status change.
    run(prod.db.bookings.update_one({'_id':booking['_id']},{'$set':{'status':'completed'}}))
    customer=prod.token('customer');provider=prod.token('provider')
    for actor in (customer,provider):
        r=request(prod,actor);assert r.status_code==202
        assert 'active_booking' not in r.json()['known_blockers']
        assert 'live_payment_reconciliation' in r.json()['known_blockers']
        assert r.json()['finalisation_available'] is False
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==1
    assert run(prod.db.cashfree_live_orders.count_documents({'_id':key,'status':'fulfilled'}))==1
    assert prod.c.delete(URL,headers=h(customer)).status_code==405
    assert run(prod.db.users.count_documents({}))==3


def test_live_payment_mismatch_is_closure_blocker_not_gross_revenue(prod):
    key=live_start(prod)['order_id'];prod.get_mock.return_value=remote(key,amount=99)
    assert live_confirm(prod,key).status_code==409
    r=request(prod,prod.token('customer'));assert r.status_code==202
    assert {'unresolved_live_checkout','live_payment_reconciliation'}.issubset(r.json()['known_blockers'])
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0
    stats=prod.c.get('/api/admin/stats',headers=h(prod.token('admin'))).json()
    assert stats['production_gross_confirmed']==0 and stats['production_payment_mismatch_count']==1


def test_withdraw_reopens_eligibility_but_not_captured_review(prod):
    key=live_start(prod)['order_id'];actor=prod.token('provider')
    assert request(prod,actor).status_code==202
    prod.get_mock.return_value=remote(key)
    assert live_confirm(prod,key).json()['status']=='review'
    withdraw=prod.c.post(URL+'/withdraw',headers=h(actor),json={'password':PASS,'confirmation':WITHDRAW})
    assert withdraw.status_code==200 and withdraw.json()['status']=='withdrawn'
    assert prod.c.get('/api/cashfree/eligibility/'+str(prod.service),headers=live_headers(prod,'customer')).json()['allowed'] is True
    # Support review already recorded; withdrawal does not create a booking/refund.
    assert live_confirm(prod,key).json()['status']=='review'
    assert run(prod.db.cashfree_live_orders.find_one({'_id':key}))['status']=='paid_pending_review'
    assert run(prod.db.bookings.count_documents({'payment_order_id':key}))==0


def test_live_pause_disables_resume_but_not_verification(prod,monkeypatch):
    key=live_start(prod)['order_id'];monkeypatch.setenv('CASHFREE_LIVE_NEW_CHECKOUTS','0')
    rows=prod.c.get('/api/cashfree/checkouts',headers=live_headers(prod,'customer')).json()
    assert len(rows)==1 and not rows[0]['can_resume']
    prod.get_mock.return_value=remote(key)
    assert live_confirm(prod,key).json()['status']=='paid'


@pytest.mark.parametrize('role',['customer','provider'])
def test_sandbox_pending_request_pauses_reopen_preserves_fulfilment(qa,gateway,role):
    old=sandbox_start(qa);key=old['order_id'];create,get_order=gateway
    actor=qa.token(role)
    assert request(qa,actor).status_code==202
    checkouts=qa.c.get('/api/cashfree/checkouts',headers=headers(qa,'customer')).json()
    assert checkouts[0]['order_id']==key and checkouts[0]['mode']=='sandbox' and not checkouts[0]['can_resume']
    denied=qa.c.post('/api/cashfree/checkout/'+key+'/resume',headers=headers(qa,'customer'))
    assert denied.status_code==409 and create.await_count==1
    get_order.return_value={'order_id':key,'order_status':'PAID','order_amount':100,'order_currency':'INR'}
    # As in the original sandbox fixture, a pre-existing test obligation remains verifiable.
    assert sandbox_confirm(qa,old).json()['status']=='paid'
    assert run(qa.db.bookings.count_documents({'payment_order_id':key}))==1
    assert run(qa.db.bookings.find_one({'payment_order_id':key}))['payment_mode']=='cashfree_sandbox'
    assert 'active_booking' in status(qa,actor)['known_blockers']


def test_otp_required_session_cannot_submit_unverified_deletion(qa,monkeypatch):
    token=qa.token('customer') # password-only session from mock fixture
    monkeypatch.setattr(server.otp_login,'required_for',lambda user:True)
    assert request(qa,token).status_code==401
    assert run(qa.db.account_deletion_requests.count_documents({}))==0
    assert run(qa.db.account_deletion_reauth_limits.count_documents({}))==0


def test_reauthentication_rate_limit_scoped_and_no_password_storage(qa,monkeypatch):
    monkeypatch.setattr(deletion,'REAUTH_ATTEMPT_LIMIT',3)
    customer=qa.token('customer')
    for _ in range(3):assert request(qa,customer,password='fictional-invalid').status_code==403
    denied=request(qa,customer,password=PASS)
    assert denied.status_code==429 and 1<=int(denied.headers['retry-after'])<=deletion.REAUTH_WINDOW_SECONDS
    assert run(qa.db.account_deletion_requests.count_documents({}))==0
    rows=run(qa.db.account_deletion_reauth_limits.find({}).to_list(10))
    assert len(rows)==1 and set(rows[0])=={'_id','expires_at','attempts'} and rows[0]['attempts']==4
    assert request(qa,qa.token('provider')).status_code==202


def test_atomic_reauthentication_budget_under_parallel_mock_requests(qa,monkeypatch):
    monkeypatch.setattr(deletion,'REAUTH_ATTEMPT_LIMIT',4)
    actor=str(qa.ids['customer'])
    async def one():
        try:await deletion.consume_reverification_attempt(qa.db,actor);return 'allowed'
        except HTTPException as e:assert e.status_code==429;return 'limited'
    async def race():return await asyncio.gather(*(one() for _ in range(10)))
    results=run(race())
    assert results.count('allowed')==4 and results.count('limited')==6
    assert run(qa.db.account_deletion_reauth_limits.count_documents({}))==1


def test_unknown_live_ledger_state_conservatively_blocks_request(qa):
    actor=str(qa.ids['customer']);run(qa.db.cashfree_live_orders.insert_one({'_id':'fictional-unknown-order', 'user_id':actor,'status':'unknown'}))
    r=request(qa,qa.token('customer'));assert r.status_code==202
    assert 'unresolved_live_checkout' in r.json()['known_blockers'] and not r.json()['finalisation_available']
