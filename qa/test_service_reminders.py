"""Actual local HTTP API, fictional database, synthetic clock; no sender/provider."""
from datetime import datetime,timezone,timedelta
from bson import ObjectId
import pytest
from test_functional import qa,run,h,LATER
from test_cash_booking import checks,create,finish,record,call
import service_reminders as reminders
import server

PREF="/api/notifications/reminders/preferences"
def enabled(monkeypatch):
    monkeypatch.setenv("SERVICE_REMINDER_QA_ENABLED","1")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("STAGING_MODE","1")

@pytest.fixture
def ready(checks,monkeypatch):
    enabled(monkeypatch)
    checks.at=datetime.now(timezone.utc)
    monkeypatch.setattr(reminders,"now",lambda:checks.at)
    return checks

def prefer(q,category="car_wash",on=True,actor="customer"):
    return q.c.put(PREF,headers=q.headers[actor],json={"category":category,"enabled":on})

def prior_consent(q,category="car_wash",days=40):
    current=q.at;q.at=current-timedelta(days=days)
    assert prefer(q,category).status_code==200
    q.at=current

def rows(q,role="customer",headers=None):
    r=q.c.get("/api/notifications",headers=headers or q.headers[role])
    assert r.status_code==200,r.text
    return [row for row in r.json()["items"] if row["kind"]=="service_reminder"]

def fixture(q,category="car_wash",days=31,mode="cash",stage="cash_acknowledged",**overrides):
    complete=q.at-timedelta(days=days)
    stamp=complete.isoformat()
    uid=str(q.ids["customer"]);pid=str(q.ids["provider"])
    title="Car wash" if category=="car_wash" else "Full-home cleaning"
    label="Car & Bike Care" if category=="car_wash" else "Home Cleaning"
    ident=ObjectId()
    b={"_id":ident,"customer_id":uid,"provider_id":pid,"service_id":str(q.service),"service_title":title,
       "price":100,"status":"completed","created_at":(complete-timedelta(days=1)).isoformat(),"completed_at":stamp,
       "timeline":[{"status":"completed","at":(complete+timedelta(microseconds=25)).isoformat()}],
       "assignment_service_snapshot":{"title":title,"category_id":str(q.category),"category_name":label,"price":100},
       "payment_mode":mode,"payment_status":stage,"cash_expected_amount_paise":10000,
       "cash_provider_report":{"actor_id":pid,"amount_paise":10000,"at":(complete+timedelta(seconds=10)).isoformat()},
       "cash_customer_acknowledgement":{"actor_id":uid,"amount_paise":10000,"decision":"confirm","at":(complete+timedelta(seconds=20)).isoformat()}}
    b.update(overrides)
    run(q.db.bookings.insert_one(b))
    return b

def test_default_off_and_customer_only(ready,monkeypatch):
    q=ready;fixture(q)
    assert rows(q)==[]
    packet=q.c.get(PREF,headers=q.headers["customer"])
    assert packet.json()=={"available":True,"categories":{"car_wash":False,"home_cleaning":False},"delay_days":30,"display_days":7,"in_app_only":True}
    assert packet.headers["Cache-Control"]=="no-store"
    assert q.c.get(PREF).status_code==401
    for role in ("provider","admin"):
        assert q.c.get(PREF,headers=q.headers[role]).status_code==403
        assert prefer(q,actor=role).status_code==403
        assert rows(q,role)==[]
    monkeypatch.setenv("SERVICE_REMINDER_QA_ENABLED","0")
    assert prefer(q).status_code==403
    monkeypatch.setenv("SERVICE_REMINDER_QA_ENABLED","1")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","production")
    assert prefer(q).status_code==403 and rows(q)==[]

