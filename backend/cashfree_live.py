"""Release candidate: gated production Cashfree collection for approved physical bookings.

Never import/configure the test gateway here. No live checkout is possible unless
all external approvals have been attested in server-only configuration and the
application uses the explicitly named, separately initialized production DB.
The caller must NOT use these flags until the live merchant/domain/settlement and
refund processes have been independently verified. No refunds/payouts are issued.
"""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
from ipaddress import ip_address
import base64
import hashlib
import hmac
import json
import os
import re
import secrets

import httpx
from bson import ObjectId
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from cashfree_sandbox import paise
from account_deletion import ensure_no_pending_request, pending, eligible_provider_ids
import provider_access
import commission

PRODUCTION_BASE = 'https://api.cashfree.com/pg'
API_VERSION = '2025-01-01'
ORDER_ID = re.compile(r'epl_[a-f0-9]{32}')
MAX_BODY = 64 * 1024
LIVE_COLLECTION = 'cashfree_live_orders'
APPROVALS = (
    'CASHFREE_LIVE_MERCHANT_VERIFIED',
    'CASHFREE_LIVE_DOMAIN_VERIFIED',
    'CASHFREE_LIVE_SETTLEMENT_APPROVED',
    'CASHFREE_LIVE_REFUND_PROCESS_APPROVED',
    'CASHFREE_LIVE_PHYSICAL_SERVICES_APPROVED',
)

@dataclass(frozen=True, repr=False)
class LiveConfig:
    app_id: str
    secret: str
    public_origin: str
    webhook_url: str
    db_name: str
    terms_url: str
    refund_policy_url: str
    policy_version: str


def now():
    return datetime.now(timezone.utc)


def oid(v):
    return ObjectId(v) if isinstance(v, str) and ObjectId.is_valid(v) else v


def configured_mode():
    """Read-only mode selection; invalid/misconfigured production never falls back to sandbox."""
    mode = os.getenv('CASHFREE_MODE', 'sandbox')
    deployment = os.getenv('ENDLESS_PATH_DEPLOYMENT', 'preview')
    if mode == 'production':
        return 'production'  # get_config must still succeed before external calls.
    if mode == 'sandbox' and deployment != 'production':
        return 'sandbox'
    return 'disabled'


def production_context():
    return configured_mode() == 'production' or os.getenv('ENDLESS_PATH_DEPLOYMENT') == 'production'


def _origin(value):
    try:
        u = urlsplit(value)
        host = u.hostname or ''
        if (u.scheme != 'https' or u.username or u.password or u.port not in (None, 443)
                or u.path or u.query or u.fragment or not re.fullmatch(r'[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', host)):
            raise ValueError()
        if any(re.search(r'(^|[-.])'+x+r'([-.]|$)', host, re.I) for x in ('localhost','staging','sandbox','qa','demo','test')):
            raise ValueError()
        if host.lower().endswith(('.test','.invalid','.localhost','.example')) or host.lower() in ('example.com','example.net','example.org') or any(host.lower().endswith('.'+x) for x in ('example.com','example.net','example.org')):
            raise ValueError()
        try:
            ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError()
        return 'https://' + host.lower()
    except (TypeError, ValueError):
        raise HTTPException(503, 'Live payments are not configured')


