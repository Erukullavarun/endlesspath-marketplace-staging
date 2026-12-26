"""Local actual API notification regressions; fictional mock DB/payment only."""
from test_functional import qa,run,h,LATER
from test_marketplace import gateway,headers
from test_cashfree_final_review import seed_one,payload,create,confirm
from test_cash_booking import other_actor
from bson import ObjectId

def inbox(q,headers):
    r=q.c.get('/api/notifications',headers=headers)
    assert r.status_code==200,r.text
    return r.json()

def roles(q):return {r:h(q.token(r)) for r in ('customer','provider','admin')}

def messages(q,a):return [x['message'] for x in inbox(q,a)['items']]

def booking(q,a,method=None):
    p={'service_id':str(q.service),'scheduled_date':LATER,'service_address':'PRIVATE LOCATION','notes':'PRIVATE NOTES'}
    if method:p['payment_method']=method
    r=q.c.post('/api/bookings',headers=a['customer'],json=p)
    assert r.status_code==200,r.text
    return r.json()['id']

def transition(q,a,b,status,role='provider'):
    return q.c.patch('/api/bookings/'+b+'/status',headers=a[role],json={'status':status})

def test_three_role_committed_lifecycle_and_no_fake_arrival(qa):
    a=roles(qa);b=booking(qa,a)
    assert 'New order assigned to you' in messages(qa,a['provider'])
    assert 'New booking request received' in messages(qa,a['admin'])
    initial={r:inbox(qa,a[r]) for r in a}
    assert transition(qa,a,b,'in_progress').status_code==409
    assert {r:inbox(qa,a[r]) for r in a}==initial
    expected={
        'accepted':('Your booking was accepted','Booking accepted','Partner accepted a booking'),
        'on_the_way':('Your partner is on the way','Travel started for your booking','Partner started travel'),
        'in_progress':('Your service is in progress','Service started','Partner started service'),
        'completed':('Your booking is complete','Service completed','Booking completed')}
    for status,labels in expected.items():
        assert transition(qa,a,b,status).status_code==200
        for role,label in zip(a,labels):
            assert messages(qa,a[role]).count(label)==1
    for role in a:
        rows=inbox(qa,a[role])['items']
        assert not any('arrived' in x['message'].lower() for x in rows)
        assert all(set(x)=={'id','kind','message','at','read'} for x in rows)
        assert 'PRIVATE' not in str(rows)

def test_admin_ack_independent_and_other_roles_cannot_read(qa):
    a=roles(qa);booking(qa,a)
    admin2=other_actor(qa,'admin');customer2=other_actor(qa,'customer')
    old=inbox(qa,a['admin']);it=old['items'][0]['id']
    for headers in (admin2,customer2,a['customer'],a['provider']):
        assert qa.c.post('/api/notifications/'+it+'/read',headers=headers).status_code==404
    assert not inbox(qa,customer2)['items']
    for _ in range(2):
        assert qa.c.post('/api/notifications/'+it+'/read',headers=a['admin']).status_code==200
    assert run(qa.db.notification_reads.count_documents({}))==1
    new=inbox(qa,h(qa.token('admin')))
    assert new['unread_count']==old['unread_count']-1
    assert inbox(qa,admin2)['unread_count']==old['unread_count']
    assert qa.c.get('/api/notifications',headers=a['admin']).headers['Cache-Control']=='no-store'

def test_cancellation_visible_to_all_assigned_roles(qa):
    a=roles(qa);b=booking(qa,a)
    assert transition(qa,a,b,'cancelled','customer').status_code==200
    assert 'Your booking was cancelled' in messages(qa,a['customer'])
    assert 'Your assigned booking was cancelled' in messages(qa,a['provider'])
    assert 'Booking cancelled' in messages(qa,a['admin'])

def cash(qa,a,b,action,role,decision=None):
    root='/api/admin/bookings/' if role=='admin' else '/api/bookings/'
    p={'amount_paise':10000}
    if decision:p['decision']=decision
    return qa.c.patch(root+b+'/cash/'+action,headers=a[role],json=p)