def test_actual_cash_workflow_then_one_month_later(ready):
    q=ready
    prior_consent(q)
    run(q.db.services.update_one({"_id":q.service},{"$set":{"title":"Car wash","category_name":"Car & Bike Care"}}))
    r=create(q);assert r.status_code==200,r.text
    b=r.json();finish(q,b)
    assert call(q,b,"report","provider").status_code==200
    assert call(q,b,"acknowledge","customer",decision="confirm").status_code==200
    actual=record(q,b)
    assert reminders.completed_time(actual,q.at+timedelta(minutes=1)) is not None
    assert rows(q)==[]
    # Age only the fictional committed timestamps, preserving real endpoint
    # status/report/ack fields, including original clock-call skew.
    delta=timedelta(days=31)
    def age(value):return (reminders.utc_stamp(value)-delta).isoformat()
    timeline=[{**row,"at":age(row["at"])} for row in actual["timeline"]]
    aged={"created_at":age(actual["created_at"]),"completed_at":age(actual["completed_at"]),"timeline":timeline}
    for name in ("cash_provider_report","cash_customer_acknowledgement"):
        aged[name]={**actual[name],"at":age(actual[name]["at"])}
    run(q.db.bookings.update_one({"_id":actual["_id"]},{"$set":aged}))
    out=rows(q)
    assert len(out)==1 and out[0]["message"]=="Ready for another car wash?"
    assert set(out[0])=={"id","kind","message","at","read"}
    assert rows(q)==out and str(actual["_id"]) not in str(out) and "Fictional address" not in str(out)
    assert q.c.post("/api/notifications/"+out[0]["id"]+"/read",headers=q.headers["provider"]).status_code==404
    assert q.c.post("/api/notifications/"+out[0]["id"]+"/read",headers=q.headers["customer"]).status_code==200
    assert rows(q)[0]["read"] is True
    assert run(q.db.notification_reads.count_documents({"event_id":out[0]["id"]}))==1
    assert q.c.post("/api/notifications/"+out[0]["id"]+"/read",headers=q.headers["customer"]).status_code==200
    assert run(q.db.notification_reads.count_documents({"event_id":out[0]["id"]}))==1
    assert run(q.db.payments.count_documents({}))==0 and run(q.db.cashfree_orders.count_documents({}))==0

def test_preference_idempotent_opt_out_and_reenable_no_old_due(ready):
    q=ready;prior_consent(q);fixture(q)
    assert len(rows(q))==1
    previous=run(q.db.service_reminder_preferences.find_one({"user_id":str(q.ids["customer"])}))["consented_at"]
    assert prefer(q).status_code==200
    assert run(q.db.service_reminder_preferences.find_one({"user_id":str(q.ids["customer"])}))["consented_at"]==previous
    assert len(rows(q))==1
    out=rows(q)[0]
    assert prefer(q,on=False).json()["categories"]["car_wash"] is False
    assert rows(q)==[]
    assert q.c.post("/api/notifications/"+out["id"]+"/read",headers=q.headers["customer"]).status_code==404
    assert prefer(q).json()["categories"]["car_wash"] is True
    assert rows(q)==[] # no retroactive reminder upon re-opt in
    assert run(q.db.service_reminder_preferences.count_documents({}))==1

def test_new_completion_and_active_booking_suppress_older_category(ready):
    q=ready;prior_consent(q);prior_consent(q,"home_cleaning")
    older=fixture(q,days=34);newest=fixture(q,days=31);fixture(q,"home_cleaning",31)
    out=rows(q);assert len(out)==2
    car=next(x for x in out if x["message"]=="Ready for another car wash?")
    assert len([x for x in out if "car wash" in x["message"]])==1
    run(q.db.bookings.update_one({"_id":newest["_id"]},{"$set":{"payment_status":"cash_disputed"}}))
    assert [x["message"] for x in rows(q)]==["Time to refresh your home?"]
    run(q.db.bookings.update_one({"_id":newest["_id"]},{"$set":{"payment_status":"cash_acknowledged"}}))
    assert next(x for x in rows(q) if "car wash" in x["message"])["id"]==car["id"]
    active=fixture(q,days=0,status="accepted",payment_status="cash_due")
    assert [x["message"] for x in rows(q)]==["Time to refresh your home?"]
    run(q.db.bookings.update_one({"_id":active["_id"]},{"$set":{"status":"cancelled"}}))
    assert next(x for x in rows(q) if "car wash" in x["message"])["id"]==car["id"]
    newer=fixture(q,days=5)
    assert [x["message"] for x in rows(q)]==["Time to refresh your home?"]

