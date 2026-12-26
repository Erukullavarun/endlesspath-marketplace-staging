"""Fictional-only API contract tests using mongomock; no real coordinates/device/provider."""
from datetime import datetime,timezone,timedelta
import pytest
from bson import ObjectId
import test_functional as base
from test_functional import qa
import booking_tracking as tracking
import server
from test_marketplace import booking,status,get,headers

PIN={'latitude':0.123456,'longitude':0.654321,'accuracy_m':12,'consent':True}
POINT={'latitude':0.123111,'longitude':0.654999,'accuracy_m':9,'consent':True}

@pytest.fixture(autouse=True)
def enable_precise_locally(monkeypatch):
    monkeypatch.setenv("FOREGROUND_GPS_ENABLED","1")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("STAGING_MODE","1")

def pin_for(b):
    return {**PIN,"expected_provider_id":b["provider_id"]}

def live(q):
    b=booking(q);status(q,b,'accepted');status(q,b,'on_the_way');return b

def url(b,suffix):return '/api/bookings/'+b['id']+'/'+suffix

def start(q,b):
    r=q.c.post(url(b,'live-location/start'),headers=headers(q,'provider'),json={'consent':True,'precision':'precise'});assert r.status_code==200,r.text;return r.json()

def point(q,b,s,**kw):return q.c.put(url(b,'live-location'),headers=headers(q,'provider'),json={**POINT,'session_id':s['session_id'],**kw})

def stop(q,b,s):return q.c.request('DELETE',url(b,'live-location'),headers=headers(q,'provider'),json={'session_id':s['session_id']})

def test_customer_pin_explicit_consent_and_assigned_visibility(qa):
    b=booking(qa);h=headers(qa,'customer')
    assert qa.c.put(url(b,'job-pin'),headers=h,json={**pin_for(b),'consent':False}).status_code==422
    assert qa.c.put(url(b,'job-pin'),headers=headers(qa,'provider'),json=pin_for(b)).status_code==403
    r=qa.c.put(url(b,'job-pin'),headers=h,json=pin_for(b));assert r.status_code==200,r.text
    assert get(qa,b)['customer_job_pin']['latitude']==PIN['latitude']
    assert get(qa,b,'provider')['customer_job_pin'] is None
    status(qa,b,'accepted');assert get(qa,b,'provider')['customer_job_pin']['longitude']==PIN['longitude']
    assert qa.c.delete(url(b,'job-pin'),headers=h).status_code==200
    assert get(qa,b,'provider')['customer_job_pin'] is None

def test_pin_coordinate_validation_and_role_ownership(qa):
    b=booking(qa);h=headers(qa,'customer')
    assert qa.c.put(url(b,'job-pin'),headers=h,json={**pin_for(b),'latitude':91}).status_code==422
    assert qa.c.put(url(b,'job-pin'),headers=h,json={**pin_for(b),'accuracy_m':9000}).status_code==422
    assert qa.c.put(url(b,'job-pin'),headers=headers(qa,'admin'),json=pin_for(b)).status_code==403
    base.run(qa.db.bookings.update_one({'_id':ObjectId(b['id'])},{'$set':{'customer_id':str(ObjectId())}}))
    assert qa.c.put(url(b,'job-pin'),headers=h,json=pin_for(b)).status_code==404
    assert qa.c.delete(url(b,'job-pin'),headers=h).status_code==404

def test_live_only_active_assigned_provider_with_separate_consent(qa):
    b=booking(qa);h=headers(qa,'provider')
    assert qa.c.post(url(b,'live-location/start'),headers=h,json={'consent':True,'precision':'precise'}).status_code==404
    status(qa,b,'accepted');assert qa.c.post(url(b,'live-location/start'),headers=h,json={'consent':True,'precision':'precise'}).status_code==404
    status(qa,b,'on_the_way')
    assert qa.c.post(url(b,'live-location/start'),headers=h,json={'consent':False,'precision':'precise'}).status_code==422
    assert qa.c.post(url(b,'live-location/start'),headers=headers(qa,'customer'),json={'consent':True,'precision':'precise'}).status_code==403
    base.run(qa.db.bookings.update_one({'_id':ObjectId(b['id'])},{'$set':{'provider_id':str(ObjectId())}}))
    assert qa.c.post(url(b,'live-location/start'),headers=h,json={'consent':True,'precision':'precise'}).status_code==404

def test_exact_point_only_own_booking_and_admin_no_coordinates(qa):
    b=live(qa);s=start(qa,b);assert get(qa,b)['provider_live_location'] is None
    assert point(qa,b,s).status_code==200
    c=get(qa,b);assert c['provider_live_location']['latitude']==POINT['latitude'] and c['provider_live_location']['accuracy_m']==9
    assert 'provider_live_session' not in c
    assert c['provider_location'] is None
    admin=qa.c.get('/api/admin/bookings',headers=headers(qa,'admin')).json();assert all('provider_live_location' not in row and 'customer_job_pin' not in row for row in admin)
    response=qa.c.get('/api/bookings/customer/me',headers=headers(qa,'customer'));assert response.headers['cache-control']=='no-store, private'
    base.run(qa.db.bookings.update_one({'_id':ObjectId(b['id'])},{'$set':{'customer_id':str(ObjectId())}}))
    assert all(x['id']!=b['id'] for x in qa.c.get('/api/bookings/customer/me',headers=headers(qa,'customer')).json())