def get_config(db):
    # Deliberately require separate production DB and explicit operational approvals.
    # These flags record human approval; they are not a KYC verification service.
    if (configured_mode() != 'production' or os.getenv('ENDLESS_PATH_DEPLOYMENT') != 'production'
            or os.getenv('STAGING_MODE','').lower() in ('1','true','yes')
            or os.getenv('CASHFREE_LIVE_RELEASE') != 'approved-physical-services-v1'
            or os.getenv('CASHFREE_LIVE_SETTLEMENT_MODEL') != 'merchant-of-record-reviewed'
            or any(os.getenv(flag) != '1' for flag in APPROVALS)):
        raise HTTPException(503, 'Live payments are not configured')
    db_name = os.getenv('CASHFREE_LIVE_DB_NAME', '')
    if (not re.fullmatch(r'[A-Za-z0-9_-]{8,48}', db_name)
            or any(word in db_name.lower() for word in ('qa','test','demo','stag','sandbox','preview'))
            or 'prod' not in db_name.lower() or db.name != db_name or os.getenv('DB_NAME') != db_name):
        raise HTTPException(503, 'Live payments are not configured')
    app_id, secret = os.getenv('CASHFREE_LIVE_APP_ID', ''), os.getenv('CASHFREE_LIVE_SECRET', '')
    if (not app_id or not secret or app_id == os.getenv('CASHFREE_SANDBOX_APP_ID')
            or secret == os.getenv('CASHFREE_SANDBOX_SECRET')):
        raise HTTPException(503, 'Live payments are not configured')
    origin = _origin(os.getenv('CASHFREE_LIVE_PUBLIC_ORIGIN', ''))
    webhook = os.getenv('CASHFREE_LIVE_WEBHOOK_URL', '')
    if webhook != origin + '/api/cashfree/live/webhook':
        raise HTTPException(503, 'Live payments are not configured')
    version=os.getenv('CASHFREE_LIVE_POLICY_VERSION','')
    terms=os.getenv('CASHFREE_LIVE_TERMS_URL','')
    refund=os.getenv('CASHFREE_LIVE_REFUND_POLICY_URL','')
    if not re.fullmatch(r'[A-Za-z0-9._-]{5,80}',version) or terms==refund:
        raise HTTPException(503,'Live payments are not configured')
    for page in (terms,refund):
        try: parsed=urlsplit(page)
        except ValueError: raise HTTPException(503,'Live payments are not configured')
        if (page != origin+parsed.path or not parsed.path.startswith('/') or parsed.path=='/'
                or parsed.path.startswith('/api/') or parsed.query or parsed.fragment):
            raise HTTPException(503,'Live payments are not configured')
    return LiveConfig(app_id, secret, origin, webhook, db_name, terms, refund, version)


async def assert_live_database(db, config):
    # Separate trusted marker must be provisioned during approved production setup;
    # this module never writes it and public registration/service edits cannot set it.
    marker = await db.payment_release_metadata.find_one({
        '_id':'cashfree-live-v1','environment':'production','database':config.db_name,
        'public_origin':config.public_origin,'approval':'physical-services-reviewed','policy_version':config.policy_version,
        'settlement_model':'merchant-of-record-reviewed',
        'merchant_app_id_sha256':hashlib.sha256(config.app_id.encode()).hexdigest(),
        'terms_url':config.terms_url,'refund_policy_url':config.refund_policy_url,
    })
    if not marker:
        raise HTTPException(503,'Live payments are not configured')


def new_checkouts_enabled():
    # Operators can pause new charges while continuing existing payment reconciliation.
    return os.getenv('CASHFREE_LIVE_NEW_CHECKOUTS') == '1'


class LiveGateway:
    def __init__(self, config):
        self.config = config

    async def _request(self, method, path, payload=None, idempotency=None):
        headers = {'x-client-id': self.config.app_id, 'x-client-secret': self.config.secret,
                   'x-api-version': API_VERSION}
        if idempotency:
            headers['x-idempotency-key'] = idempotency
        # URL is fixed and identifier checked before construction; never follow redirects.
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as http:
                resp = await http.request(method, PRODUCTION_BASE + path, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict):
                    raise ValueError()
                return data
        except (httpx.HTTPError, ValueError):
            # Never emit the provider payload, keys, customer data or SQL/database details.
            raise HTTPException(502, 'Payment provider temporarily unavailable; use the same checkout to retry')

    async def create_order(self, payload, key):
        if not ORDER_ID.fullmatch(payload.get('order_id', '')):
            raise HTTPException(422, 'Invalid live order')
        return await self._request('POST', '/orders', payload, key)

    async def get_order(self, order_id):
        if not ORDER_ID.fullmatch(order_id):
            raise HTTPException(404, 'Checkout not found')
        return await self._request('GET', '/orders/' + order_id)