def test_delay_expiry_boundaries(ready):
    q=ready;prior_consent(q);prior_consent(q,"home_cleaning")
    fixture(q,days=29);fixture(q,"home_cleaning",days=38)
    assert rows(q)==[]
    q.at+=timedelta(days=1,seconds=1)
    assert len(rows(q))==1 and rows(q)[0]["message"]=="Ready for another car wash?"
    q.at+=timedelta(days=7)
    assert rows(q)==[]

@pytest.mark.parametrize("patch",[
    {"payment_status":"cash_due"},{"payment_status":"cash_reported"},{"payment_status":"cash_disputed"},
    {"payment_status":"cash_cancelled"},{"status":"cancelled"},{"status":"rejected"},
    {"payment_mode":"cashfree_sandbox","payment_status":"paid"},{"payment_status":"paid","payment_mode":None},
    {"refund_status":"refunded"},{"refund_amount_paise":1},{"cash_expected_amount_paise":9999},
    {"cash_customer_acknowledgement":{"actor_id":"wrong","amount_paise":10000,"decision":"confirm"}},
    {"timeline":[]},{"assignment_service_snapshot":None}
])
def test_never_remind_unconfirmed_refunded_or_ambiguous(ready,patch):
    q=ready;prior_consent(q);fixture(q,**patch);assert rows(q)==[]

def test_exact_category_and_owner_fences(ready):
    q=ready;prior_consent(q);prior_consent(q,"home_cleaning")
    b=fixture(q,days=31)
    run(q.db.bookings.update_one({"_id":b["_id"]},{"$set":{"assignment_service_snapshot.title":"bike wash","service_title":"bike wash"}}))
    fixture(q,"home_cleaning",31,customer_id="fictional-other")
    assert rows(q)==[]
    run(q.db.bookings.update_one({"_id":b["_id"]},{"$set":{"assignment_service_snapshot.title":"Car wash","service_title":"Car wash"}}))
    assert len(rows(q))==1
    run(q.db.account_deletion_requests.insert_one({"_id":str(q.ids["customer"]),"status":"requested"}))
    assert rows(q)==[] and prefer(q).status_code==403
    assert prefer(q,on=False).status_code==200

def test_bad_fields_and_no_basic_role_mutations(ready):
    q=ready
    for body in ({"category":"all","enabled":True},{"category":"car_wash","enabled":"yes"},{"category":"car_wash","enabled":True,"user_id":"other"}):
        assert q.c.put(PREF,headers=q.headers["customer"],json=body).status_code==422
    assert run(q.db.service_reminder_preferences.count_documents({}))==0

def test_verified_paid_production_history_only_with_immutable_snapshot(ready):
    q=ready;prior_consent(q)
    key="epl_"+"a"*32
    b=fixture(q,mode="cashfree_production",stage="paid",payment_order_id=key,payment_amount_paise=10000)
    assert rows(q)==[] # false-paid booking row alone cannot cause reminder
    run(q.db.cashfree_live_orders.insert_one({"_id":key,"mode":"production","kind":"booking","status":"fulfilled","user_id":b["customer_id"],
        "reference":b["_id"],"amount_paise":10000,"currency":"INR","verified_paid_at":(q.at-timedelta(days=32)).isoformat(),
        "booking":{"provider_id":b["provider_id"],"service_id":b["service_id"],"customer_id":b["customer_id"],"price":100}}))
    assert len(rows(q))==1
    run(q.db.cashfree_live_orders.update_one({"_id":key},{"$set":{"refund_status":"refunded"}}))
    assert rows(q)==[]

