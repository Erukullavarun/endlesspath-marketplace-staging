"""Opt-in foreground booking tracking. No background collection or external maps.
Latest point lives separately from durable booking records and expires via Mongo TTL.
"""
from datetime import datetime, timezone, timedelta
import math
import os
import provider_access
import cashfree_live
import secrets
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

ACTIVE_LIVE=("on_the_way","in_progress")
PIN_ACTIVE=("pending","accepted",*ACTIVE_LIVE)
PIN_PROVIDER_VISIBLE=("accepted",*ACTIVE_LIVE)
SESSION_MINUTES=30
POINT_SECONDS=45
MIN_SAMPLE_SECONDS=8
MAX_ACCURACY_M=5000

LOCATION_FIELDS={"provider_location":"", "customer_job_pin":"", "provider_live_location":"", "provider_live_session":"", "tracking_last_sample_at":"", "tracking_last_started_at":""}

def enabled():
    # GPS QA is opt-in only on protected preview; a single accidental flag in
    # production or unprotected preview cannot enable precise location.
    return (os.getenv("FOREGROUND_GPS_ENABLED")=="1" and
            os.getenv("ENDLESS_PATH_DEPLOYMENT")=="preview" and
            os.getenv("STAGING_MODE")=="1")

def require_enabled():
    if not enabled():raise HTTPException(403,"Precise foreground GPS is not enabled")

async def location_blocked(db,booking):
    ids=[str(booking.get("customer_id","")),str(booking.get("provider_id",""))]
    return (not await provider_access.active_approved(db,booking.get("provider_id")) or bool(await db.account_deletion_requests.find_one({"_id":{"$in":ids},"status":"requested"},{"_id":1})))

async def require_location_allowed(db,booking):
    if await location_blocked(db,booking):raise HTTPException(409,"Location sharing paused during partner or account review")

async def revoke_account(db,account_id):
    # Do not read coordinates. Revoke all related ephemeral tracking and durable legacy points.
    query={"$or":[{"customer_id":str(account_id)},{"provider_id":str(account_id)}]}
    # Only active bookings need an epoch fence against new/in-flight writes.
    # Preserve unchanged terminal financial/history rows unless old location
    # state actually needs erasure.
    await db.bookings.update_many({"$and":[query,{"status":{"$in":list(PIN_ACTIVE)}}]},{"$unset":LOCATION_FIELDS,"$inc":{"location_consent_epoch":1}})
    terminal={"$and":[query,{"status":{"$nin":list(PIN_ACTIVE)}},{"$or":[{key:{"$exists":True}} for key in LOCATION_FIELDS]}]}
    await db.bookings.update_many(terminal,{"$unset":{**LOCATION_FIELDS,"location_consent_epoch":""}})
    async for booking in db.bookings.find(query,{"_id":1}):
        await db.booking_tracking_points.delete_many({"booking_id":str(booking["_id"])})
        await db.booking_job_pins.delete_one({"_id":booking["_id"]})

async def ensure_tracking_indexes(db):
    # TTL removes only ephemeral GPS documents, never the booking or receipt.
    await db.booking_tracking_points.create_index('expires_at',expireAfterSeconds=0)
    await db.booking_job_pins.create_index('expires_at',expireAfterSeconds=0)

def now_utc(): return datetime.now(timezone.utc)
def stamp(dt): return dt.isoformat()
def parse_stamp(value):
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00")) if isinstance(value,str) else value
        if not isinstance(dt,datetime): return None
        if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError,TypeError,AttributeError): return None

def fresh(record,field='expires_at',now=None):
    expiration=parse_stamp(record.get(field)) if isinstance(record,dict) else None
    return expiration is not None and expiration > (now or now_utc())

class PinInput(BaseModel):
    latitude: float=Field(ge=-90,le=90)
    longitude: float=Field(ge=-180,le=180)
    accuracy_m: float=Field(ge=0,le=MAX_ACCURACY_M)
    consent: Literal[True]

class JobPinInput(PinInput):
    expected_provider_id: str=Field(min_length=1,max_length=128)

class LiveStart(BaseModel):
    consent: Literal[True]
    precision: Literal['precise']

