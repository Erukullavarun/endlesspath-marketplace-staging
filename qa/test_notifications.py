"""Actual API endpoint tests with fictional data and mocked DB."""
from test_functional import qa, run, h, LATER
from datetime import datetime,timezone,timedelta
from bson import ObjectId

def setup(qa):
    c=qa.c
    ch=h(qa.token('customer'));ph=h(qa.token('provider'));ah=h(qa.token('admin'))
    # Explicit synthetic real endpoint booking, not a separate event writer.
    r=c.post('/api/bookings',headers=ch,json={'service_id':str(qa.service),'scheduled_date':LATER,'service_address':'PRIVATE SAMPLE HOME','notes':'PRIVATE SAMPLE NOTE'})
    assert r.status_code==200,r.text
    return c,ch,ph,ah,r.json()['id']

def test_auth_and_scope(qa):
    c,ch,ph,ah,bid=setup(qa)
    assert c.get('/api/notifications').status_code==401
    assert c.get('/api/notifications',headers=ah).status_code==200
    customer=c.get('/api/notifications',headers=ch)
    provider=c.get('/api/notifications',headers=ph)
    assert customer.status_code==provider.status_code==200
    assert customer.headers['Cache-Control']=='no-store'
    assert customer.json()['items'][0]['message']=='Booking request received'
    assert provider.json()['items'][0]['message']=='New order assigned to you'
    item=provider.json()['items'][0]
    assert set(item)=={'id','kind','message','at','read'}
    assert 'PRIVATE' not in provider.text
    assert 'PRIVATE' not in customer.text
    assert c.post('/api/notifications/'+item['id']+'/read',headers=ch).status_code==404

def test_read_stable_idempotent(qa):
    c,ch,ph,_,bid=setup(qa)
    first=c.get('/api/notifications',headers=ph).json()
    item=first['items'][0]['id']
    assert first['unread_count']>=1
    assert c.get('/api/notifications',headers=ph).json()==first
    for _ in range(2):
        r=c.post('/api/notifications/'+item+'/read',headers=ph)
        assert r.status_code==200 and r.json()['read']
    assert run(qa.db.notification_reads.count_documents({}))==1
    second=c.get('/api/notifications',headers=ph).json()
    assert second['unread_count']==first['unread_count']-1
    assert next(x for x in second['items'] if x['id']==item)['read']
    assert c.get('/api/notifications',headers=h(qa.token('provider'))).json()==second

def test_status_emits_after_committed_transition(qa):
    c,ch,ph,_,bid=setup(qa)
    initial=c.get('/api/notifications',headers=ch).json()
    r=c.patch('/api/bookings/'+bid+'/status',headers=ph,json={'status':'completed'})
    assert r.status_code!=200
    assert c.get('/api/notifications',headers=ch).json()==initial
    r=c.patch('/api/bookings/'+bid+'/status',headers=ph,json={'status':'accepted'})
    assert r.status_code==200,r.text
    newest=c.get('/api/notifications',headers=ch).json()
    assert newest['unread_count']==initial['unread_count']+1
    assert newest['items'][0]['message']=='Your booking was accepted'
    assert c.get('/api/notifications',headers=ch).json()==newest

def test_reassignment_removes_old_provider(qa):
    c,ch,ph,_,bid=setup(qa)
    old=c.get('/api/notifications',headers=ph).json()['items'][0]['id']
    raw=run(qa.db.users.find_one({'_id':qa.ids['provider']}))
    raw.pop('_id');raw['email']='other-provider@example.com';raw['full_name']='Fictional other'
    other=run(qa.db.users.insert_one(raw)).inserted_id
    run(qa.db.provider_profiles.insert_one({'user_id':str(other),'status':'approved'}))
    from test_functional import login
    new_headers=h(login(c,raw['email']))
    # Model committed atomic reassignment state independently of assignment
    # routes: new provider only receives the current-version notification.
    stamp=datetime.now(timezone.utc).isoformat()
    run(qa.db.bookings.update_one({'_id':ObjectId(bid)},{'$set':{'provider_id':str(other),'assignment_version':1},'$push':{'assignment_audit':{'target_provider_id':str(other),'version':1,'at':stamp}}}))
    assert old not in [x['id'] for x in c.get('/api/notifications',headers=ph).json()['items']]
    assert c.post('/api/notifications/'+old+'/read',headers=ph).status_code==404
    new=c.get('/api/notifications',headers=new_headers).json()['items']
    assert len(new)==1 and new[0]['id']!=old
    assert c.post('/api/notifications/'+new[0]['id']+'/read',headers=ph).status_code==404