def _scope(key, user_id=None):
    if not isinstance(key, str) or not ORDER_ID.fullmatch(key):
        raise HTTPException(404, 'Checkout not found')
    query = {'_id': key, 'mode': 'production', 'kind': 'booking'}
    if user_id is not None:
        query['user_id'] = user_id
    return query


def _collection(db):
    return db[LIVE_COLLECTION]


async def _eligible(db, user_id, service_id):
    await ensure_no_pending_request(db,user_id)
    # Flags are server-side, not writable through the existing public registration or
    # service creation/edit models. A clean, reviewed production migration must set them.
    customer = await db.users.find_one({'_id': oid(user_id), 'role': 'customer', 'is_active': True,
                                         'payment_environment': 'production', 'payment_review_status': 'approved'})
    service = await db.services.find_one({'_id': oid(service_id), 'is_active': True,
                                          'payment_environment': 'production', 'billing_class': 'physical_service',
                                          'payment_review_status': 'approved'})
    if not customer or not service:
        raise HTTPException(409, 'Live checkout is unavailable for this account or service')
    await ensure_no_pending_request(db,service["provider_id"],provider=True)
    provider = await db.provider_profiles.find_one({'user_id': service['provider_id'], 'status': 'approved',
                                                    'payment_environment': 'production', 'settlement_review_status': 'approved'})
    provider_user = await db.users.find_one({'_id': oid(service['provider_id']), 'role': 'provider', 'is_active': True,
                                              'payment_environment': 'production'})
    if not provider or not provider_user:
        raise HTTPException(409, 'Live checkout is unavailable for this provider')
    return customer, service


def _scheduled(value):
    try:
        dt = datetime.fromisoformat((value or '').replace('Z','+00:00'))
        if dt.tzinfo is None or dt <= now():
            raise ValueError()
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(422, 'Select a future booking time')


def _cf_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise HTTPException(502, 'Payment order identity was not returned by the provider')
    s = str(value)
    if not re.fullmatch(r'[0-9]{1,40}', s):
        raise HTTPException(502, 'Payment order identity was not returned by the provider')
    return s


def _result(record, status):
    result = {'status': status, 'kind': 'booking', 'mode': 'production'}
    if status == 'paid':
        result['reference_id'] = str(record['reference'])
    if status == 'review':
        result['detail'] = ('Payment record needs manual review; payment is not confirmed. Do not pay again.'
                            if record.get('status') == 'payment_mismatch_review' else
                            'Payment verified; booking requires support review. Do not pay again.')
    return result


