from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import mongomock
import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from backup_readiness_drill import *

@pytest.fixture
def sample(tmp_path):
    source = build_fixture(mongomock.MongoClient())
    archive = tmp_path / 'fixture.zip'
    manifest = snapshot(source, archive)
    return source, archive, manifest

def fresh():
    return mongomock.MongoClient()[TARGET]

def test_exact_document_and_index_restore(sample):
    source, archive, manifest = sample
    target = fresh()
    restore(archive, target)
    verify(source, target, manifest)
    assert len(target.list_collection_names()) == 14
    assert sum(target[name].count_documents({}) for name in COLLECTIONS) == 15

def test_index_constraints_preserved(sample):
    _, archive, _ = sample
    target = fresh()
    restore(archive, target)
    with pytest.raises(DuplicateKeyError):
        target.users.insert_one({'email': 'demo-customer@example.test'})
    with pytest.raises(DuplicateKeyError):
        target.reviews.insert_one({'booking_id': target.reviews.find_one()['booking_id']})
    with pytest.raises(DuplicateKeyError):
        target.subscriptions.insert_one({'payment_id': 'QA-FICTIONAL-SUBSCRIPTION'})
    with pytest.raises(DuplicateKeyError):
        target.provider_profiles.insert_one({'user_id': target.provider_profiles.find_one()['user_id']})

def test_excludes_transient_otp_and_rate_state(sample):
    source, archive, _ = sample
    assert all(source[c].count_documents({}) == 1 for c in EXCLUDED)
    target = fresh()
    restore(archive, target)
    assert set(EXCLUDED).isdisjoint(target.list_collection_names())

def test_mismatched_file_detected_before_any_restore(sample, tmp_path):
    _, archive, _ = sample
    altered = tmp_path / 'altered.zip'
    with ZipFile(archive) as src, ZipFile(altered, 'x', compression=ZIP_DEFLATED) as dst:
        for entry in src.infolist():
            data = src.read(entry.filename)
            if entry.filename == 'bookings.json':
                data += b' '
            dst.writestr(entry.filename, data)
    target = fresh()
    with pytest.raises(ValueError, match='Checksum mismatch'):
        restore(altered, target)
    assert not target.list_collection_names()

def test_nonempty_target_refuses_overwrite(sample):
    _, archive, _ = sample
    target = fresh()
    target.users.insert_one({'email':'existing@example.test'})
    with pytest.raises(ValueError, match='Refusing to overwrite'):
        restore(archive, target)
    assert target.users.count_documents({}) == 1

def test_wrong_source_and_target_refused(sample, tmp_path):
    _, archive, _ = sample
    with pytest.raises(ValueError, match='Only the generated'):
        snapshot(mongomock.MongoClient().other, tmp_path / 'bad.zip')
    with pytest.raises(ValueError, match='Only the isolated'):
        restore(archive, mongomock.MongoClient().other)

def test_extra_archive_entry_refused(sample, tmp_path):
    _, archive, _ = sample
    changed = tmp_path / 'extra.zip'
    with ZipFile(archive) as src, ZipFile(changed, 'x') as dst:
        for name in src.namelist():
            dst.writestr(name, src.read(name))
        dst.writestr('otp_challenges.json', b'[]')
    target = fresh()
    with pytest.raises(ValueError, match='allowed fictional'):
        restore(changed, target)
    assert not target.list_collection_names()


def test_live_review_and_deletion_request_retained_without_release_marker(sample):
    source, archive, manifest=sample;target=fresh();restore(archive,target);verify(source,target,manifest)
    assert target.cashfree_live_orders.find_one({'_id':'epl_'+('a'*32)})['status']=='paid_pending_review'
    request=target.account_deletion_requests.find_one();assert request['status']=='requested'
    assert target.users.find_one({'_id':ObjectId(request['_id'])}) is not None
    assert 'payment_release_metadata' not in target.list_collection_names()
    assert 'account_deletion_reauth_limits' not in target.list_collection_names()

def test_rejected_release_control_file(sample,tmp_path):
    _,archive,_=sample;changed=tmp_path/'release-marker-injected.zip'
    with ZipFile(archive) as src, ZipFile(changed,'x') as dst:
        for name in src.namelist():dst.writestr(name,src.read(name))
        dst.writestr('payment_release_metadata.json',b'[]')
    target=fresh()
    with pytest.raises(ValueError,match='allowed fictional'):restore(changed,target)
    assert not target.list_collection_names()

def test_location_never_copied_into_fictional_backup_or_restore(sample):
    source,archive,manifest=sample;target=fresh();restore(archive,target);verify(source,target,manifest)
    assert source.bookings.find_one()["provider_location"]["latitude"]==0.123
    row=target.bookings.find_one()
    assert LOCATION_PRIVATE.isdisjoint(row)
    assert "booking_tracking_points" not in target.list_collection_names()
    assert "booking_job_pins" not in target.list_collection_names()
    assert manifest["excluded_location_fields"]==sorted(LOCATION_PRIVATE)
    with ZipFile(archive) as z:
        assert b"fictional-session" not in z.read("bookings.json")
