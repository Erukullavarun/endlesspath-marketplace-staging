"""Actual isolated FastAPI entrypoints on mock Mongo, no production access."""
from datetime import datetime,timezone,timedelta
from bson import ObjectId
from test_functional import qa,run,h
import server
import booking_notifications

def test_inventory_pending_request_only_private_counts(qa):
    cid=str(qa.ids['customer']);pid=str(qa.ids['provider'])
    # Existing fixture review lacks customer_id in actual server; infer authorship from booking.
    run(qa.db.reviews.insert_one({'booking_id':str(qa.booking),'customer_name':'PRIVATE-FICTIONAL-NAME','provider_id':pid,'rating':5}))
    run(qa.db.notification_reads.insert_one({'_id':'read-demo','user_id':cid,'role':'customer','event_id':'PRIVATE-FICTIONAL-EVENT','read_at':'2026-01-01'}))
    run(qa.db.service_reminder_preferences.insert_one({'_id':'PRIVATE-REMINDER-PREFERENCE','user_id':cid,'category':'car_wash','enabled':True,'consented_at':'PRIVATE-CONSENT-TIME'}))
    run(qa.db.service_reminder_preferences.insert_one({'_id':'OTHER-REMINDER-PREFERENCE','user_id':pid,'category':'home_cleaning','enabled':True}))
    run(qa.db.booking_tracking_points.insert_one({'_id':'point-demo','booking_id':str(qa.booking),'latitude':1.23,'longitude':4.56}))
    run(qa.db.cashfree_orders.insert_one({'_id':'checkout-demo','user_id':cid,'session':'PRIVATE-FICTIONAL-SESSION','status':'created'}))
    path=f'/api/admin/account-deletion/requests/{cid}/inventory'
    ah=h(qa.token('admin'));ch=h(qa.token('customer'));ph=h(qa.token('provider'))
    assert qa.c.get(path).status_code==401
    assert qa.c.get(path,headers=ch).status_code==403
    assert qa.c.get(path,headers=ph).status_code==403
    assert qa.c.get(path,headers=ah).status_code==404
    run(qa.db.account_deletion_requests.insert_one({'_id':cid,'status':'requested','role':'customer','requested_at':'2026-01-01'}))
    result=qa.c.get(path,headers=ah)
    assert result.status_code==200,result.text
    assert result.headers['Cache-Control']=='no-store'
    data=result.json();counts=data['counts']
    assert counts['account']==1 and counts['booking_records']==1 and counts['reviews']==1
    assert counts['notification_acknowledgements']==1 and counts['temporary_tracking_points']==1
    assert counts['repeat_service_reminder_preferences']==1
    assert counts['sandbox_checkout_records']==1 and counts['deletion_requests']==1
    assert data['review_required'] and not data['deletion_completed'] and not data['finalisation_available']
    assert not data['includes_external_processor_records'] and data['unattributed_rate_limits']
    assert 'unresolved_checkout' in data['known_blockers']
    for secret in ['PRIVATE-FICTIONAL-NAME','PRIVATE-FICTIONAL-EVENT','PRIVATE-FICTIONAL-SESSION','PRIVATE-REMINDER-PREFERENCE','PRIVATE-CONSENT-TIME','OTHER-REMINDER-PREFERENCE','latitude','longitude']:
        assert secret not in result.text
    run(qa.db.account_deletion_requests.update_one({'_id':cid},{'$set':{'status':'withdrawn'}}))
    assert qa.c.get(path,headers=ah).status_code==404
    assert run(qa.db.users.count_documents({}))==3

def test_notification_read_expiry_is_bounded_and_idempotent(qa):
    now=datetime.now(timezone.utc);event_at=now-timedelta(days=2)
    run(qa.db.bookings.update_one({'_id':qa.booking},{'$set':{'created_at':event_at.isoformat(),'timeline':[{'status':'completed','at':event_at.isoformat()}]}}))
    run(booking_notifications.ensure_indexes(qa.db))
    index=run(qa.db.notification_reads.index_information())['expires_at_1']
    assert index['expireAfterSeconds']==0
    headers=h(qa.token('customer'))
    event=qa.c.get('/api/notifications',headers=headers).json()['items'][0]
    path='/api/notifications/'+event['id']+'/read'
    assert qa.c.post(path,headers=headers).status_code==200
    record=run(qa.db.notification_reads.find_one({}))
    expiry=record['expires_at']
    assert abs((expiry.replace(tzinfo=timezone.utc)-(event_at+timedelta(days=booking_notifications.WINDOW_DAYS))).total_seconds())<1
    assert qa.c.post(path,headers=headers).status_code==200
    assert run(qa.db.notification_reads.find_one({}))['expires_at']==expiry
    # Old read record receives expiry on authenticated repeat, no extension.
    run(qa.db.notification_reads.update_one({'_id':record['_id']},{'$unset':{'expires_at':''}}))
    assert qa.c.post(path,headers=headers).status_code==200
    assert run(qa.db.notification_reads.find_one({}))['expires_at']==expiry