def test_fixture_old_and_duplicate_events_are_bounded(qa):
    c,ch,ph,_,bid=setup(qa)
    now=datetime.now(timezone.utc).isoformat();old=(datetime.now(timezone.utc)-timedelta(days=31)).isoformat()
    run(qa.db.bookings.update_one({'_id':ObjectId(bid)},{'$push':{'timeline':{'$each':[{'status':'accepted','at':now},{'status':'accepted','at':now},{'status':'cancelled','at':old}]}}}))
    rows=c.get('/api/notifications',headers=ch).json()['items']
    assert len([x for x in rows if x['message']=='Your booking was accepted'])==1
    assert not any(x['message']=='Your booking was cancelled' for x in rows)

def test_disabled_account_cannot_read(qa):
    c,ch,ph,_,bid=setup(qa)
    run(qa.db.users.update_one({'_id':qa.ids['provider']},{'$set':{'is_active':False}}))
    assert c.get('/api/notifications',headers=ph).status_code==401

def test_actual_admin_assignment_notifies_only_new_provider_and_customer(qa):
    from test_booking_assignment import create,setup_partner,action
    from test_functional import login
    b=create(qa);customer=h(qa.token("customer"));old=h(qa.token("provider"))
    prior=qa.c.get("/api/notifications",headers=old).json()["items"]
    old_notice=prior[0]["id"]
    partner,target,email=setup_partner(qa)
    new=h(login(qa.c,email))
    assert qa.c.get("/api/notifications",headers=new).json()["unread_count"]==0
    assert action(qa,b,target,version=1).status_code==409
    assert qa.c.get("/api/notifications",headers=new).json()["unread_count"]==0
    r=action(qa,b,target);assert r.status_code==200,r.text
    assert old_notice not in [x["id"] for x in qa.c.get("/api/notifications",headers=old).json()["items"]]
    assert qa.c.get("/api/notifications",headers=new).json()["unread_count"]==1
    items=qa.c.get("/api/notifications",headers=customer).json()["items"]
    assert any(x["message"]=="Your booking was assigned to another partner" for x in items)
    assert qa.c.post("/api/notifications/"+old_notice+"/read",headers=old).status_code==404

def test_blocked_provider_retains_restricted_job_view_but_no_notification_reads(qa):
    c,ch,ph,ah,bid=setup(qa)
    item=c.get('/api/notifications',headers=ph).json()['items'][0]['id']
    resp=c.patch('/api/admin/providers/'+str(qa.ids['provider'])+'/status',headers=ah,params={'status':'blocked'})
    assert resp.status_code==200,resp.text
    assert c.get('/api/notifications',headers=ph).status_code==403
    assert c.post('/api/notifications/'+item+'/read',headers=ph).status_code==403
    job=next(x for x in c.get('/api/bookings/provider/me',headers=ph).json() if x['id']==bid)
    assert job['provider_access_restricted'] is True
    assert job['provider_work_allowed'] is False
    assert not job.get('service_address')
    assert 'PRIVATE SAMPLE HOME' not in str(job)
    assert c.get('/api/notifications',headers=ch).status_code==200

def test_requested_deletion_provider_has_no_new_order_alert_or_ack(qa):
    c,ch,ph,ah,bid=setup(qa)
    item=c.get('/api/notifications',headers=ph).json()['items'][0]['id']
    run(qa.db.account_deletion_requests.insert_one({'_id':str(qa.ids['provider']),'status':'requested'}))
    assert c.get('/api/notifications',headers=ph).status_code==403
    assert c.post('/api/notifications/'+item+'/read',headers=ph).status_code==403
    assert c.get('/api/notifications',headers=ch).status_code==200