def test_other_user_cannot_see_or_modify_reminder(ready):
    q=ready;prior_consent(q);fixture(q)
    row=rows(q)[0]
    from test_cash_booking import other_actor
    other=other_actor(q,"customer")
    assert rows(q,headers=other)==[]
    assert q.c.post("/api/notifications/"+row["id"]+"/read",headers=other).status_code==404
    assert q.c.put(PREF,headers=other,json={"category":"car_wash","enabled":False}).status_code==200
    assert len(rows(q))==1

def test_opt_out_during_eligibility_read_suppresses_inflight_response(ready,monkeypatch):
    q=ready;prior_consent(q);fixture(q)
    original=reminders.qualifying_payment
    async def revoke_during_read(db,booking,complete,at):
        valid=await original(db,booking,complete,at)
        await reminders.update_preference(db,str(q.ids["customer"]),"car_wash",False)
        return valid
    monkeypatch.setattr(reminders,"qualifying_payment",revoke_during_read)
    assert rows(q)==[]
    assert q.c.get(PREF,headers=q.headers["customer"]).json()["categories"]["car_wash"] is False

def test_bounded_scan_fail_closed_and_transactional_inbox_retained(ready,monkeypatch):
    q=ready;prior_consent(q);fixture(q);fixture(q,days=32)
    monkeypatch.setattr(reminders,"MAX_SCAN",1)
    assert rows(q)==[]
    assert q.c.get("/api/notifications",headers=q.headers["customer"]).status_code==200

def test_optional_query_failure_does_not_hide_booking_notifications(ready,monkeypatch):
    q=ready
    async def fail(*args):raise RuntimeError("fictional query outage")
    monkeypatch.setattr(reminders,"reminder_rows",fail)
    b=create(q);assert b.status_code==200
    response=q.c.get("/api/notifications",headers=q.headers["customer"])
    assert response.status_code==200 and any(x["message"]=="Booking request received" for x in response.json()["items"])

def test_inbox_capability_only_customer_private_enabled_and_not_pending(ready,monkeypatch):
    q=ready
    def capability(role):
        r=q.c.get('/api/notifications',headers=q.headers[role]);assert r.status_code==200
        return r.json()['capabilities']['reminders_available']
    assert capability('customer') is True
    assert capability('provider') is False and capability('admin') is False
    monkeypatch.delenv('SERVICE_REMINDER_QA_ENABLED',raising=False)
    assert capability('customer') is False
    enabled(monkeypatch)
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','production')
    assert capability('customer') is False
    enabled(monkeypatch)
    run(q.db.account_deletion_requests.insert_one({'_id':str(q.ids['customer']),'status':'requested'}))
    assert capability('customer') is False

def test_fictional_restore_never_recreates_reminder_consent_or_turns_optout_on(tmp_path):
    import mongomock
    from backup_readiness_drill import build_fixture,snapshot,restore,TARGET
    source=build_fixture(mongomock.MongoClient())
    existing=source.service_reminder_preferences.find_one()
    assert existing and existing['enabled'] is True
    source.service_reminder_preferences.insert_one({'_id':'fictional-opted-out','user_id':existing['user_id'],'category':'home_cleaning','enabled':False})
    archive=tmp_path/'fictional-privacy.zip'
    manifest=snapshot(source,archive)
    assert 'service_reminder_preferences' in manifest['excluded_ephemeral']
    assert 'service_reminder_preferences' not in manifest['collections']
    target=mongomock.MongoClient()[TARGET];restore(archive,target)
    assert target.service_reminder_preferences.count_documents({})==0
    # Missing preferences represent both categories off; no inherited opt-in
    # or resurrected reminder in a recovery clone.
    assert reminders.present(True,{})['categories']=={'car_wash':False,'home_cleaning':False}
