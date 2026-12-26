"""Actual local ASGI endpoint and fictional database; no live deployment or payment."""
from bson import ObjectId
from uuid import uuid4
from datetime import datetime,timezone,timedelta
from test_functional import qa,run,h,login,LATER
from test_booking_assignment import setup_partner
from mongomock_motor import AsyncMongoMockClient
import pytest
import admin_services

def roles(q):return {r:h(q.token(r)) for r in ('admin','customer','provider')}
def payload(q,**overrides):
    return {'request_id':str(uuid4()),'provider_id':str(q.ids['provider']),'category_id':str(q.category),
            'title':'Fictional ₹1 admin service','description':'Fictional private QA service only',
            'duration_minutes':45,'location':'Fictional locality','price_paise':100,'publish':True,**overrides}
def create(q,a,body):return q.c.post('/api/admin/services',headers=a,json=body)
def options(q,a):return q.c.get('/api/admin/services/options',headers=a)
def listings(q,a):return q.c.get('/api/services',headers=a).json()

def test_admin_only_and_no_default_price_in_normal_environment(qa):
    a=roles(qa)
    assert options(qa,{}).status_code==401
    assert create(qa,{},payload(qa)).status_code==401
    for r in ('customer','provider'):
        assert options(qa,a[r]).status_code==403
        assert create(qa,a[r],payload(qa)).status_code==403
    r=options(qa,a['admin']);assert r.status_code==200,r.text
    assert r.headers['Cache-Control']=='no-store, private'
    data=r.json()
    assert data['providers']==[{'id':str(qa.ids['provider']),'name':'QA provider'}]
    assert all(set(x)=={'id','name'} for x in data['categories']+data['providers'])
    assert data['fictional_qa'] is False and 'qa_default_price_paise' not in data
    assert 'email' not in r.text and 'phone' not in r.text
    assert run(qa.db.services.count_documents({}))==1

def test_qa_price_default_requires_exact_isolated_db_and_explicit_flags(monkeypatch):
    db=AsyncMongoMockClient()[admin_services.FICTIONAL_DB]
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','preview')
    monkeypatch.setenv('STAGING_MODE','1')
    monkeypatch.setenv('DB_NAME',admin_services.FICTIONAL_DB)
    assert run(admin_services.options(db))['fictional_qa'] is False
    monkeypatch.setenv('ENDLESSPATH_ADMIN_SERVICE_FICTIONAL_QA','1')
    assert run(admin_services.options(db))['qa_default_price_paise']==100
    other=AsyncMongoMockClient().ordinary
    assert 'qa_default_price_paise' not in run(admin_services.options(other))
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','production')
    assert 'qa_default_price_paise' not in run(admin_services.options(db))

@pytest.mark.parametrize('invalid',[{'provider_id':''},{'provider_id':'unknown'},{'category_id':'unknown'},{'title':'   '},{'description':'  '},{'location':' '},
    {'price_paise':0},{'price_paise':-100},{'price_paise':True},{'price_paise':'100'},{'price_paise':100.5},{'price_paise':1_000_000_001},
    {'duration_minutes':0},{'duration_minutes':'45'},{'publish':'true'},{'provider_name':'untrusted'},{'payment_review_status':'approved'},{'request_id':'not-a-uuid'}])
def test_invalid_no_insert(qa,invalid):
    a=h(qa.token('admin'));r=create(qa,a,payload(qa,**invalid))
    assert r.status_code in (403,404,409,422),r.text
    assert run(qa.db.services.count_documents({}))==1

def test_blocked_pending_or_deletion_provider_excluded(qa):
    a=roles(qa);pid=str(qa.ids['provider'])
    for status in ('pending','blocked','rejected'):
        run(qa.db.provider_profiles.update_one({'user_id':pid},{'$set':{'status':status}}))
        assert options(qa,a['admin']).json()['providers']==[]
        assert create(qa,a['admin'],payload(qa)).status_code==403
    run(qa.db.provider_profiles.update_one({'user_id':pid},{'$set':{'status':'approved'}}))
    run(qa.db.users.update_one({'_id':qa.ids['provider']},{'$set':{'is_active':False}}))
    assert options(qa,a['admin']).json()['providers']==[]
    assert create(qa,a['admin'],payload(qa)).status_code==403
    run(qa.db.users.update_one({'_id':qa.ids['provider']},{'$set':{'is_active':True}}))
    run(qa.db.account_deletion_requests.insert_one({'_id':pid,'status':'requested'}))
    assert options(qa,a['admin']).json()['providers']==[]
    assert create(qa,a['admin'],payload(qa)).status_code==409
    assert run(qa.db.services.count_documents({}))==1

def test_admin_draft_hidden_then_owner_can_publish_and_idempotent(qa):
    a=roles(qa);p=payload(qa,publish=False)
    first=create(qa,a['admin'],p);assert first.status_code==200,first.text
    result=first.json();assert result['price']==1 and result['is_active'] is False
    assert all(x['id']!=result['id'] for x in listings(qa,a['customer']))
    assert any(x['id']==result['id'] for x in qa.c.get('/api/services/provider/me',headers=a['provider']).json())
    assert create(qa,a['admin'],p).json()==result
    assert create(qa,a['admin'],{**p,'price_paise':200}).status_code==409
    assert run(qa.db.services.count_documents({}))==2
    raw=run(qa.db.services.find_one({'_id':ObjectId(result['id'])}))
    assert raw['payment_review_status']=='requires_review' and raw['created_by_admin_id']==str(qa.ids['admin'])
    r=qa.c.patch('/api/services/'+result['id']+'/visibility',headers=a['provider'],json={'is_active':True});assert r.status_code==200,r.text
    assert any(x['id']==result['id'] for x in listings(qa,a['customer']))
    assert run(qa.db.services.find_one({'_id':qa.service}))['price']==100

