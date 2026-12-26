"""Actual local API; fictional customer fixtures, mocked provider/database."""
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from bson import ObjectId
import pytest
from test_functional import qa,run,h,LATER
from test_marketplace import gateway,headers,start,confirm
import membership

def get(q,role='customer'):
    return q.c.get('/api/memberships',headers=headers(q,role))
def enable(monkeypatch,which='SANDBOX'):
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','preview')
    monkeypatch.setenv('CASHFREE_MODE','sandbox')
    monkeypatch.setenv('ENDLESSPATH_MEMBERSHIP_'+which+'_ENABLED','1')
def create(q,plan):
    return q.c.post('/api/cashfree/checkout',headers=headers(q,'customer'),json={'request_id':str(uuid4()),'kind':'subscription','plan':plan})
def member(q,plan,start,membership_origin='fictional_qa_fixture',uid=None):
    row={'user_id':uid or str(q.ids['customer']),'plan_type':plan,'amount':membership.PLAN_AMOUNTS[plan]/100,
         'start_date':start.isoformat(),'end_date':membership.six_months_after(start).isoformat(),'is_active':True,
         'membership_origin':membership_origin,'payment_id':'fictional-membership-'+uuid4().hex}
    ref=run(q.db.subscriptions.insert_one(row)).inserted_id
    return ref,row
def messages(q,role):
    return q.c.get('/api/notifications',headers=headers(q,role)).json()['items']

def test_catalogue_and_default_off_no_payment(qa,gateway):
    assert qa.c.get('/api/memberships').status_code==401
    assert get(qa,'provider').status_code==403
    assert get(qa,'admin').status_code==403
    r=get(qa);d=r.json()
    assert r.headers['Cache-Control']=='no-store' and d['current_plan']=='basic'
    assert [p['amount_paise'] for p in d['plans']]==[0,29900,59900]
    assert [p['duration_months'] for p in d['plans']]==[None,6,6]
    assert d['auto_renew'] is False and d['live_checkout_enabled'] is False
    assert all(p['normal_booking'] for p in d['plans'])
    for plan in ('monthly','yearly','advance','elite'):
        assert create(qa,plan).status_code==403
    assert gateway[0].await_count==0
    cash=qa.c.post('/api/bookings',headers=headers(qa,'customer'),json={'service_id':str(qa.service),'scheduled_date':LATER,'payment_method':'cash'})
    assert cash.status_code==200
    assert qa.c.get('/api/cashfree/config').json()['booking'] is True

@pytest.mark.parametrize('plan,price',[('advance',299),('elite',599)])
def test_linked_verified_sandbox_membership_and_receipt_once(qa,gateway,monkeypatch,plan,price):
    enable(monkeypatch)
    first=create(qa,plan);assert first.status_code==200,first.text
    key=first.json()['order_id']
    assert gateway[0].call_args.args[0]['order_amount']==price
    assert get(qa).json()['current_plan']=='basic'
    assert create(qa,plan).status_code==409
    gateway[1].return_value={'order_id':key,'order_amount':price,'order_currency':'INR','order_status':'PAID'}
    result=confirm(qa,first.json()).json();assert result['status']=='paid',result
    assert confirm(qa,first.json()).json()==result
    row=run(qa.db.subscriptions.find_one({'payment_id':'cashfree:'+key}))
    assert membership.date(row['end_date'])==membership.six_months_after(membership.date(row['start_date']))
    d=get(qa).json();assert d['active']['origin']=='cashfree_sandbox' and d['current_plan']==plan and d['auto_renew'] is False
    uid=str(qa.ids['customer'])
    assert run(membership.active_elite(qa.db,uid))==(plan=='elite')
    assert run(membership.active_elite(qa.db,uid,datetime.now(timezone.utc)+timedelta(days=1))) is False
    ids=[x for x in messages(qa,'customer') if x['kind']=='membership_confirmed']
    assert len(ids)==1 and 'test only' in ids[0]['message'] and key not in str(ids)
    for role in ('provider','admin'):assert not any(x['kind'].startswith('membership_') for x in messages(qa,role))
    assert qa.c.post('/api/notifications/'+ids[0]['id']+'/read',headers=headers(qa,'customer')).status_code==200
    assert next(x for x in messages(qa,'customer') if x['id']==ids[0]['id'])['read']
    assert create(qa,'advance').status_code==409
    assert gateway[0].await_count==1
    run(qa.db.cashfree_orders.update_one({'_id':key},{'$set':{'status':'paid_pending_review'}}))
    assert get(qa).json()['current_plan']=='basic'
    assert not any(x['kind']=='membership_confirmed' for x in messages(qa,'customer'))

