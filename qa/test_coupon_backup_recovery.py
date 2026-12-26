"""Only local in-memory fixture recovery; no actual auth or coupon redemption."""
from zipfile import ZipFile
import mongomock, pytest
from bson import ObjectId
from backup_readiness_drill import build_fixture,snapshot,restore,verify,TARGET,AUTH_PRIVATE
from test_privacy_backup_hardening import rewrite
from test_functional import qa,run,h

def test_coupon_history_preserved_inactive_auth_removed(tmp_path):
    src=build_fixture(mongomock.MongoClient());archive=tmp_path/'coupon-fixture.zip'
    before=src.coupon_quotes.find_one();assert before['active'] is True
    manifest=snapshot(src,archive);dest=mongomock.MongoClient()[TARGET]
    restore(archive,dest);verify(src,dest,manifest)
    assert dest.coupon_quotes.find_one()==dict(before,active=False)
    assert src.coupon_quotes.find_one()['active'] is True
    assert dest.coupon_redemptions.find_one()==src.coupon_redemptions.find_one()
    assert manifest['coupon_quotes_forced_inactive'] is True
    assert manifest['excluded_auth_fields']==sorted(AUTH_PRIVATE)
    assert all(AUTH_PRIVATE.isdisjoint(row) for row in dest.users.find())
    with ZipFile(archive) as z:assert b'FICTIONAL-NOT-A-PASSWORD' not in z.read('users.json')

@pytest.mark.parametrize('case',['actor','customer','code','booking','active','auth'])
def test_coupon_or_auth_tamper_rejected_without_partial_restore(tmp_path,case):
    src=build_fixture(mongomock.MongoClient());archive=tmp_path/'original.zip';snapshot(src,archive)
    altered=tmp_path/'altered.zip'
    if case=='actor':
        rewrite(archive,altered,'coupon_quotes',lambda docs,meta:docs[0].update(created_by=str(ObjectId())))
    elif case=='customer':
        rewrite(archive,altered,'coupon_redemptions',lambda docs,meta:docs[0].update(customer_id=str(ObjectId())))
    elif case=='code':
        rewrite(archive,altered,'coupon_redemptions',lambda docs,meta:docs[0].update(coupon_code='UNKNOWN'))
    elif case=='booking':
        rewrite(archive,altered,'coupon_redemptions',lambda docs,meta:docs[0].update(customer_id=str(src.users.find_one({'role':'provider'})['_id'])))
    elif case=='active':
        rewrite(archive,altered,'coupon_quotes',lambda docs,meta:docs[0].update(active=True))
    elif case=='auth':
        rewrite(archive,altered,'users',lambda docs,meta:docs[0].update(password='FICTIONAL-INJECTED'))
    target=mongomock.MongoClient()[TARGET]
    with pytest.raises(ValueError):restore(altered,target)
    assert not target.list_collection_names()

def test_unsupported_partial_phone_index_refuses_fixture_not_silent(tmp_path):
    src=build_fixture(mongomock.MongoClient())
    # mongomock's build path does not model missing-value partial uniqueness
    # correctly. Give each fixture a unique non-phone marker to exercise only
    # metadata rejection, never claim real MongoDB index semantics.
    for i,row in enumerate(src.users.find()):
        src.users.update_one({'_id':row['_id']},{'$set':{'phone_e164':'FICTIONAL-NOT-A-PHONE-'+str(i)}})
    src.users.create_index('phone_e164',unique=True,partialFilterExpression={'phone_e164':{'$type':'string'}})
    out=tmp_path/'no-partial-dump.zip'
    with pytest.raises(ValueError,match='Unsupported source index'):snapshot(src,out)
    assert not out.exists()

def test_coupon_inventory_scopes_counts_without_revealing_data(qa):
    cid,pid,aid=map(lambda r:str(qa.ids[r]),('customer','provider','admin'))
    run(qa.db.coupon_quotes.insert_one({'_id':'PRIVATE-FIXTURE-COUPON','code':'PRIVATE-FIXTURE-COUPON','created_by':aid,'activated_by':aid,'active':True}))
    run(qa.db.coupon_redemptions.insert_many([
        {'_id':'one','customer_id':cid,'booking_id':str(qa.booking),'coupon_code':'PRIVATE-FIXTURE-COUPON','status':'redeemed'},
        {'_id':'unrelated','customer_id':'fictional-other','coupon_code':'PRIVATE-FIXTURE-COUPON','status':'redeemed'}]))
    run(qa.db.account_deletion_requests.insert_one({'_id':cid,'status':'requested','role':'customer','requested_at':'2026-01-01'}))
    path=f'/api/admin/account-deletion/requests/{cid}/inventory'; ah=h(qa.token('admin'))
    assert qa.c.get(path,headers=h(qa.token('customer'))).status_code==403
    response=qa.c.get(path,headers=ah);assert response.status_code==200
    data=response.json(); assert data['counts']['coupon_definition_actor_records']==0 and data['counts']['coupon_redemption_records']==1
    assert data['unclassified_collection_count']==0
    assert 'PRIVATE-FIXTURE-COUPON' not in response.text and 'fictional-other' not in response.text
    # Provider counts the related booking evidence; no actual account is removed.
    run(qa.db.account_deletion_requests.insert_one({'_id':pid,'status':'requested','role':'provider','requested_at':'2026-01-01'}))
    response=qa.c.get(f'/api/admin/account-deletion/requests/{pid}/inventory',headers=ah)
    assert response.status_code==200 and response.json()['counts']['coupon_redemption_records']==1
    assert run(qa.db.coupon_redemptions.count_documents({}))==2
    assert run(qa.db.users.count_documents({}))==3
