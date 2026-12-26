"""Mock database only. No provider calls, no actual reward payouts."""
import asyncio
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from bson import ObjectId
import pytest
from test_functional import qa,h,run
import loyalty_rewards as lr

SYNC="/api/loyalty/milestones/sync"

@pytest.fixture
def setup(qa,monkeypatch):
    for k,v in {"ENDLESSPATH_LOYALTY_QA_ENABLED":"1","STAGING_MODE":"1","ENDLESS_PATH_DEPLOYMENT":"preview"}.items():
        monkeypatch.setenv(k,v)
    monkeypatch.delenv("ENDLESSPATH_LOYALTY_REWARD_PAISE",raising=False)
    start=lr.now()-timedelta(days=5)
    end=lr.now()+timedelta(days=175)
    record={"plan_type":"elite","start_date":start.isoformat(),"end_date":end.isoformat(),"origin":"fictional_qa_fixture"}
    resolver=AsyncMock(return_value=record)
    monkeypatch.setattr(lr,"active_entitlement",resolver)
    qa.entitlement=resolver
    qa.period=record
    qa.customer=str(qa.ids["customer"]);qa.provider=str(qa.ids["provider"])
    qa.headers=h(qa.token("customer"))
    return qa

def add_cash(q,**extra):
    completed=(lr.now()-timedelta(hours=2)).isoformat()
    report=(lr.now()-timedelta(hours=1)).isoformat()
    ack=(lr.now()-timedelta(minutes=30)).isoformat()
    data={"customer_id":q.customer,"provider_id":q.provider,"service_id":str(q.service),
          "status":"completed","payment_mode":"cash","payment_status":"cash_acknowledged",
          "price":100,"cash_expected_amount_paise":10000,"completed_at":completed,
          "cash_provider_report":{"actor_id":q.provider,"amount_paise":10000,"at":report},
          "cash_customer_acknowledgement":{"actor_id":q.customer,"amount_paise":10000,"decision":"confirm","at":ack},
          **extra}
    return run(q.db.bookings.insert_one(data)).inserted_id

def sync(q):
    response=q.c.post(SYNC,headers=q.headers)
    assert response.status_code==200,response.text
    return response.json()

def test_feature_defaults_off_and_no_basic_advance(setup,monkeypatch):
    q=setup
    q.entitlement.return_value=None
    assert sync(q)=={"enabled":False,"payout_enabled":False}
    q.entitlement.return_value=dict(q.period,plan_type="advance")
    assert sync(q)=={"enabled":False,"payout_enabled":False}
    q.entitlement.return_value=q.period
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","production")
    assert sync(q)=={"enabled":False,"payout_enabled":False}
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("ENDLESSPATH_LOYALTY_REWARD_PAISE","999")
    assert sync(q)=={"enabled":False,"payout_enabled":False}
    assert run(q.db[lr.COLLECTION].count_documents({}))==0

def test_six_distinct_cash_creates_one_fixed_reward_and_reveal_retry(setup):
    q=setup
    for _ in range(5):add_cash(q)
    first=sync(q)
    assert first["progress"]==5 and first["rewards"]==[]
    six=add_cash(q)
    result=sync(q)
    assert result["progress"]==0 and len(result["rewards"])==1
    reward=result["rewards"][0]
    assert reward["amount_paise"]==1000 and reward["status"]=="issued" and not reward["payout_transferred"]
    assert str(six) not in str(result) and q.customer not in str(result) and q.provider not in str(result)
    assert sync(q)==result
    endpoint="/api/loyalty/milestones/"+reward["id"]+"/reveal"
    first=q.c.post(endpoint,headers=q.headers);second=q.c.post(endpoint,headers=q.headers)
    assert first.status_code==second.status_code==200
    assert first.json()==second.json() and first.json()["status"]=="payout_pending" and not first.json()["payout_transferred"]
    assert run(q.db[lr.COLLECTION].count_documents({}))==1