def test_explicit_publish_customer_booking_selected_partner_admin_details(qa):
    a=roles(qa);target,_,email=setup_partner(qa);other=h(login(qa.c,email))
    p=payload(qa,provider_id=target)
    r=create(qa,a['admin'],p);assert r.status_code==200,r.text
    s=r.json();assert s['provider_id']==target and s['price']==1 and s['is_active']
    assert any(x['id']==s['id'] for x in listings(qa,a['customer']))
    assert not any(x['id']==s['id'] for x in qa.c.get('/api/services/provider/me',headers=a['provider']).json())
    assert any(x['id']==s['id'] for x in qa.c.get('/api/services/provider/me',headers=other).json())
    chosen=(datetime.now(timezone(timedelta(hours=5,minutes=30)))+timedelta(days=2)).replace(hour=15,minute=30,second=0,microsecond=0).astimezone(timezone.utc).isoformat()
    addr='FICTIONAL QA flat, Test Street'
    result=qa.c.post('/api/bookings',headers=a['customer'],json={'service_id':s['id'],'scheduled_date':chosen,'service_address':addr})
    assert result.status_code==200,result.text
    b=result.json();assert b['provider_id']==target and b['price']==1 and b['payment_status']=='unpaid'
    found=[x for x in qa.c.get('/api/bookings/provider/me',headers=other).json() if x['id']==b['id']]
    assert len(found)==1 and found[0]['service_address']==addr
    assert all(x['id']!=b['id'] for x in qa.c.get('/api/bookings/provider/me',headers=a['provider']).json())
    admin=next(x for x in qa.c.get('/api/admin/bookings',headers=a['admin']).json() if x['id']==b['id'])
    assert admin['scheduled_date']==chosen and admin['service_address']==addr and admin['price']==1
    assert any(x['message']=='New order assigned to you' for x in qa.c.get('/api/notifications',headers=other).json()['items'])
    assert any(x['message']=='Booking request received' for x in qa.c.get('/api/notifications',headers=a['customer']).json()['items'])
    assert run(qa.db.payments.count_documents({}))==0 and run(qa.db.cashfree_orders.count_documents({}))==0
    assert run(qa.db.services.find_one({'_id':qa.service}))['price']==100

def test_omitted_publish_saves_draft_and_block_revokes_visibility(qa):
    a=roles(qa);p=payload(qa)
    p.pop('publish')
    r=create(qa,a['admin'],p);assert r.status_code==200,r.text
    assert r.json()['is_active'] is False
    listing=r.json()['id']
    assert all(x['id']!=listing for x in listings(qa,a['customer']))
    assert qa.c.patch('/api/services/'+listing+'/visibility',headers=a['provider'],json={'is_active':True}).status_code==200
    assert any(x['id']==listing for x in listings(qa,a['customer']))
    assert qa.c.patch('/api/admin/providers/'+str(qa.ids['provider'])+'/status',headers=a['admin'],params={'status':'blocked'}).status_code==200
    assert all(x['id']!=listing for x in listings(qa,a['customer']))
    r=qa.c.post('/api/bookings',headers=a['customer'],json={'service_id':listing,'scheduled_date':LATER,'service_address':'Fictional'})
    assert r.status_code in (403,409)
    assert run(qa.db.users.find_one({'_id':qa.ids['customer']}))['credits']==5

def test_concurrent_same_admin_request_one_insert(qa):
    from concurrent.futures import ThreadPoolExecutor
    a=h(qa.token('admin'));p=payload(qa)
    run(admin_services.ensure_indexes(qa.db))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(create,qa,a,p);second=pool.submit(create,qa,a,p)
        responses=[first.result(),second.result()]
    assert all(r.status_code==200 for r in responses),[r.status_code for r in responses]
    assert responses[0].json()==responses[1].json()
    assert run(qa.db.services.count_documents({}))==2

from test_marketplace import gateway

def test_admin_created_price_confirmed_by_mock_sandbox_only(qa,gateway):
    a=roles(qa);r=create(qa,a['admin'],payload(qa));assert r.status_code==200
    service=r.json()
    body={'request_id':str(uuid4()),'kind':'booking','service_id':service['id'],'scheduled_date':LATER,
          'service_address':'Fictional test address','expected_amount_paise':100}
    opened=qa.c.post('/api/cashfree/checkout',headers=a['customer'],json=body)
    assert opened.status_code==200,opened.text
    key=opened.json()['order_id'];assert gateway[0].call_args.args[0]['order_amount']==1.0
    gateway[1].return_value={'order_id':key,'order_amount':1,'order_currency':'INR','order_status':'PAID'}
    paid=qa.c.post('/api/cashfree/checkout/'+key+'/confirm',headers=a['customer'])
    assert paid.status_code==200 and paid.json()['status']=='paid'
    booking=run(qa.db.bookings.find_one({'payment_order_id':key}))
    assert booking['price']==1 and booking['payment_mode']=='cashfree_sandbox' and booking['provider_id']==str(qa.ids['provider'])
    assert qa.c.get('/api/admin/stats',headers=a['admin']).json()['total_revenue']==0
