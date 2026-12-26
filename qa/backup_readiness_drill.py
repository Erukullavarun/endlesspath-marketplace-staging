#!/usr/bin/env python3
"""Offline recovery rehearsal for generated Endless Path QA records only.

No Mongo URI is accepted, no application imported, no network calls occur.
An archive is deliberately portable canonical Extended JSON, not a mongodump
or a substitute for an Atlas-managed backup.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import mongomock
from bson import ObjectId, json_util
from pymongo.errors import DuplicateKeyError

COLLECTIONS = (
    'users', 'provider_profiles', 'categories', 'services', 'bookings',
    'reviews', 'subscriptions', 'payments', 'cashfree_orders', 'cashfree_live_orders',
    'account_deletion_requests', 'loyalty_reward_ledgers',
    'coupon_quotes', 'coupon_redemptions',
)
EPHEMERAL = ('otp_challenges', 'otp_limits', 'account_deletion_reauth_limits', 'booking_tracking_points', 'booking_job_pins', 'notification_reads', 'staging_login_limits', 'service_reminder_preferences')
LOCATION_PRIVATE = {'provider_location','customer_job_pin','provider_live_location','provider_live_session','tracking_last_sample_at','tracking_last_started_at','location_consent_epoch'}
PAYMENT_SESSION_PRIVATE = {'session', 'payment_session_id'}
# Recovery rehearsal clones are not authentication systems. Never carry credentials
# or proof of verification into an offline test copy.
AUTH_PRIVATE = {'password', 'password_hash', 'access_token', 'refresh_token', 'session',
                'phone_verified', 'phone_verified_at', 'otp_verified', 'otp_verified_at'}
COUPONS_FORCED_INACTIVE = True
RELEASE_CONTROLS = ('payment_release_metadata',)
EXCLUDED = EPHEMERAL + RELEASE_CONTROLS
SOURCE = 'endless_path_fictional_backup_source'
TARGET = 'endless_path_fictional_backup_restore'
FORMAT = 'endless-path-fictional-combined-drill-v7-coupon-inactive-no-reminder-consent-auth-location-or-payment-session'
MAX_ARCHIVE_ENTRY = 4 * 1024 * 1024


def canonical(value):
    return json_util.dumps(value, json_options=json_util.CANONICAL_JSON_OPTIONS,
                           sort_keys=True, separators=(',', ':')).encode('utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ids(n):
    return [ObjectId(f'{i:024x}') for i in range(1, n + 1)]


def build_fixture(client):
    """Create only fictional entities with referentially consistent IDs."""
    assert isinstance(client, mongomock.MongoClient)
    db = client[SOURCE]
    customer, provider, admin, profile, category, service, booking, payment, \
        subscription, review, cashfree = ids(11)
    stamp = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    db.users.create_index('email', unique=True)
    db.provider_profiles.create_index('user_id', unique=True)
    db.reviews.create_index('booking_id', unique=True)
    db.subscriptions.create_index('payment_id', unique=True, sparse=True)
    db.account_deletion_requests.create_index([('status',1),('requested_at',1)])
    db.users.insert_many([
        {'_id': customer, 'email': 'demo-customer@example.test', 'full_name': 'Fictional Customer',
         'role': 'customer', 'credits': 4, 'is_active': True, 'created_at': stamp},
        {'_id': provider, 'email': 'demo-provider@example.test', 'full_name': 'Fictional Provider',
         'role': 'provider', 'credits': 0, 'is_active': True, 'created_at': stamp},
        {'_id': admin, 'email': 'demo-admin@example.test', 'full_name': 'Fictional Admin',
         'role': 'admin', 'is_active': True, 'created_at': stamp},
    ])
    # A generated marker, not an actual hash, token or verification session.
    db.users.update_one({'_id':customer},{'$set':{'password':'FICTIONAL-NOT-A-PASSWORD',
        'refresh_token':'FICTIONAL-NOT-A-TOKEN','phone_verified_at':stamp}})
    db.coupon_quotes.insert_one({'_id':'QA-FIXTURE','code':'QA-FIXTURE',
        'discount_kind':'fixed_paise','discount_value':100,'max_uses':5,'audience':'paid',
        'expires_at':stamp.isoformat(),'active':True,'created_at':stamp.isoformat(),'created_by':str(admin),
        'activated_at':stamp.isoformat(),'activated_by':str(admin)})
    # There is no redemption endpoint. Preserve synthetic historical evidence only.
    db.coupon_redemptions.insert_one({'_id':ObjectId(),'coupon_code':'QA-FIXTURE',
        'customer_id':str(customer),'booking_id':str(booking),'status':'redeemed',
        'created_at':stamp.isoformat(),'amount_paise':100})
    db.provider_profiles.insert_one({'_id': profile, 'user_id': str(provider), 'status': 'approved'})
    db.categories.insert_one({'_id': category, 'name': 'Fictional Home Service'})
    db.services.insert_one({'_id': service, 'provider_id': str(provider), 'category_id': str(category),
                            'title': 'Fictional Service', 'price': 250.0, 'is_active': True})
    db.bookings.insert_one({'_id': booking, 'customer_id': str(customer), 'provider_id': str(provider),
                            'service_id': str(service), 'tracking_reference': 'QA-FICTIONAL-0001',
                            'status': 'completed', 'payment_status': 'paid', 'price': 250.0,
                            'created_at': stamp, 'timeline': [{'status': 'completed', 'at': stamp}]})
    db.payments.insert_one({'_id': payment, 'user_id': str(customer), 'order_id': 'QA-FICTIONAL-PAY',
                            'amount': 25000, 'currency': 'INR', 'status': 'success',
                            'purpose': 'booking', 'reference_id': str(booking), 'created_at': stamp})
    db.subscriptions.insert_one({'_id': subscription, 'user_id': str(customer), 'plan_type': 'monthly',
                                 'payment_id': 'QA-FICTIONAL-SUBSCRIPTION', 'is_active': True})
    db.reviews.insert_one({'_id': review, 'booking_id': str(booking), 'customer_id': str(customer),
                           'provider_id': str(provider), 'rating': 5, 'comment': 'Fictional review'})
    db.cashfree_orders.insert_one({'_id': cashfree, 'order_id': 'QA-FICTIONAL-PENDING',
                                   'user_id': str(customer), 'status': 'pending', 'amount': 250.0, 'session':'FICTIONAL-SANDBOX-SESSION'})
    # Combined candidate: preserve the account deletion request and the verified
    # (fictional) captured payment requiring human settlement/refund review.
    db.cashfree_live_orders.insert_one({'_id':'epl_'+('a'*32),'mode':'production','kind':'booking',
        'user_id':str(customer),'amount_paise':25000,'currency':'INR','status':'paid_pending_review',
        'settlement_status':'not_reconciled','reference':ObjectId(),'session':'FICTIONAL-LIVE-SESSION',
        'booking':{'provider_id':str(provider),'customer_id':str(customer),'service_id':str(service)}})
    db.account_deletion_requests.insert_one({'_id':str(customer),'status':'requested','role':'customer',
        'requested_at':stamp.isoformat()})
    db.account_deletion_reauth_limits.insert_one({'_id':str(customer)+':fictional','attempts':2,'expires_at':stamp})
    # A recovery clone must never inherit an approval marker or production credentials.
    # This fictional marker deliberately lacks all real configuration values.
    db.payment_release_metadata.insert_one({'_id':'cashfree-live-v1','environment':'fictional-QA-only'})
    # Mark that short-lived state must not be resurrected in a recovery clone.
    db.otp_challenges.insert_one({'_id': ObjectId(), 'challenge_id': 'FICTIONAL-NOT-A-CREDENTIAL',
                                  'expires_at': stamp})
    db.otp_limits.insert_one({'_id': ObjectId(), 'expires_at': stamp})
    db.staging_login_limits.insert_one({'_id':'fictional-login-limit','count':2,'expires_at':stamp})
    db.booking_tracking_points.insert_one({'_id':'fictional-session','booking_id':str(booking),'latitude':0.123456,'longitude':0.654321,'expires_at':stamp})
    db.booking_job_pins.insert_one({'_id':booking,'booking_id':str(booking),'latitude':0.654321,'longitude':0.123456,'expires_at':stamp})
    db.notification_reads.insert_one({'_id':'fictional-read-ack','user_id':str(customer),'role':'customer','event_id':'fictional-event','read_at':stamp.isoformat()})
    db.service_reminder_preferences.insert_one({'_id':'fictional-reminder-opt-in','user_id':str(customer),'category':'car_wash','enabled':True,'consented_at':stamp.isoformat()})
    db.bookings.update_one({'_id':booking},{'$set':{'provider_location':{'latitude':0.123,'longitude':0.654},'location_consent_epoch':2,'provider_live_session':{'id':'fictional-session'}}})
    return db


def public_restore_snapshot(value, collection=None):
    # Remove short-lived location fields recursively, including accidental
    # nested copies in durable checkout records. Payment sessions are
    # provider-scoped credentials, not financial history. No real account data.
    private=LOCATION_PRIVATE | (PAYMENT_SESSION_PRIVATE if collection in ('cashfree_orders','cashfree_live_orders') else set())
    if collection == 'users': private = private | AUTH_PRIVATE
    if isinstance(value,dict):
        clean={k:public_restore_snapshot(v,collection) for k,v in value.items() if k not in private}
        # Preserve definition/history, but never re-enable a promotion in a clone.
        if collection == 'coupon_quotes' and 'active' in clean:clean['active']=False
        return clean
    if isinstance(value,list):return [public_restore_snapshot(v,collection) for v in value]
    return value

def docs_for(db,name):
    return [public_restore_snapshot(doc,name) for doc in db[name].find().sort('_id',1)]


def index_specs(collection):
    result = []
    for name, spec in sorted(collection.index_information().items()):
        if name == '_id_':
            continue
        # Never silently turn a partial or collation-aware index into an entirely
        # different constraint. This fixture intentionally does not model them.
        if set(spec)-{'key','v','unique','sparse','expireAfterSeconds'}:
            raise ValueError('Unsupported source index options; production index verification required')
        options = {k: spec[k] for k in ('unique', 'sparse', 'expireAfterSeconds') if k in spec}
        result.append({'name': name, 'keys': [list(t) for t in spec['key']], 'options': options})
    return result


def snapshot(db, destination):
    if db.name != SOURCE or not isinstance(db.client, mongomock.MongoClient):
        raise ValueError('Only the generated in-memory fixture database is supported')
    unknown=set(db.list_collection_names())-set(COLLECTIONS)-set(EXCLUDED)
    if unknown:raise ValueError('Unclassified source collection; update recovery policy before backup')
    index_manifest = {name:index_specs(db[name]) for name in COLLECTIONS}
    manifest = {'format': FORMAT, 'fictional': True, 'excluded_location_fields': sorted(LOCATION_PRIVATE), 'excluded_payment_session_fields': sorted(PAYMENT_SESSION_PRIVATE), 'excluded_auth_fields': sorted(AUTH_PRIVATE), 'coupon_quotes_forced_inactive': COUPONS_FORCED_INACTIVE, 'excluded_ephemeral': list(EPHEMERAL), 'excluded_release_controls': list(RELEASE_CONTROLS), 'collections': {}}
    with ZipFile(destination, 'x', compression=ZIP_DEFLATED) as out:
        for name in COLLECTIONS:
            docs = docs_for(db, name)
            payload = canonical(docs)
            if len(payload) > MAX_ARCHIVE_ENTRY:
                raise ValueError('Fixture file too large')
            manifest['collections'][name] = {'entry': name + '.json', 'count': len(docs),
                                              'sha256': digest(payload), 'indexes': index_manifest[name]}
            out.writestr(name + '.json', payload)
        out.writestr('manifest.json', canonical(manifest))
    return manifest


def load_validated(archive):
    expected = {'manifest.json'} | {n + '.json' for n in COLLECTIONS}
    with ZipFile(archive, 'r') as stream:
        entries = stream.infolist()
        if len(entries) != len(expected) or {e.filename for e in entries} != expected:
            raise ValueError('Archive entries differ from the allowed fictional collection list')
        if any(e.file_size > MAX_ARCHIVE_ENTRY for e in entries):
            raise ValueError('Archive file exceeds local fixture limit')
        manifest = json_util.loads(stream.read('manifest.json'))
        if manifest.get('format') != FORMAT or manifest.get('fictional') is not True:
            raise ValueError('Not an Endless Path fictional drill archive')
        if manifest.get('excluded_location_fields') != sorted(LOCATION_PRIVATE) or manifest.get('excluded_payment_session_fields') != sorted(PAYMENT_SESSION_PRIVATE) or manifest.get('excluded_auth_fields') != sorted(AUTH_PRIVATE) or manifest.get('coupon_quotes_forced_inactive') is not True or manifest.get('excluded_ephemeral') != list(EPHEMERAL) or manifest.get('excluded_release_controls') != list(RELEASE_CONTROLS) or set(manifest.get('collections', {})) != set(COLLECTIONS):
            raise ValueError('Unexpected collection or ephemeral-state contract')
        records = {}
        for name in COLLECTIONS:
            meta = manifest['collections'][name]
            if meta.get('entry') != name + '.json':
                raise ValueError('Unexpected collection entry')
            payload = stream.read(meta['entry'])
            if digest(payload) != meta.get('sha256'):
                raise ValueError('Checksum mismatch: ' + name)
            docs = json_util.loads(payload)
            if not isinstance(docs, list) or type(meta.get('count')) is not int or len(docs) != meta.get('count') or any(not isinstance(doc,dict) or '_id' not in doc for doc in docs):
                raise ValueError('Invalid records/count: ' + name)
            if len({canonical(doc['_id']) for doc in docs}) != len(docs):
                raise ValueError('Duplicate document identity: ' + name)
            if canonical(public_restore_snapshot(docs,name)) != canonical(docs):
                raise ValueError("Private credentials, location, payment-session data or active coupon are excluded from this restore")
            validate_indexes(meta.get('indexes'))
            records[name] = docs
    validate_references(records)
    return manifest, records

def validate_indexes(indexes):
    if not isinstance(indexes,list):raise ValueError('Invalid index manifest')
    names=set()
    for spec in indexes:
        if not isinstance(spec,dict) or set(spec)!={'name','keys','options'}:raise ValueError('Invalid index manifest')
        name=spec['name'];keys=spec['keys'];options=spec['options']
        if not isinstance(name,str) or not 0<len(name)<=128 or name=='_id_' or name in names:raise ValueError('Invalid index name')
        names.add(name)
        if not isinstance(keys,list) or not keys or any(not isinstance(pair,list) or len(pair)!=2 or not isinstance(pair[0],str) or not pair[0] or type(pair[1]) is not int or pair[1] not in (1,-1) for pair in keys):
            raise ValueError('Unsupported fixture index definition')
        if not isinstance(options,dict) or set(options)-{'unique','sparse','expireAfterSeconds'}:raise ValueError('Invalid index options')
        for k,v in options.items():
            if k in ('unique','sparse') and type(v) is not bool:raise ValueError('Invalid index options')
            if k=='expireAfterSeconds' and (type(v) is not int or v<0):raise ValueError('Invalid index options')

def validate_references(records):
    users={str(x['_id']) for x in records['users']}
    categories={str(x['_id']) for x in records['categories']}
    services={str(x['_id']) for x in records['services']}
    bookings={str(x['_id']) for x in records['bookings']}
    def require(row,key,valid,optional=False):
        value=row.get(key)
        if optional and value is None:return
        if value is None or str(value) not in valid:raise ValueError('Orphaned fixture reference: '+key)
    for row in records['provider_profiles']:require(row,'user_id',users)
    for row in records['services']:
        require(row,'provider_id',users);require(row,'category_id',categories)
    for row in records['bookings']:
        require(row,'customer_id',users);require(row,'provider_id',users,optional=True);require(row,'service_id',services)
    for row in records['reviews']:
        require(row,'booking_id',bookings);require(row,'provider_id',users)
    for name in ('subscriptions','payments','cashfree_orders','cashfree_live_orders'):
        for row in records[name]:
            require(row,'user_id',users)
            if isinstance(row.get('booking'),dict):
                for key,valid in (('customer_id',users),('provider_id',users),('service_id',services)):
                    require(row['booking'],key,valid,optional=True)
    for row in records['account_deletion_requests']:require(row,'_id',users)
    coupons={str(x['_id']) for x in records['coupon_quotes']}
    for row in records['coupon_quotes']:
        if row.get('code') != row['_id'] or row.get('active') is not False:
            raise ValueError('Coupon definition must be inactive and identity must match')
        require(row,'created_by',users)
        for key in ('activated_by','deactivated_by'):require(row,key,users,optional=True)
    for row in records['coupon_redemptions']:
        require(row,'coupon_code',coupons);require(row,'customer_id',users)
        require(row,'booking_id',bookings,optional=True)
    bookings_by_id={str(b["_id"]):b for b in records['bookings']}
    for row in records['coupon_redemptions']:
        if row.get('booking_id') is not None and str(bookings_by_id[str(row['booking_id'])]['customer_id']) != str(row['customer_id']):
            raise ValueError('Coupon redemption booking/customer mismatch')
    for ledger in records['loyalty_reward_ledgers']:
        require(ledger,'_id',users)
        used=set()
        for reward in ledger.get('rewards',[]):
            refs=[str(i) for i in reward['booking_ids']]
            if (len(refs)!=6 or len(set(refs))!=6 or set(refs)&used
                    or reward.get('amount_paise') not in (500,1000,2000)
                    or reward.get('status') not in ('issued','payout_pending')
                    or any(b not in bookings_by_id or str(bookings_by_id[b].get('customer_id'))!=str(ledger['_id']) for b in refs)):
                raise ValueError("Invalid or orphaned reward ledger fixture")
            used.update(refs)




def restore(archive, target):
    # Prevalidate every collection before writing, and require a disposable, empty mock.
    if target.name != TARGET or not isinstance(target.client, mongomock.MongoClient):
        raise ValueError('Only the isolated in-memory restore target is supported')
    if target.list_collection_names():
        raise ValueError('Refusing to overwrite a non-empty restore target')
    manifest, records = load_validated(archive)
    # Prove every index/unique constraint and entire insert against a
    # disposable preflight mock before touching the caller's restore target.
    # This is not a MongoDB production transaction or signed archive.
    try:
        populate(mongomock.MongoClient()[TARGET],manifest,records)
    except Exception as error:
        raise ValueError('Fixture restore preflight failed; target remains empty') from error
    try:
        populate(target,manifest,records)
    except Exception as error:
        # Target was guaranteed empty and in-memory only. Discard any
        # collections created by this operation, never a real database.
        for name in target.list_collection_names():
            if name in COLLECTIONS:target.drop_collection(name)
        raise ValueError('Isolated fixture restore failed; discard target') from error
    return manifest

def populate(target,manifest,records):
    for name in COLLECTIONS:
        target.create_collection(name)
        collection = target[name]
        for spec in manifest['collections'][name]['indexes']:
            collection.create_index([tuple(pair) for pair in spec['keys']], name=spec['name'], **spec['options'])
        if records[name]:
            collection.insert_many(records[name])


def verify(source, target, manifest):
    if set(target.list_collection_names()) != set(COLLECTIONS):
        raise AssertionError('Target collections do not match expected durable records')
    for name in COLLECTIONS:
        before, after = docs_for(source, name), docs_for(target, name)
        assert canonical(before) == canonical(after), f'{name}: document contents/types changed'
        assert len(after) == manifest['collections'][name]['count'], f'{name}: count differs'
        assert index_specs(source[name]) == index_specs(target[name]), f'{name}: index metadata differs'
    b = target.bookings.find_one({'tracking_reference': 'QA-FICTIONAL-0001'})
    assert b['status'] == 'completed' and b['payment_status'] == 'paid'
    assert target.users.find_one({'_id': ObjectId(b['customer_id'])})['credits'] == 4
    assert target.users.find_one({'_id': ObjectId(b['provider_id'])})['role'] == 'provider'
    assert target.provider_profiles.find_one({'user_id': b['provider_id']})['status'] == 'approved'
    assert target.services.find_one({'_id': ObjectId(b['service_id'])})['price'] == 250.0
    assert target.payments.find_one({'reference_id': str(b['_id'])})['status'] == 'success'
    assert target.reviews.find_one({'booking_id': str(b['_id'])})['rating'] == 5
    assert target.cashfree_orders.find_one({'order_id': 'QA-FICTIONAL-PENDING'})['status'] == 'pending'
    assert not set(target.list_collection_names()).intersection(EXCLUDED)
    held=target.cashfree_live_orders.find_one({'_id':'epl_'+('a'*32)})
    assert held['status']=='paid_pending_review' and held['settlement_status']=='not_reconciled'
    req=target.account_deletion_requests.find_one({'_id':held['user_id']})
    assert req['status']=='requested' and req['role']=='customer'
    assert target.users.find_one({'_id':ObjectId(held['user_id'])}) is not None
    assert target.users.find_one({'_id':ObjectId(held['booking']['provider_id'])}) is not None


def run(outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=False)
    source, target = build_fixture(mongomock.MongoClient()), mongomock.MongoClient()[TARGET]
    archive = outdir / 'fictional-endless-path-backup.zip'
    manifest = snapshot(source, archive)
    restore(archive, target)
    verify(source, target, manifest)
    result = {'qa_only': True, 'backend': 'mongomock 4.x (in-memory, no network)',
              'collection_counts': {name: manifest['collections'][name]['count'] for name in COLLECTIONS},
              'total_documents': sum(meta['count'] for meta in manifest['collections'].values()),
              'index_definitions': sum(len(meta['indexes']) for meta in manifest['collections'].values()),
              'excluded_ephemeral': list(EPHEMERAL), 'excluded_release_controls': list(RELEASE_CONTROLS), 'excluded_payment_session_fields': sorted(PAYMENT_SESSION_PRIVATE), 'excluded_auth_fields': sorted(AUTH_PRIVATE), 'coupon_quotes_forced_inactive': COUPONS_FORCED_INACTIVE, 'archive_sha256': digest(archive.read_bytes()),
              'status': 'PASS', 'actual_atlas_backup_and_restore': 'NOT RUN / authorization required'}
    (outdir / 'report.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, help='A new local output directory (must not exist)')
    run(parser.parse_args().out)