def test_ineligible_unpaid_sandbox_disputed_cancelled_prior_term(setup):
    q=setup
    for _ in range(3):add_cash(q)
    add_cash(q,status="pending")
    add_cash(q,status="cancelled")
    add_cash(q,status="rejected")
    add_cash(q,payment_status="cash_disputed")
    add_cash(q,payment_status="cash_reported")
    add_cash(q,payment_status="unpaid")
    add_cash(q,payment_mode="cashfree_sandbox",payment_status="paid")
    add_cash(q,payment_mode="cashfree_production",payment_status="paid",payment_order_id="not-confirmed")
    add_cash(q,cash_customer_acknowledgement={"actor_id":q.provider,"amount_paise":10000,"decision":"confirm","at":lr.now().isoformat()})
    add_cash(q,cash_expected_amount_paise=9999)
    add_cash(q,completed_at=(lr.now()-timedelta(days=12)).isoformat())
    add_cash(q,refunded_at=lr.now().isoformat())
    add_cash(q,customer_id=str(ObjectId()))
    add_cash(q,chargeback_id="fictional")
    assert sync(q)["progress"]==3

def test_valid_digital_verified_fulfilled_order_only(setup):
    q=setup;booking_id=ObjectId();key="fictional-live-order"
    complete=(lr.now()-timedelta(hours=1)).isoformat()
    b={"_id":booking_id,"customer_id":q.customer,"provider_id":q.provider,"service_id":str(q.service),
       "status":"completed","payment_status":"paid","payment_mode":"cashfree_production","price":100,
       "payment_amount_paise":10000,"payment_order_id":key,"completed_at":complete}
    run(q.db.bookings.insert_one(b))
    order={"_id":key,"kind":"booking","mode":"production","user_id":q.customer,"status":"fulfilled","reference":booking_id,
           "amount_paise":10000,"verified_paid_at":(lr.now()-timedelta(hours=2)).isoformat(),
           "booking":{"customer_id":q.customer,"provider_id":q.provider,"service_id":str(q.service)}}
    run(q.db.cashfree_live_orders.insert_one(order))
    # Same payment ref on another booking must not count again.
    run(q.db.bookings.insert_one(dict(b,_id=ObjectId())))
    assert sync(q)["progress"]==1
    run(q.db.cashfree_live_orders.update_one({"_id":key},{"$set":{"refund_status":"processed"}}))
    assert sync(q)["progress"]==0

def test_refund_hold_no_reuse_and_config_amount_frozen(setup,monkeypatch):
    q=setup
    ids=[add_cash(q) for _ in range(6)]
    result=sync(q)
    monkeypatch.setenv("ENDLESSPATH_LOYALTY_REWARD_PAISE","500")
    for _ in range(6):add_cash(q)
    result=sync(q)
    assert [r["amount_paise"] for r in result["rewards"]]==[1000,500]
    run(q.db.bookings.update_one({"_id":ids[0]},{"$set":{"payment_status":"cash_disputed"}}))
    assert sync(q)["rewards"][0]["status"]=="on_hold"
    response=q.c.post("/api/loyalty/milestones/milestone-1/reveal",headers=q.headers)
    assert response.status_code==409
    assert len(sync(q)["rewards"])==2
    q.entitlement.return_value=None
    assert sync(q)["enabled"] is False
    assert q.c.post("/api/loyalty/milestones/milestone-2/reveal",headers=q.headers).status_code==403

def test_customer_scope_and_role_denial(setup):
    q=setup
    for _ in range(6):add_cash(q)
    sync(q)
    for role in ("provider","admin"):
        hdr=h(q.token(role))
        assert q.c.post(SYNC,headers=hdr).status_code==403
        assert q.c.post("/api/loyalty/milestones/milestone-1/reveal",headers=hdr).status_code==403
    other=ObjectId()
    async def isolated():
        assert (await lr.sync(q.db,str(other)))["rewards"]==[]
        with pytest.raises(Exception) as exc:
            await lr.reveal(q.db,str(other),"milestone-1")
        assert exc.value.status_code==404
    run(isolated())