def test_live_rejects_invalid_precision_and_session(qa):
    b=live(qa);s=start(qa,b)
    assert point(qa,b,s,consent=False).status_code==422
    assert point(qa,b,s,longitude=181).status_code==422
    assert point(qa,b,s,accuracy_m=10000).status_code==422
    assert point(qa,b,s,session_id='x'*43).status_code==404
    assert qa.c.put(url(b,'live-location'),headers=headers(qa,'customer'),json={**POINT,'session_id':s['session_id']}).status_code==403

def test_rate_limit_latest_only_and_freshness(qa,monkeypatch):
    clock=[datetime.now(timezone.utc)];monkeypatch.setattr(tracking,'now_utc',lambda:clock[0])
    b=live(qa);s=start(qa,b);assert point(qa,b,s).status_code==200
    assert point(qa,b,s,latitude=0.124111).status_code==429
    clock[0]+=timedelta(seconds=12);assert point(qa,b,s,latitude=0.124111).status_code==200
    assert get(qa,b)['provider_live_location']['latitude']==0.124111
    assert base.run(qa.db.booking_tracking_points.count_documents({'booking_id':b['id']}))==1
    clock[0]+=timedelta(seconds=46);assert get(qa,b)['provider_live_location'] is None

def test_stopped_session_and_stale_stop_cannot_stop_new_one(qa,monkeypatch):
    clock=[datetime.now(timezone.utc)];monkeypatch.setattr(tracking,'now_utc',lambda:clock[0])
    b=live(qa);first=start(qa,b);assert point(qa,b,first).status_code==200
    assert qa.c.post(url(b,'live-location/start'),headers=headers(qa,'provider'),json={'consent':True,'precision':'precise'}).status_code==429
    clock[0]+=timedelta(seconds=9);second=start(qa,b);assert get(qa,b)['provider_live_location'] is None
    assert stop(qa,b,first).status_code==200
    assert point(qa,b,first).status_code==404
    assert point(qa,b,second).status_code==200
    assert stop(qa,b,second).status_code==200 and stop(qa,b,second).status_code==200
    assert get(qa,b)['provider_live_location'] is None
    assert point(qa,b,second).status_code==404

def test_live_session_expires_and_pin_ttl_hides_precise_data(qa,monkeypatch):
    clock=[datetime.now(timezone.utc)];monkeypatch.setattr(tracking,'now_utc',lambda:clock[0])
    b=live(qa);s=start(qa,b);assert point(qa,b,s).status_code==200
    r=qa.c.put(url(b,'job-pin'),headers=headers(qa,'customer'),json=pin_for(b));assert r.status_code==200
    clock[0]+=timedelta(minutes=31);assert get(qa,b)['provider_live_location'] is None
    assert point(qa,b,s).status_code==404
    clock[0]+=timedelta(days=31);assert get(qa,b)['customer_job_pin'] is None

@pytest.mark.parametrize('terminal',['completed','cancelled'])
def test_terminal_clears_pin_live_and_manual(qa,terminal):
    b=live(qa);s=start(qa,b);assert point(qa,b,s).status_code==200
    assert qa.c.put(url(b,'job-pin'),headers=headers(qa,'customer'),json=pin_for(b)).status_code==200
    if terminal=='completed':status(qa,b,'in_progress')
    status(qa,b,terminal)
    c=get(qa,b);assert c['provider_live_location'] is None and c['customer_job_pin'] is None and c['provider_location'] is None
    assert base.run(qa.db.booking_tracking_points.count_documents({'booking_id':b['id']}))==0
    assert base.run(qa.db.booking_job_pins.count_documents({'booking_id':b['id']}))==0
    assert point(qa,b,s).status_code==404

def test_manual_approximate_still_rounds_and_stop_is_separate(qa):
    b=live(qa);h=headers(qa,'provider')
    assert qa.c.put(url(b,'location'),headers=h,json={'latitude':0.123456,'longitude':0.654321,'consent':True}).status_code==200
    c=get(qa,b);assert c['provider_location']['latitude']==0.123 and c['provider_live_location'] is None
    assert qa.c.delete(url(b,'location'),headers=h).status_code==200
    assert get(qa,b)['provider_location'] is None

def test_blocked_provider_cannot_start_or_update(qa):
    b=live(qa);s=start(qa,b)
    base.run(qa.db.provider_profiles.update_one({'user_id':str(qa.ids['provider'])},{'$set':{'status':'blocked'}}))
    assert point(qa,b,s).status_code==403
    assert qa.c.post(url(b,'live-location/start'),headers=headers(qa,'provider'),json={'consent':True,'precision':'precise'}).status_code==403


