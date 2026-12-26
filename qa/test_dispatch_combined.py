"""Actual local HTTP ASGI routes with synthetic DB and sequential transaction shim.
Never a real Mongo transaction/concurrency proof or live notification test.
"""
from datetime import datetime, timezone, timedelta
from test_functional import qa, run, h, login, LATER
from test_booking_assignment import setup_partner
import booking_dispatch as d


def enable(qa,monkeypatch):
    monkeypatch.setenv('MATCHED_DISPATCH_QA','enabled')
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','preview')
    monkeypatch.setenv('CASHFREE_MODE','sandbox')
    async def sequential(_db,cb): return await cb(None)
    monkeypatch.setattr(d,'transaction',sequential)
    run(qa.db.services.update_one({'_id':qa.service},{'$set':{'is_active':True}}))
    part,target,email=setup_partner(qa)
    windows=[{'start':(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat(),'end':(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()}]
    run(qa.db.provider_profiles.update_many({}, {'$set':{'accepting_requests':True,'dispatch_availability':windows}}))
    return h(qa.token('customer')),h(qa.token('provider')),h(login(qa.c,email)),part

def payload(qa):
    return {'service_id':str(qa.service),'scheduled_date':LATER,'service_address':'PRIVATE ADDRESS','notes':'PRIVATE NOTE','dispatch_preference':'matched_partners','dispatch_request_key':'synthetic_dispatch_key_001'}

def test_matched_excludes_cash_and_manual_and_deletion(qa,monkeypatch):
    ch,*_=enable(qa,monkeypatch)
    assert qa.c.post('/api/bookings',headers=ch,json={**payload(qa),'payment_method':'cash'}).status_code==422
    assert qa.c.post('/api/bookings',headers=ch,json={**payload(qa),'allow_partner_reassignment':True}).status_code==422
    run(qa.db.account_deletion_requests.insert_one({'_id':str(qa.ids['customer']),'status':'requested'}))
    assert qa.c.post('/api/bookings',headers=ch,json=payload(qa)).status_code!=200
    assert run(qa.db.bookings.count_documents({'dispatch_preference':'matched_partners'}))==0

def test_matched_actual_api_assignment_notifications_and_privacy(qa,monkeypatch):
    ch,ph,other,otherid=enable(qa,monkeypatch)
    response=qa.c.post('/api/bookings',headers=ch,json=payload(qa));assert response.status_code==200,response.text
    b=response.json();bid=b['id'];assert b['provider_id'] is None and b['dispatch_state']=='awaiting_partner';assert 'dispatch_offers' not in b
    history=qa.c.get('/api/bookings/customer/me',headers=ch);assert history.status_code==200,history.text
    row=next(x for x in history.json() if x['id']==bid);assert row['customer_job_pin'] is None and row['provider_live_location'] is None
    assert qa.c.get('/api/admin/bookings',headers=h(qa.token('admin'))).status_code==200
    a=qa.c.get('/api/dispatch/provider/offers',headers=ph);o=qa.c.get('/api/dispatch/provider/offers',headers=other);assert len(a.json())==len(o.json())==1 and 'PRIVATE' not in a.text and 'PRIVATE' not in o.text
    assert not qa.c.get('/api/notifications',headers=other).json()['items']
    assert all(x['id']!=bid for x in qa.c.get('/api/bookings/provider/me',headers=ph).json())
    offer=o.json()[0];res=qa.c.post(f"/api/dispatch/bookings/{bid}/offers/{offer['offer_id']}/accept",headers=other,json={'expected_version':0});assert res.status_code==200,res.text
    loser=a.json()[0];assert qa.c.post(f"/api/dispatch/bookings/{bid}/offers/{loser['offer_id']}/accept",headers=ph,json={'expected_version':0}).status_code==409
    rows=qa.c.get('/api/bookings/customer/me',headers=ch).json();row=next(x for x in rows if x['id']==bid);assert row['provider_id']==otherid and row['status']=='accepted'
    assert len(qa.c.get('/api/notifications',headers=other).json()['items'])==1
    assert any(x['message']=='Your booking was accepted' for x in qa.c.get('/api/notifications',headers=ch).json()['items'])
    assert 'PRIVATE' not in qa.c.get('/api/notifications',headers=other).text
    assert all(x['id']!=bid for x in qa.c.get('/api/bookings/provider/me',headers=ph).json())
    assert run(qa.db.users.find_one({'_id':qa.ids['customer']}))['credits']==4
    assert qa.c.patch(f'/api/bookings/{bid}/status',headers=other,json={'status':'completed'}).status_code==409
    for status in ['on_the_way','in_progress','completed']:
        result=qa.c.patch(f'/api/bookings/{bid}/status',headers=other,json={'status':status});assert result.status_code==200,result.text
    assert any(x['message']=='Your booking is complete' for x in qa.c.get('/api/notifications',headers=ch).json()['items'])

def test_offer_revalidated_after_service_edit_and_optout(qa,monkeypatch):
    ch,ph,other,otherid=enable(qa,monkeypatch);r=qa.c.post('/api/bookings',headers=ch,json=payload(qa));assert r.status_code==200
    assert qa.c.get('/api/dispatch/provider/offers',headers=ph).json()
    run(qa.db.services.update_one({'_id':qa.service},{'$set':{'price':999}}));assert not qa.c.get('/api/dispatch/provider/offers',headers=ph).json()
    run(qa.db.provider_profiles.update_one({'user_id':otherid},{'$set':{'accepting_requests':False}}));assert not qa.c.get('/api/dispatch/provider/offers',headers=other).json()