def test_concurrent_sync_and_reveal_no_duplicate(setup):
    q=setup
    for _ in range(12):add_cash(q)
    async def race():
        responses=await asyncio.gather(*(lr.sync(q.db,q.customer) for _ in range(5)))
        assert all(len(r["rewards"])==2 for r in responses)
        reveals=await asyncio.gather(*(lr.reveal(q.db,q.customer,"milestone-1") for _ in range(5)))
        assert all(r==reveals[0] for r in reveals)
        ledger=await q.db[lr.COLLECTION].find_one({"_id":q.customer})
        assert len(ledger["rewards"])==2
        assert len(set(str(i) for a in ledger["rewards"] for i in a["booking_ids"]))==12
        assert await q.db[lr.COLLECTION].count_documents({})==1
    run(race())

def test_expired_and_future_elite_fail_closed(setup):
    q=setup
    for _ in range(6):add_cash(q)
    q.entitlement.return_value=dict(q.period,end_date=(lr.now()-timedelta(seconds=1)).isoformat())
    assert sync(q)["enabled"] is False
    q.entitlement.return_value=dict(q.period,start_date=(lr.now()+timedelta(seconds=1)).isoformat())
    assert sync(q)["enabled"] is False
    assert run(q.db[lr.COLLECTION].count_documents({}))==0

def test_actual_six_month_membership_contract_elite_only(qa,monkeypatch):
    # This test requires the separately supplied authoritative membership module.
    import membership
    monkeypatch.setenv("ENDLESSPATH_LOYALTY_QA_ENABLED","1")
    monkeypatch.setenv("STAGING_MODE","1")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("ENDLESSPATH_MEMBERSHIP_QA_FIXTURES_ENABLED","1")
    monkeypatch.setenv("CASHFREE_MODE","disabled")
    qa.customer=str(qa.ids["customer"]);qa.provider=str(qa.ids["provider"])
    qa.headers=h(qa.token("customer"))
    for _ in range(6):add_cash(qa)
    assert sync(qa)["enabled"] is False
    start=membership.now()-timedelta(days=1)
    record={"user_id":qa.customer,"plan_type":"advance","amount":299,"is_active":True,
            "start_date":start.isoformat(),"end_date":membership.six_months_after(start).isoformat(),
            "membership_origin":"fictional_qa_fixture","payment_id":"fictional-membership-loyalty-integration"}
    rid=run(qa.db.subscriptions.insert_one(record)).inserted_id
    assert sync(qa)["enabled"] is False
    run(qa.db.subscriptions.update_one({"_id":rid},{"$set":{"plan_type":"elite","amount":599}}))
    assert len(sync(qa)["rewards"])==1
    run(qa.db.subscriptions.update_one({"_id":rid},{"$set":{"is_active":False}}))
    assert sync(qa)["enabled"] is False

def test_mock_backup_preserves_reward_ledger_and_rejects_reused_booking(tmp_path):
    import mongomock
    from backup_readiness_drill import build_fixture,snapshot,restore,TARGET
    db=build_fixture(mongomock.MongoClient())
    booking=db.bookings.find_one()
    ids=[booking["_id"]]
    for _ in range(5):
        new=dict(booking,_id=ObjectId())
        ids.append(new["_id"]);db.bookings.insert_one(new)
    reward={"id":"milestone-1","amount_paise":1000,"status":"payout_pending","booking_ids":ids}
    db[lr.COLLECTION].insert_one({"_id":booking["customer_id"],"version":2,"rewards":[reward]})
    archive=tmp_path/"reward-fixture.zip"
    snapshot(db,archive)
    target=mongomock.MongoClient()[TARGET]
    restore(archive,target)
    assert target[lr.COLLECTION].find_one()==db[lr.COLLECTION].find_one()
    db[lr.COLLECTION].update_one({},{"$push":{"rewards":dict(reward,id="milestone-2")}})
    bad=tmp_path/"duplicate-booking-fixture.zip"
    snapshot(db,bad)
    empty=mongomock.MongoClient()[TARGET]
    with pytest.raises(ValueError,match="reward ledger"):
        restore(bad,empty)
    assert not empty.list_collection_names()