class LivePoint(PinInput):
    session_id: str=Field(min_length=32,max_length=96)

class LiveStop(BaseModel):
    session_id: str=Field(min_length=32,max_length=96)

def point_fields(data,now,expiry):
    if not all(math.isfinite(v) for v in (data.latitude,data.longitude,data.accuracy_m)):
        raise HTTPException(422,'Invalid coordinates or device accuracy')
    return {'latitude':round(data.latitude,6),'longitude':round(data.longitude,6),
            'accuracy_m':round(data.accuracy_m,1),'updated_at':stamp(now),'expires_at':stamp(expiry)}

def create_router(get_db, current_user, document_id):
    router=APIRouter()
    def private(reply):
        reply.headers['Cache-Control']='no-store, private'
    def owner(user,role):
        if user['role']!=role: raise HTTPException(403,'Assigned booking access required')

    @router.put('/bookings/{booking_id}/job-pin')
    async def set_pin(booking_id:str,data:JobPinInput,response:Response,user:dict=Depends(current_user)):
        private(response);owner(user,'customer');require_enabled();db=get_db();bid=document_id(booking_id);now=now_utc()
        query={'_id':bid,'customer_id':user['sub'],'status':{'$in':list(PIN_ACTIVE)}}
        booking=await db.bookings.find_one(query)
        if not booking: raise HTTPException(404,'Active customer booking not found')
        if booking.get("provider_id") != data.expected_provider_id:
            raise HTTPException(409,"Assigned provider changed; refresh before consenting to share the pin")
        await require_location_allowed(db,booking)
        await provider_access.require_active_approved(db,data.expected_provider_id,customer_context=True)
        query.update({"provider_id":data.expected_provider_id,"assignment_version":booking.get("assignment_version",{"$exists":False}),"location_consent_epoch":booking.get("location_consent_epoch",{"$exists":False})})
        # Explicitly selected job pin, not continuous customer tracking; expires no later than 30 days.
        scheduled=parse_stamp(booking.get('scheduled_date')) or now
        expiry=min(max(scheduled+timedelta(days=1),now+timedelta(hours=1)),now+timedelta(days=30))
        pin=point_fields(data,now,expiry)
        await db.booking_job_pins.update_one({'_id':bid},{'$set':{**pin,'booking_id':str(bid),'customer_id':user['sub'],'provider_id':booking['provider_id'],'assignment_version':booking.get('assignment_version',0),'location_consent_epoch':booking.get('location_consent_epoch',0),'expires_at':expiry}},upsert=True)
        # A concurrent terminal transition must not make a pinned location visible.
        latest=await db.bookings.find_one(query)
        if not latest or await location_blocked(db,latest):
            await db.booking_job_pins.delete_one({'_id':bid,'updated_at':pin['updated_at']})
            raise HTTPException(404,'Active customer booking not found')
        return {'status':'saved','pin':pin}

    @router.delete('/bookings/{booking_id}/job-pin')
    async def delete_pin(booking_id:str,response:Response,user:dict=Depends(current_user)):
        private(response);owner(user,'customer');db=get_db()
        bid=document_id(booking_id)
        if not await db.bookings.find_one({'_id':bid,'customer_id':user['sub']}):raise HTTPException(404,'Customer booking not found')
        await db.booking_job_pins.delete_one({'_id':bid,'customer_id':user['sub']})
        return {'status':'removed'}

    @router.post('/bookings/{booking_id}/live-location/start')
    async def start(booking_id:str,data:LiveStart,response:Response,user:dict=Depends(current_user)):
        private(response);owner(user,'provider');require_enabled();db=get_db();bid=document_id(booking_id);now=now_utc()
        await provider_access.require_active_approved(db,user['sub'])
        session_id=secrets.token_urlsafe(32);expiry=now+timedelta(minutes=SESSION_MINUTES)
        session={'id':session_id,'expires_at':stamp(expiry),'started_at':stamp(now),'last_sent':None}
        assigned={'_id':bid,'provider_id':user['sub'],'status':{'$in':list(ACTIVE_LIVE)}}
        booking=await db.bookings.find_one(assigned)
        if not booking:raise HTTPException(404,'Active assigned booking not found')
        await require_location_allowed(db,booking)
        assigned["location_consent_epoch"]=booking.get("location_consent_epoch",{"$exists":False})
        assigned["provider_work_epoch"]=booking.get("provider_work_epoch",{"$exists":False})
        # Also rate-limit session starts across manual stop/restart cycles.
        result=await db.bookings.update_one({**assigned,'$or':[{'tracking_last_started_at':None},{'tracking_last_started_at':{'$lte':stamp(now-timedelta(seconds=MIN_SAMPLE_SECONDS))}}]}, {'$set':{'provider_live_session':session,'tracking_last_started_at':stamp(now)},'$unset':{'provider_location':''}})
        if not result.matched_count:
            if await db.bookings.find_one(assigned):raise HTTPException(429,'Wait briefly before restarting live sharing')
            raise HTTPException(404,'Active assigned booking not found')
        live=await db.bookings.find_one({**assigned,"provider_live_session.id":session_id})
        if not live or await location_blocked(db,live):
            await db.bookings.update_one({"_id":bid,"provider_live_session.id":session_id},{"$unset":{"provider_live_session":""}})
            raise HTTPException(409,"Location sharing no longer available")
        # Old sessions' points never appear under the new session; expiry TTL cleans abandoned rows.
        return {'status':'started','session_id':session_id,'expires_at':session['expires_at'],'min_interval_seconds':MIN_SAMPLE_SECONDS,'freshness_seconds':POINT_SECONDS}

    @router.put('/bookings/{booking_id}/live-location')
    async def update(booking_id:str,data:LivePoint,response:Response,user:dict=Depends(current_user)):
        private(response);owner(user,'provider');require_enabled();db=get_db();bid=document_id(booking_id);now=now_utc();now_s=stamp(now)
        await provider_access.require_active_approved(db,user['sub'])
        session_query={'_id':bid,'provider_id':user['sub'],'status':{'$in':list(ACTIVE_LIVE)},'provider_live_session.id':data.session_id,'provider_live_session.expires_at':{'$gt':now_s}}
        booking=await db.bookings.find_one(session_query)
        if not booking:raise HTTPException(404,'Active tracking session unavailable')
        await require_location_allowed(db,booking)
        expiry=min(now+timedelta(seconds=POINT_SECONDS),parse_stamp(booking['provider_live_session']['expires_at']))
        point=point_fields(data,now,expiry)
        # Atomic throttle and session/status check. Session-keyed point prevents old callbacks overwriting a new session.
        session_query["provider_work_epoch"]=booking.get("provider_work_epoch",{"$exists":False})
        throttle={**session_query,'$or':[{'tracking_last_sample_at':None},{'tracking_last_sample_at':{'$lte':stamp(now-timedelta(seconds=MIN_SAMPLE_SECONDS))}}]}
        changed=await db.bookings.update_one(throttle,{'$set':{'provider_live_session.last_sent':now_s,'tracking_last_sample_at':now_s}})
        if not changed.matched_count:
            if await db.bookings.find_one(session_query):raise HTTPException(429,'Location updates are too frequent')
            raise HTTPException(404,'Active tracking session unavailable')
        # Only latest point for a session. TTL uses real BSON datetime. It is never added to booking history.
        # Ignore callbacks superseded by a newer same-session update (e.g. out-of-order DB writes).
        current=await db.booking_tracking_points.find_one({'_id':data.session_id})
        payload={**point,'booking_id':str(bid),'provider_id':user['sub'],'expires_at':expiry}
        if current and current.get('updated_at','')>now_s:return {'status':'shared'}
        if current:
            await db.booking_tracking_points.update_one({'_id':data.session_id,'updated_at':{'$lte':now_s}},{'$set':payload})
        else:
            try:await db.booking_tracking_points.insert_one({'_id':data.session_id,**payload})
            except Exception as exc:
                from pymongo.errors import DuplicateKeyError
                if not isinstance(exc,DuplicateKeyError):raise
                await db.booking_tracking_points.update_one({'_id':data.session_id,'updated_at':{'$lte':now_s}},{'$set':payload})
        # If the job terminated or the session was revoked during a write, erase the point immediately.
        latest=await db.bookings.find_one(session_query)
        if not latest or await location_blocked(db,latest):
            await db.booking_tracking_points.delete_one({'_id':data.session_id})
            raise HTTPException(404,'Active tracking session unavailable')
        return {'status':'shared'}

    @router.delete('/bookings/{booking_id}/live-location')
    async def stop(booking_id:str,data:LiveStop,response:Response,user:dict=Depends(current_user)):
        private(response);owner(user,'provider');db=get_db();bid=document_id(booking_id)
        # A stale stop from a previous tab cannot stop a newer session. Idempotent on own booking.
        if not await db.bookings.find_one({'_id':bid,'provider_id':user['sub']}):raise HTTPException(404,'Assigned booking not found')
        await db.bookings.update_one({'_id':bid,'provider_id':user['sub'],'provider_live_session.id':data.session_id},{'$unset':{'provider_live_session':''}})
        await db.booking_tracking_points.delete_one({'_id':data.session_id,'booking_id':str(bid),'provider_id':user['sub']})
        return {'status':'stopped'}
    return router