async def create_checkout(db, gateway, config, data, user):
    if user.get('role') != 'customer':
        raise HTTPException(403, 'Customer access required')
    if not new_checkouts_enabled():
        raise HTTPException(503,'New live payments are paused')
    if data.kind != 'booking' or data.plan is not None:
        raise HTTPException(403, 'Digital subscriptions are not enabled for live Cashfree checkout')
    if data.accepted_policy_version != config.policy_version:
        raise HTTPException(409,'Review the current booking terms and refund policy before payment')
    if not data.service_id or not (data.service_address or '').strip():
        raise HTTPException(422, 'Select a service and service address')
    customer, service = await _eligible(db, user['sub'], data.service_id)
    dt = _scheduled(data.scheduled_date)
    key = 'epl_' + data.request_id.hex
    scope = _scope(key, user['sub'])
    coll = _collection(db)
    payload = data.model_dump(mode='json',exclude={'expected_amount_paise'} if data.expected_amount_paise is None else set())
    if data.expected_amount_paise is not None and data.expected_amount_paise != paise(service['price']):
        raise HTTPException(409,'Service price changed; refresh your quote before checkout')
    record = await coll.find_one(scope)
    if record:
        if record['request'] != payload:
            raise HTTPException(409, 'Start a new checkout for changed details')
        if record['status'] != 'created' or record['expires_at'] <= now().isoformat():
            raise HTTPException(409, 'Check the existing payment status; do not pay again')
        await provider_access.require_active_approved(db,record['booking']['provider_id'],customer_context=True)
        if data.expected_amount_paise is not None and data.expected_amount_paise!=record['amount_paise']:
            raise HTTPException(409,'Existing order amount differs; check its status before a new payment')
        if record.get('session'):
            return {'order_id': key, 'payment_session_id': record['session'], 'mode': 'production'}
    else:
        # Immutable server price in integer paise. No price/currency/id supplied by frontend.
        amount = paise(service['price'])
        expiry = min(now() + timedelta(minutes=30), dt).isoformat()
        record = {**scope, 'request': payload, 'status': 'created', 'created_at': now().isoformat(),
                  'expires_at': expiry, 'amount_paise': amount, 'currency': 'INR', 'reference': ObjectId(),
                  'booking': {'customer_id':user['sub'], 'customer_name':customer['full_name'],
                    'provider_id':service['provider_id'], 'provider_name':service['provider_name'],
                    'service_id':str(service['_id']), 'service_title':service['title'],
                    'scheduled_date':dt.isoformat(), 'notes':data.notes, 'service_address':data.service_address,
                    **commission.snapshot_fields(amount/100), 'price':amount/100, 'tracking_reference':'EP-'+secrets.token_hex(6).upper()},
                  'customer_details': {'customer_id':user['sub'], 'customer_name':customer['full_name'],
                    'customer_email':customer['email'], 'customer_phone':customer['phone']}}
        try:
            await coll.insert_one(record)
        except DuplicateKeyError:
            raise HTTPException(409, 'Checkout already exists; use its original request')
    # Recheck deletion state as close to the external operation as possible.
    # Final account deletion remains unavailable: the remaining concurrent
    # race cannot discard captured payments or committed financial history.
    await ensure_no_pending_request(db,user['sub'])
    await ensure_no_pending_request(db,record['booking']['provider_id'],provider=True)
    await provider_access.require_active_approved(db,record['booking']['provider_id'],customer_context=True)
    order_payload = {'order_id':key, 'order_amount':record['amount_paise']/100, 'order_currency':'INR',
                     'order_expiry_time':record['expires_at'], 'customer_details':record['customer_details'],
                     'order_meta': {'notify_url':config.webhook_url}}
    response = await gateway.create_order(order_payload, str(data.request_id))
    session = response.get('payment_session_id')
    if response.get('order_id') != key or not isinstance(session, str) or not session or len(session)>4096:
        raise HTTPException(502, 'Payment session was not returned by the provider')
    remote_id = _cf_id(response.get('cf_order_id'))
    # If the request times out, the same idempotency key/payload is reused. Do not
    # replace an established provider order identity or create a second local order.
    changed = await coll.update_one({**scope, 'status':'created', '$or':[{'cf_order_id':{'$exists':False}},{'cf_order_id':remote_id}]},
                                     {'$set':{'session':session,'cf_order_id':remote_id}})
    if not changed.matched_count:
        raise HTTPException(409, 'Check the existing payment status; do not pay again')
    return {'order_id':key,'payment_session_id':session,'mode':'production'}


