"""Actual local API booking creation/notification/admin details regression, fictional data."""
from datetime import datetime, timezone, timedelta
from bson import ObjectId
import pytest
from test_functional import qa,run,h
from test_cash_booking import other_actor

def notifications(q,headers):
    r=q.c.get('/api/notifications',headers=headers);assert r.status_code==200,r.text
    return r.json()
def api_booking(q,ch,method=None):
    local=datetime.now(timezone(timedelta(hours=5,minutes=30)))+timedelta(days=3)
    chosen=local.replace(hour=15,minute=30,second=0,microsecond=0).astimezone(timezone.utc).isoformat().replace('+00:00','Z')
    addr='FICTIONAL TEST ADDRESS — Flat 3 / Test Street'
    payload={'service_id':str(q.service),'scheduled_date':chosen,'service_address':addr,'notes':'PRIVATE SAMPLE NOTE'}
    if method:payload['payment_method']=method
    r=q.c.post('/api/bookings',headers=ch,json=payload);assert r.status_code==200,r.text
    return r.json(),chosen,addr

@pytest.mark.parametrize('method',[None,'cash'])
def test_immediate_persisted_confirmation_and_selected_partner_only(qa,method):
    c=qa.c;ch=h(qa.token('customer'));ph=h(qa.token('provider'));ah=h(qa.token('admin'))
    other=other_actor(qa,'customer')
    from test_booking_assignment import setup_partner
    from test_functional import login
    _,_,email=setup_partner(qa);other_partner=h(login(c,email))
    before={r:notifications(qa,x) for r,x in (('c',ch),('p',ph),('a',ah))}
    b,chosen,addr=api_booking(qa,ch,method)
    # Notification API reads the same committed record synchronously. There is
    # no queue, third party sender or phone permission in this foreground path.
    for r,headers,message in [('c',ch,'Booking request received'),('p',ph,'New order assigned to you'),('a',ah,'New booking request received')]:
        notice=notifications(qa,headers)
        assert notice['unread_count']==before[r]['unread_count']+1
        old_ids={x['id'] for x in before[r]['items']}
        matches=[x for x in notice['items'] if x['message']==message and x['id'] not in old_ids]
        assert len(matches)==1
        assert len({x['id'] for x in notice['items']})==len(notice['items'])
        assert addr not in str(notice) and 'PRIVATE SAMPLE NOTE' not in str(notice) and b['id'] not in str(notice)
        assert notifications(qa,headers)==notice
    own=notifications(qa,ch)['items'][0]['id']
    assert notifications(qa,other)['unread_count']==0
    assert notifications(qa,other_partner)['unread_count']==0
    assert c.post('/api/notifications/'+own+'/read',headers=other).status_code==404
    for _ in range(2):assert c.post('/api/notifications/'+own+'/read',headers=ch).status_code==200
    assert notifications(qa,ch)['unread_count']==before['c']['unread_count']
    assert run(qa.db.notification_reads.count_documents({}))==1
    # Physical time/address chosen by the customer appear in the admin-only
    # booking view exactly as persisted. No coordinates or client secret.
    raw=run(qa.db.bookings.find_one({'_id':ObjectId(b['id'])}))
    mine=next(x for x in c.get('/api/bookings/customer/me',headers=ch).json() if x['id']==b['id'])
    admin=c.get('/api/admin/bookings',headers=ah)
    assert admin.status_code==200 and admin.headers['Cache-Control']=='no-store, private'
    a=next(x for x in admin.json() if x['id']==b['id'])
    assert b['scheduled_date']==mine['scheduled_date']==raw['scheduled_date']==a['scheduled_date']==chosen
    assert b['service_address']==mine['service_address']==raw['service_address']==a['service_address']==addr
    assert datetime.fromisoformat(a['scheduled_date'].replace('Z','+00:00')).astimezone(timezone(timedelta(hours=5,minutes=30))).hour==15
    for headers in (ch,ph,other,other_partner):
        r=c.get('/api/admin/bookings',headers=headers);assert r.status_code==403 and addr not in r.text
    assert c.get('/api/admin/bookings').status_code==401

def test_admin_missing_legacy_address_stays_null(qa):
    r=qa.c.get('/api/admin/bookings',headers=h(qa.token('admin')))
    assert r.status_code==200
    old=next(x for x in r.json() if x['id']==str(qa.booking))
    assert old['service_address'] is None