def test_ephemeral_ttl_indexes_do_not_apply_to_booking_records(qa):
    base.run(tracking.ensure_tracking_indexes(qa.db))
    for collection in (qa.db.booking_tracking_points,qa.db.booking_job_pins):
        info=base.run(collection.index_information())
        assert any(x.get('expireAfterSeconds')==0 and x.get('key')==[('expires_at',1)] for x in info.values())
    assert not any('expireAfterSeconds' in x for x in base.run(qa.db.bookings.index_information()).values())


def test_stop_restart_cannot_bypass_location_rate_limit(qa,monkeypatch):
    clock=[datetime.now(timezone.utc)];monkeypatch.setattr(tracking,'now_utc',lambda:clock[0])
    b=live(qa);first=start(qa,b);clock[0]+=timedelta(seconds=10);assert point(qa,b,first).status_code==200
    assert stop(qa,b,first).status_code==200
    second=start(qa,b)  # start cooldown elapsed; coordinate write cooldown did not
    assert point(qa,b,second).status_code==429
    clock[0]+=timedelta(seconds=9);assert point(qa,b,second).status_code==200

def test_precise_gps_disabled_without_explicit_release_gate(qa,monkeypatch):
    monkeypatch.delenv("FOREGROUND_GPS_ENABLED",raising=False)
    b=live(qa)
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json=pin_for(b)).status_code==403
    assert qa.c.post(url(b,"live-location/start"),headers=headers(qa,"provider"),json={"consent":True,"precision":"precise"}).status_code==403
    c=get(qa,b);assert c["foreground_tracking_allowed"] is False and c["customer_job_pin"] is None and c["provider_live_location"] is None

def test_pin_rejects_stale_assigned_provider_even_without_reassignment(qa):
    b=booking(qa)
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json={**pin_for(b),"expected_provider_id":str(ObjectId())}).status_code==409
    assert base.run(qa.db.booking_job_pins.count_documents({}))==0

@pytest.mark.parametrize("role",["customer","provider"])
def test_account_review_revokes_tracking_but_preserves_booking(qa,role):
    b=live(qa);s=start(qa,b);assert point(qa,b,s).status_code==200
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json=pin_for(b)).status_code==200
    request=qa.c.post("/api/auth/account-deletion",headers=headers(qa,role),json={"password":base.PASS,"confirmation":"REQUEST_ACCOUNT_DELETION"})
    assert request.status_code==202,request.text
    view=get(qa,b)
    assert view["location_sharing_blocked"] and not view["foreground_tracking_allowed"]
    assert view["provider_location"] is None and view["customer_job_pin"] is None and view["provider_live_location"] is None
    assert base.run(qa.db.booking_job_pins.count_documents({}))==0
    assert base.run(qa.db.booking_tracking_points.count_documents({}))==0
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json=pin_for(b)).status_code==409
    assert qa.c.post(url(b,"live-location/start"),headers=headers(qa,"provider"),json={"consent":True,"precision":"precise"}).status_code==409
    assert qa.c.put(url(b,"location"),headers=headers(qa,"provider"),json={"latitude":0.1,"longitude":0.1,"consent":True}).status_code==409
    row=base.run(qa.db.bookings.find_one({"_id":ObjectId(b["id"])}));assert row["status"]=="on_the_way" and "provider_live_session" not in row
    withdraw=qa.c.post("/api/auth/account-deletion/withdraw",headers=headers(qa,role),json={"password":base.PASS,"confirmation":"WITHDRAW_ACCOUNT_DELETION"})
    assert withdraw.status_code==200,withdraw.text
    assert get(qa,b)["customer_job_pin"] is None and get(qa,b)["provider_live_location"] is None
    assert point(qa,b,s).status_code==404

def test_reassignment_revokes_old_pin_and_requires_fresh_consent(qa):
    import test_booking_assignment as assign
    b=assign.create(qa)
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json=pin_for(b)).status_code==200
    partner,target,email=assign.setup_partner(qa)
    assert assign.action(qa,b,target).status_code==200
    assert get(qa,b)["customer_job_pin"] is None
    assert base.run(qa.db.booking_job_pins.count_documents({}))==0
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json=pin_for(b)).status_code==409
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json={**PIN,"expected_provider_id":partner}).status_code==200
    assert get(qa,b)["customer_job_pin"]["latitude"]==PIN["latitude"]

@pytest.mark.parametrize("deployment,stage",[("production","1"),("preview","0"),("preview",""),("","1")])
def test_foreground_gps_requires_protected_preview_even_if_flag_set(qa,monkeypatch,deployment,stage):
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT",deployment)
    monkeypatch.setenv("STAGING_MODE",stage)
    assert not tracking.enabled()
    b=live(qa)
    assert qa.c.put(url(b,"job-pin"),headers=headers(qa,"customer"),json=pin_for(b)).status_code==403
    assert qa.c.post(url(b,"live-location/start"),headers=headers(qa,"provider"),json={"consent":True,"precision":"precise"}).status_code==403