async def _finish_verified(db, record):
    coll = _collection(db)
    scope = _scope(record['_id'], record['user_id'])
    if record['status'] == 'paid_verified':
        decision = 'fulfilling'
        try:
            _, svc = await _eligible(db, record['user_id'], record['booking']['service_id'])
            _scheduled(record['booking']['scheduled_date'])
            if svc['provider_id'] != record['booking']['provider_id']:
                decision = 'paid_pending_review'
        except HTTPException:
            decision = 'paid_pending_review'
        await coll.update_one({**scope,'status':'paid_verified'}, {'$set':{'status':decision}})
    record = await coll.find_one(scope)
    if record['status'] == 'paid_pending_review':
        return _result(record,'review')
    if record['status'] == 'fulfilled':
        return _result(record,'paid')
    if record['status'] != 'fulfilling':
        return _result(record,'pending')
    # Stable booking key and $setOnInsert prevent duplicate fulfilment, including
    # a crash after booking insert and a second webhook arriving later.
    stamp=record['verified_paid_at']
    booking={**record['booking'],'status':'pending','created_at':stamp,'completed_at':None,
             'payment_status':'paid','payment_mode':'cashfree_production','payment_order_id':record['_id'],
             'payment_amount_paise':record['amount_paise'],'settlement_status':'not_reconciled',
             'timeline':[{'status':'pending','at':stamp}]}
    try:
        await db.bookings.update_one({'_id':record['reference']},{'$setOnInsert':booking},upsert=True)
    except DuplicateKeyError:
        pass  # Another verified callback may have inserted the same stable booking.
    existing=await db.bookings.find_one({'_id':record['reference']})
    if (not existing or existing.get('payment_order_id')!=record['_id']
            or existing.get('payment_mode')!='cashfree_production'
            or existing.get('payment_amount_paise')!=record['amount_paise']
            or existing.get('customer_id')!=record['user_id']
            or existing.get('provider_id')!=record['booking']['provider_id']):
        await coll.update_one({**scope,'status':'fulfilling'},{'$set':{'status':'paid_pending_review'}})
        return _result(record,'review')
    await coll.update_one({**scope,'status':'fulfilling'},{'$set':{'status':'fulfilled','fulfilled_at':now().isoformat()}})
    record=await coll.find_one(scope)
    return _result(record,'paid' if record['status']=='fulfilled' else 'review')


async def confirm_checkout(db, gateway, key, user_id):
    scope = _scope(key,user_id)
    coll = _collection(db)
    record = await coll.find_one(scope)
    if not record:
        raise HTTPException(404,'Checkout not found')
    if record['status']=='fulfilled':
        return _result(record,'paid')
    if record['status'] in ('paid_pending_review','payment_mismatch_review'):
        return _result(record,'review')
    if record['status'] in ('paid_verified','fulfilling'):
        return await _finish_verified(db,record)
    if not record.get('cf_order_id'):
        raise HTTPException(503,'Order session is still being prepared; retry original checkout')
    remote=await gateway.get_order(key)
    if remote.get('order_id')!=key or _cf_id(remote.get('cf_order_id'))!=record['cf_order_id']:
        await coll.update_one({**scope,'status':{'$in':['created','closed']}},
                              {'$set':{'status':'payment_mismatch_review','reconciliation_issue':'order_identity_mismatch'}})
        raise HTTPException(409,'Payment order identity needs review; do not pay again')
    if remote.get('order_status') in ('EXPIRED','TERMINATED'):
        await coll.update_one({**scope,'status':'created'},{'$set':{'status':'closed'}})
        record=await coll.find_one(scope)
        if record['status'] in ('paid_verified','fulfilling'):
            return await _finish_verified(db,record)
        status='paid' if record['status']=='fulfilled' else 'review' if record['status'] in ('paid_pending_review','payment_mismatch_review') else 'expired'
        return _result(record,status)
    if remote.get('order_status')!='PAID':
        return _result(record,'expired' if record['status']=='closed' else 'pending')
    try:
        amount_ok=remote.get('order_currency')=='INR' and paise(remote.get('order_amount'))==record['amount_paise']
    except HTTPException:
        amount_ok=False
    if not amount_ok:
        await coll.update_one({**scope,'status':{'$in':['created','closed']}},
                              {'$set':{'status':'payment_mismatch_review','reconciliation_issue':'amount_or_currency_mismatch'}})
        raise HTTPException(409,'Payment amount or currency needs manual review; do not pay again')
    stamp={'verified_paid_at':now().isoformat(),'settlement_status':'not_reconciled'}
    # Once a checkout has closed, a late capture must preserve the financial
    # obligation without silently creating a new booking after the customer saw expiry.
    # Compare-and-set keeps concurrently verified and review-held orders authoritative.
    await coll.update_one({**scope,'status':'created'},
                          {'$set':{'status':'paid_verified',**stamp}})
    await coll.update_one({**scope,'status':'closed'},
                          {'$set':{'status':'paid_pending_review','reconciliation_issue':'late_capture_after_expiry',**stamp}})
    record=await coll.find_one(scope)
    if record['status']=='payment_mismatch_review':return _result(record,'review')
    return await _finish_verified(db,record)