def test_fixture_only_expiry_and_account_fences(qa,monkeypatch):
    uid=str(qa.ids['customer']);start=datetime.now(timezone.utc)-timedelta(days=2)
    rid,row=member(qa,'elite',start)
    assert not run(membership.active_elite(qa.db,uid))
    enable(monkeypatch,'QA_FIXTURES')
    assert run(membership.active_elite(qa.db,uid,start))
    assert not run(membership.active_elite(qa.db,uid,start-timedelta(seconds=1)))
    assert not run(membership.active_elite(qa.db,uid,start.replace(tzinfo=None)))
    assert len([x for x in messages(qa,'customer') if x['kind']=='membership_confirmed'])==1
    old=datetime.now(timezone.utc)-timedelta(days=188)
    run(qa.db.subscriptions.update_one({'_id':rid},{'$set':{'start_date':old.isoformat(),'end_date':membership.six_months_after(old).isoformat()}}))
    assert not run(membership.active_elite(qa.db,uid))
    assert any(x['kind']=='membership_expired' for x in messages(qa,'customer'))
    run(qa.db.subscriptions.update_one({'_id':rid},{'$set':{'start_date':row['start_date'],'end_date':row['end_date']}}))
    run(qa.db.account_deletion_requests.insert_one({'_id':uid,'status':'requested'}))
    assert not run(membership.active_elite(qa.db,uid))
    assert not any(x['kind'].startswith('membership_') for x in messages(qa,'customer'))

def test_never_live_fake_or_ambiguous(qa,gateway,monkeypatch):
    uid=str(qa.ids['customer']);start=datetime.now(timezone.utc)-timedelta(days=2)
    enable(monkeypatch,'QA_FIXTURES')
    a,_=member(qa,'elite',start)
    b,_=member(qa,'advance',start)
    assert not run(membership.active_elite(qa.db,uid))
    run(qa.db.subscriptions.delete_one({'_id':b}))
    assert run(membership.active_elite(qa.db,uid))
    run(qa.db.subscriptions.update_one({'_id':a},{'$set':{'amount':1}}))
    assert not run(membership.active_elite(qa.db,uid))
    run(qa.db.subscriptions.update_one({'_id':a},{'$set':{'amount':599}}))
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','production')
    assert not run(membership.active_elite(qa.db,uid))
    assert get(qa).json()['live_checkout_enabled'] is False
    assert gateway[0].await_count==0

def test_calendar_month_end_clamps_not_180_days():
    assert membership.six_months_after(datetime(2026,8,31,12,tzinfo=timezone.utc))==datetime(2027,2,28,12,tzinfo=timezone.utc)
    assert membership.six_months_after(datetime(2027,8,31,12,tzinfo=timezone.utc))==datetime(2028,2,29,12,tzinfo=timezone.utc)
    assert membership.six_months_after(datetime(2026,1,31,12,tzinfo=timezone.utc))==datetime(2026,7,31,12,tzinfo=timezone.utc)

def test_unique_open_membership_claim_blocks_distinct_requests(qa,gateway,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    enable(monkeypatch)
    run(membership.ensure_indexes(qa.db))
    token=headers(qa,'customer')
    def submit(plan):
        return qa.c.post('/api/cashfree/checkout',headers=token,json={'request_id':str(uuid4()),'kind':'subscription','plan':plan})
    with ThreadPoolExecutor(max_workers=2) as pool:
        left=pool.submit(submit,'advance');right=pool.submit(submit,'elite')
        codes=sorted([left.result().status_code,right.result().status_code])
    assert codes==[200,409],codes
    assert gateway[0].await_count==1
    assert run(qa.db.cashfree_orders.count_documents({'membership_open_owner':str(qa.ids['customer'])}))==1