def test_cash_confirm_reconcile_records_no_misleading_payment(qa):
    a=roles(qa);b=booking(qa,a,'cash')
    assert cash(qa,a,b,'report','provider').status_code==409
    assert all(not any(x['kind']=='cash_record' for x in inbox(qa,a[r])['items']) for r in a)
    for st in ['accepted','on_the_way','in_progress','completed']:
        assert transition(qa,a,b,st).status_code==200
    for _ in range(2):
        assert cash(qa,a,b,'report','provider').status_code==200
    assert 'Partner reported cash collection. Please confirm or dispute.' in messages(qa,a['customer'])
    assert 'Partner reported cash collection. Customer response pending.' in messages(qa,a['admin'])
    assert cash(qa,a,b,'acknowledge','customer','confirm').status_code==200
    assert cash(qa,a,b,'reconcile','admin').status_code==200
    for r in a:
        items=[x for x in inbox(qa,a[r])['items'] if x['kind']=='cash_record']
        assert len(items)==3 and len({x['id'] for x in items})==3
        assert not any(x['kind']=='booking_payment' for x in inbox(qa,a[r])['items'])
        assert all('10000' not in str(x) and 'actor_id' not in x for x in items)
    assert 'Admin reconciled cash statements. No payout was created.' in messages(qa,a['provider'])

def test_cash_dispute_not_payment_or_reconciliation(qa):
    a=roles(qa);b=booking(qa,a,'cash')
    for st in ['accepted','completed']:assert transition(qa,a,b,st).status_code==200
    assert cash(qa,a,b,'report','provider').status_code==200
    assert cash(qa,a,b,'acknowledge','customer','dispute').status_code==200
    assert cash(qa,a,b,'reconcile','admin').status_code==409
    assert 'Customer disputed a cash report. Support review required.' in messages(qa,a['admin'])
    for r in a:
        assert len([x for x in inbox(qa,a[r])['items'] if x['kind']=='cash_record'])==2
        assert not any('reconciled' in x['message'].lower() for x in inbox(qa,a[r])['items'])

def test_real_local_gateway_transition_notifies_only_paid_sandbox_booking(qa,gateway):
    a=roles(qa);seed_one(qa)
    key=create(qa,payload(qa)).json()['order_id']
    for r in a:assert 'Sandbox payment confirmed (test only)' not in messages(qa,a[r])
    gateway[1].return_value={'order_id':key,'order_amount':1,'order_currency':'INR','order_status':'PAID'}
    assert confirm(qa,key).json()['status']=='paid'
    assert confirm(qa,key).json()['status']=='paid'
    for r in a:
        assert messages(qa,a[r]).count('Sandbox payment confirmed (test only)')==1
        assert key not in str(inbox(qa,a[r]))
    assert qa.c.get('/api/admin/stats',headers=a['admin']).json()['total_revenue']==0

def test_actual_approval_timestamp_idempotent_and_restricted_partner_alert(qa):
    a=roles(qa);pid=str(qa.ids['provider'])
    def change(status):
        return qa.c.patch('/api/admin/providers/'+pid+'/status',headers=a['admin'],params={'status':status})
    def profile():return run(qa.db.provider_profiles.find_one({'user_id':pid}))
    # Legacy approved account has no status transition; do not fabricate one.
    assert change('approved').status_code==200
    assert 'status_transition_at' not in profile()
    assert not any(x['kind']=='provider_approval' for x in inbox(qa,a['provider'])['items'])
    assert change('blocked').status_code==200
    assert qa.c.get('/api/notifications',headers=a['provider']).status_code==403
    assert 'Partner account blocked' in messages(qa,a['admin'])
    assert change('rejected').status_code==200
    assert qa.c.get('/api/notifications',headers=a['provider']).status_code==403
    assert 'Partner account rejected' in messages(qa,a['admin'])
    assert change('approved').status_code==200
    stamp=profile()['status_transition_at']
    assert 'Your partner account was approved' in messages(qa,a['provider'])
    assert 'Partner account approved' in messages(qa,a['admin'])
    first=inbox(qa,a['provider'])
    assert change('approved').status_code==200
    assert profile()['status_transition_at']==stamp
    assert inbox(qa,a['provider'])==first
    assert not any(x['kind']=='provider_approval' for x in inbox(qa,a['customer'])['items'])
    run(qa.db.account_deletion_requests.insert_one({'_id':pid,'status':'requested'}))
    assert qa.c.get('/api/notifications',headers=a['provider']).status_code==403
