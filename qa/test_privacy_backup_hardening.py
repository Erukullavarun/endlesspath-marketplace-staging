"""Only generated fictional data, no Atlas or payment network."""
from datetime import datetime,timezone
from zipfile import ZipFile
import mongomock
import pytest
from bson import ObjectId, json_util
from backup_readiness_drill import (
    build_fixture, snapshot, restore, verify, SOURCE, TARGET, COLLECTIONS,
    canonical, digest, EXCLUDED, PAYMENT_SESSION_PRIVATE, load_validated
)

@pytest.fixture
def fixture(tmp_path):
    src=build_fixture(mongomock.MongoClient())
    archive=tmp_path/'fictional.zip'
    manifest=snapshot(src,archive)
    return src,archive,manifest

def rewrite(archive,output,collection,mutate):
    with ZipFile(archive) as z:
        contents={name:z.read(name) for name in z.namelist()}
    manifest=json_util.loads(contents['manifest.json'])
    name=collection+'.json'
    docs=json_util.loads(contents[name])
    mutate(docs,manifest['collections'][collection])
    contents[name]=canonical(docs)
    manifest['collections'][collection]['sha256']=digest(contents[name])
    manifest['collections'][collection]['count']=len(docs)
    contents['manifest.json']=canonical(manifest)
    with ZipFile(output,'x') as z:
        for n,data in contents.items():z.writestr(n,data)

def test_notification_ack_and_payment_sessions_excluded(fixture):
    source,archive,manifest=fixture
    assert source.notification_reads.count_documents({})==1
    assert source.cashfree_orders.find_one()['session']=='FICTIONAL-SANDBOX-SESSION'
    target=mongomock.MongoClient()[TARGET]
    restore(archive,target);verify(source,target,manifest)
    assert 'notification_reads' in manifest['excluded_ephemeral']
    assert manifest['excluded_payment_session_fields']==sorted(PAYMENT_SESSION_PRIVATE)
    assert target.cashfree_orders.find_one()['status']=='pending'
    assert target.cashfree_live_orders.find_one()['status']=='paid_pending_review'
    assert 'session' not in target.cashfree_orders.find_one() and 'session' not in target.cashfree_live_orders.find_one()
    assert not set(EXCLUDED).intersection(target.list_collection_names())
    with ZipFile(archive) as z:
        assert b'FICTIONAL-SANDBOX-SESSION' not in z.read('cashfree_orders.json')
        assert b'FICTIONAL-LIVE-SESSION' not in z.read('cashfree_live_orders.json')

def test_unclassified_source_collection_fails_before_archive(tmp_path):
    source=build_fixture(mongomock.MongoClient())
    source.future_customer_data.insert_one({'fictional':True})
    out=tmp_path/'must-not-exist.zip'
    with pytest.raises(ValueError,match='Unclassified'):snapshot(source,out)
    assert not out.exists()

@pytest.mark.parametrize('problem', ['orphan','duplicate-id','unique-conflict','index-injection','payment-session'])
def test_invalid_semantics_cannot_partially_restore(fixture,tmp_path,problem):
    _,archive,_=fixture
    changed=tmp_path/('recomputed-checksum-'+problem+'.zip')
    if problem=='orphan':
        rewrite(archive,changed,'services',lambda docs,meta:docs[0].update(provider_id=str(ObjectId())))
    elif problem=='duplicate-id':
        rewrite(archive,changed,'users',lambda docs,meta:docs.append(dict(docs[0])))
    elif problem=='unique-conflict':
        rewrite(archive,changed,'users',lambda docs,meta:docs.append({**docs[0],'_id':ObjectId()}))
    elif problem=='index-injection':
        rewrite(archive,changed,'payments',lambda docs,meta:meta['indexes'].append({'name':'unsupported','keys':[['user_id','text']],'options':{}}))
    elif problem=='payment-session':
        rewrite(archive,changed,'cashfree_orders',lambda docs,meta:docs[0].update(session='FICTIONAL-INJECTED-SESSION'))
    target=mongomock.MongoClient()[TARGET]
    with pytest.raises(ValueError):restore(changed,target)
    assert not target.list_collection_names()