async def webhook(db,gateway,config,raw,signature,timestamp):
    # Authenticate the raw bytes before parsing, ignoring body fields as money proof.
    if (not isinstance(signature,str) or len(signature)>128 or not isinstance(timestamp,str)
            or not re.fullmatch(r'[0-9]{10,16}',timestamp) or len(raw)>MAX_BODY):
        raise HTTPException(400,'Invalid webhook')
    expected=base64.b64encode(hmac.new(config.secret.encode(),timestamp.encode()+raw,hashlib.sha256).digest()).decode()
    if not hmac.compare_digest(expected,signature):
        raise HTTPException(401,'Webhook verification failed')
    try:
        body=json.loads(raw)
        event_type=body['type']
        key=body['data']['order']['order_id']
    except (ValueError,TypeError,KeyError):
        raise HTTPException(400,'Invalid webhook')
    if not isinstance(key,str) or not ORDER_ID.fullmatch(key) or event_type not in ('PAYMENT_SUCCESS_WEBHOOK','PAYMENT_FAILED_WEBHOOK','PAYMENT_USER_DROPPED_WEBHOOK'):
        return {'received':True,'status':'ignored'}
    record=await _collection(db).find_one(_scope(key))
    if not record:
        return {'received':True,'status':'ignored'}
    result=await confirm_checkout(db,gateway,key,record['user_id'])
    return {'received':True,'status':result['status']}


async def list_checkouts(db,user):
    records=await _collection(db).find({'user_id':user['sub'],'mode':'production','kind':'booking',
         'status':{'$in':['created','closed','paid_verified','fulfilling','paid_pending_review','payment_mismatch_review']}}).sort('created_at',-1).to_list(50)
    available = set(await eligible_provider_ids(db,[r.get('booking',{}).get('provider_id') for r in records if r.get('booking',{}).get('provider_id')]))
    can_start = new_checkouts_enabled() and not await pending(db,user['sub'])
    return [{'order_id':r['_id'],'kind':'booking','amount_paise':r['amount_paise'],
             'label':r['booking']['service_title'],'has_session':bool(r.get('session')),
             'can_check':bool(r.get('session') or r['status'] in ('paid_verified','fulfilling','paid_pending_review','payment_mismatch_review')),
             'mode':'production','status':r['status'],
             'can_resume':bool(can_start and r.get('booking',{}).get('provider_id') in available and r['status']=='created' and r['expires_at']>now().isoformat())} for r in records]


async def gross_confirmed(db):
    # Not platform revenue, not settlement, not net of refunds. Include paid review.
    totals=await _collection(db).aggregate([{'$match':{'mode':'production','kind':'booking',
        'status':{'$in':['paid_verified','fulfilling','paid_pending_review','fulfilled']}}},
        {'$group':{'_id':None,'gross':{'$sum':'$amount_paise'},'count':{'$sum':1}}}]).to_list(1)
    review=await _collection(db).count_documents({'mode':'production','status':'paid_pending_review'})
    mismatch=await _collection(db).count_documents({'mode':'production','status':'payment_mismatch_review'})
    return {'gross_confirmed':(totals[0]['gross']/100 if totals else 0),
            'gross_confirmed_order_count':(totals[0]['count'] if totals else 0),
            'paid_review_count':review,'payment_mismatch_count':mismatch}