async def tracking_view(db,booking,role):
    """Only attach tracking to role-scoped customer/provider response, never admin/export.
    Re-read status to reduce serving a stale snapshot after completion/revocation.
    """
    if role not in ('customer','provider'):return {}
    if cashfree_live.production_context():
        return {"location_sharing_blocked":True,"foreground_tracking_allowed":False,"provider_location":None,"customer_job_pin":None,"provider_live_location":None}
    now=now_utc();view={};owner_key='customer_id' if role=='customer' else 'provider_id'
    owned={'_id':booking['_id'],owner_key:booking[owner_key]}
    current=await db.bookings.find_one(owned)
    if not current:return {"location_sharing_blocked":True,"foreground_tracking_allowed":False,"provider_location":None}
    if await location_blocked(db,current):
        return {"location_sharing_blocked":True,"foreground_tracking_allowed":False,"provider_location":None}
    view["foreground_tracking_allowed"]=enabled()
    status=current.get("status")
    approximate=current.get("provider_location")
    sent=parse_stamp(approximate.get("updated_at")) if isinstance(approximate,dict) else None
    if status in ACTIVE_LIVE and sent and now-timedelta(minutes=15)<=sent<=now:
        view["provider_location"]=approximate
    if not enabled():return view
    provider_approved=await provider_access.active_approved(db,current["provider_id"])
    if (role=='customer' and status in PIN_ACTIVE) or (role=='provider' and status in PIN_PROVIDER_VISIBLE and provider_approved):
        pin=await db.booking_job_pins.find_one({'_id':current['_id'],owner_key:current[owner_key],'provider_id':current['provider_id'],'assignment_version':current.get('assignment_version',0),'location_consent_epoch':current.get('location_consent_epoch',0),'expires_at':{'$gt':now}})
        authoritative=await db.bookings.find_one({**owned,"provider_id":current["provider_id"],"assignment_version":current.get("assignment_version",{"$exists":False}),"location_consent_epoch":current.get("location_consent_epoch",{"$exists":False}),"status":status})
        if pin and fresh(pin,now=now) and authoritative and not await location_blocked(db,authoritative):
            view['customer_job_pin']={k:pin[k] for k in ('latitude','longitude','accuracy_m','updated_at') if k in pin}
    session=current.get('provider_live_session')
    if status in ACTIVE_LIVE and fresh(session,now=now) and provider_approved:
        point=await db.booking_tracking_points.find_one({'_id':session['id'],'booking_id':str(current['_id']),'provider_id':current['provider_id'],'expires_at':{'$gt':now}})
        authoritative=await db.bookings.find_one({**owned,'status':{'$in':list(ACTIVE_LIVE)},'provider_live_session.id':session['id'],'provider_live_session.expires_at':{'$gt':stamp(now_utc())}})
        if point and fresh(point,now=now) and authoritative and not await location_blocked(db,authoritative):
            view['provider_live_location']={k:point[k] for k in ('latitude','longitude','accuracy_m','updated_at') if k in point}
    return view
