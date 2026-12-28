"""Private, default-off Android data-message registration and durable outbox.

No credential discovery, provider calls, worker or delivery is enabled by import.
The application deliberately installs no transport. An independently approved
sender/handoff can use the explicit adapter after real device verification.
"""
import base64
import asyncio
import hashlib
import json
import os
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from uuid import UUID
from bson import ObjectId
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends, HTTPException, Request, Response
from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument
import account_deletion
import booking_notifications
import otp_login
import phone_pilot
import provider_access
from auth import decode_token

LEASE_HOURS=24
EVENT_MAX_AGE=timedelta(minutes=10)
OUTBOX_RETENTION=timedelta(hours=24)
MAX_DEVICES_PER_CYCLE=100
MAX_BOOKINGS_PER_DEVICE=100
MAX_EVENTS_PER_DEVICE=50
MAX_SENDS_PER_CYCLE=100
TOKEN_PATTERN=re.compile(r"[A-Za-z0-9:_-]{32,4096}")
BINDING_PATTERN=re.compile(r"[A-Za-z0-9_-]{32}")
EVENT_KINDS={"order_assigned","booking_status","booking_assignment","cash_record","booking_payment"}

@dataclass(frozen=True,repr=False)
class Config:
    key:bytes

def now():return datetime.now(timezone.utc)
def dt(value):
    try:
        if isinstance(value,str):value=datetime.fromisoformat(value.replace("Z","+00:00"))
        if isinstance(value,datetime):
            return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError,OverflowError):pass
    return None

def digest(*parts):return hashlib.sha256("\0".join(str(v) for v in parts).encode()).hexdigest()

def registration_config():
    # Explicit future private-preview approval only. Never production or real
    # public onboarding; encryption key cannot be derived from unrelated secrets.
    if os.getenv("ENDLESSPATH_PUSH_REGISTRATION_ENABLED")!="1" or os.getenv("ENDLESSPATH_PUSH_QA_APPROVED")!="1" or os.getenv("ENDLESS_PATH_DEPLOYMENT")!="preview" or os.getenv("STAGING_MODE")!="1":return None
    value=os.getenv("ENDLESSPATH_PUSH_TOKEN_KEY","")
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}=?",value):return None
        key=base64.urlsafe_b64decode(value.rstrip("=")+"=")
        if len(key)!=32:return None
        return Config(key)
    except (TypeError,ValueError):return None

def seal(cfg,token,ident,binding):
    nonce=secrets.token_bytes(12)
    return base64.urlsafe_b64encode(nonce+AESGCM(cfg.key).encrypt(nonce,token.encode(),(ident+":"+binding).encode())).decode()

def unseal(cfg,row):
    raw=base64.urlsafe_b64decode(row["token_ciphertext"])
    token=AESGCM(cfg.key).decrypt(raw[:12],raw[12:],(row["_id"]+":"+row["binding_id"]).encode()).decode()
    if not TOKEN_PATTERN.fullmatch(token):raise ValueError("Invalid registration")
    return token

def installation(value):
    try:return isinstance(value,str) and str(UUID(value))==value and UUID(value).version==4
    except (ValueError,TypeError,AttributeError):return False

def session(request,user):
    raw=request.headers.get("authorization","")
    if not raw.startswith("Bearer ") or len(raw)>16384:raise HTTPException(401,"Sign in required")
    token=raw[7:];claim=decode_token(token)
    if claim.get("sub")!=user["sub"]:raise HTTPException(401,"Sign in required")
    if "public_mobile_binding" in claim:raise HTTPException(403,"Push registration unavailable")
    exp=claim.get("exp")
    try:
        if type(exp) is not int:raise ValueError()
        expiry=datetime.fromtimestamp(exp,timezone.utc)
        if expiry<=now():raise ValueError()
    except (ValueError,TypeError,OverflowError,OSError):raise HTTPException(401,"Sign in required") from None
    return {"session_digest":digest("push-session",token),"session_expires_at":expiry,
        "otp_verified":claim.get("otp_verified") is True,"phone_binding":claim.get("phone_pilot_binding")}

async def body(request,fields):
    # Avoid FastAPI validation errors which might echo the opaque FCM token.
    try:
        if request.headers.get("transfer-encoding") or request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json":raise ValueError()
        length=int(request.headers.get("content-length","0"))
        if not 0<length<=8192:raise ValueError()
        raw=await request.body()
        if len(raw)!=length:raise ValueError()
        data=json.loads(raw)
        if not isinstance(data,dict) or set(data)!=set(fields):raise ValueError()
        return data
    except (ValueError,TypeError,UnicodeDecodeError):raise HTTPException(400,"Invalid push registration request") from None

async def revoked(db,uid,sid):
    return bool(await db.push_revoked_sessions.find_one({"_id":digest(uid,sid)},{"_id":1}))

async def eligibility(db,uid,role,auth_state):
    if role not in ("customer","provider") or not isinstance(uid,str) or not ObjectId.is_valid(uid):return None
    sid=auth_state.get("session_digest")
    if not isinstance(sid,str) or not re.fullmatch(r"[a-f0-9]{64}",sid):return None
    user=await db.users.find_one({"_id":ObjectId(uid),"role":role,"is_active":True})
    if not user or user.get("auth_method")=="public_mobile_signup_v1" or user.get("public_mobile_signin_eligible") is True or user.get("public_mobile_auth_epoch") is not None or (otp_login.required_for(user) and auth_state.get("otp_verified") is not True):return None
    binding=auth_state.get("phone_binding")
    if binding is not None and not await phone_pilot.valid_session(db,user,binding):return None
    deletion=await db.account_deletion_requests.find_one({"_id":uid},{"status":1,"requested_at":1})
    if deletion and deletion.get("status")=="requested":return None
    transition=None
    if role=="provider":
        if not await provider_access.active_approved(db,uid):return None
        profile=await db.provider_profiles.find_one({"user_id":uid,"status":"approved"},{"status_transition_at":1})
        if not profile:return None
        transition=profile.get("status_transition_at")
    if await revoked(db,uid,auth_state["session_digest"]):return None
    return {"deletion_marker":(deletion or {}).get("requested_at"),"approval_marker":transition}

async def current_device(db,row):
    if not row or row.get("active") is not True or not dt(row.get("expires_at")) or dt(row["expires_at"])<=now() or not dt(row.get("registered_at")):return False
    if not isinstance(row.get("binding_id"),str) or not BINDING_PATTERN.fullmatch(row["binding_id"]):return False
    scope=await eligibility(db,row.get("user_id"),row.get("role"),row)
    return bool(scope is not None and scope.get("deletion_marker")==row.get("deletion_marker") and scope.get("approval_marker")==row.get("approval_marker"))

async def deactivate(db,selector):
    await db.push_devices.update_many(selector,{"$set":{"active":False,"revoked_at":now()},"$unset":{"token_ciphertext":"","token_hash":"","active_owner":""}})

async def consume_rate(db,uid):
    stamp=now();bucket=int(stamp.timestamp())//600
    key=digest("push-register",uid,bucket)
    changes={"$inc":{"count":1},"$setOnInsert":{"user_id":uid,"expires_at":datetime.fromtimestamp((bucket+1)*600+60,timezone.utc)}}
    try:row=await db.push_rate_limits.find_one_and_update({"_id":key},changes,upsert=True,return_document=ReturnDocument.AFTER)
    except DuplicateKeyError:row=await db.push_rate_limits.find_one_and_update({"_id":key},changes,return_document=ReturnDocument.AFTER)
    if not row or row.get("count",99)>8:raise HTTPException(429,"Too many push registration attempts; try later")

async def register(db,cfg,user,auth_state,data):
    uid=user["sub"];role=user["role"]
    if not cfg or role not in ("customer","provider"):raise HTTPException(403,"Push registration unavailable")
    if data.get("platform")!="android" or data.get("consent") is not True or not installation(data.get("installation_id")) or not isinstance(data.get("token"),str) or not TOKEN_PATTERN.fullmatch(data["token"]):raise HTTPException(400,"Invalid push registration request")
    stamp=now();scope=await eligibility(db,uid,role,auth_state)
    if scope is None:raise HTTPException(403,"Push registration unavailable")
    await ensure_indexes(db)
    await consume_rate(db,uid)
    ident=digest("installation",data["installation_id"]);owner=digest("owner",uid,role)
    # One active installation per account. Existing expired rows do not block
    # explicit opt-in on a new installation while the TTL monitor catches up.
    await deactivate(db,{"active_owner":owner,"expires_at":{"$lte":stamp}})
    old=await db.push_devices.find_one({"_id":ident})
    if old and old.get("active") and dt(old.get("expires_at")) and dt(old["expires_at"])>stamp:
        if old.get("user_id")!=uid or old.get("role")!=role:raise HTTPException(409,"Revoke the previous registration before switching accounts")
        if old.get("session_digest")!=auth_state["session_digest"] or not await current_device(db,old):
            # Explicit fresh opt-in with a new login rotates binding; old data messages cannot render in native.
            same=False
        else:same=True
    else:same=False
    binding=old["binding_id"] if same else secrets.token_urlsafe(24)
    registered=old["registered_at"] if same else stamp
    expires=min(auth_state["session_expires_at"],stamp+timedelta(hours=LEASE_HOURS))
    # Compare previous state so parallel registrations cannot overwrite another
    # owner's installation. Token and active-owner unique sparse indexes fence races.
    selector={"_id":ident}
    if old:
        selector.update({"binding_id":old.get("binding_id"),"active":old.get("active"),"user_id":old.get("user_id"),"session_digest":old.get("session_digest")})
    row={"user_id":uid,"role":role,"active_owner":owner,"active":True,"binding_id":binding,
         "registered_at":registered,"expires_at":expires,"token_hash":digest("fcm-token",data["token"]),
         "token_ciphertext":seal(cfg,data["token"],ident,binding),"platform":"android",
         "session_digest":auth_state["session_digest"],"otp_verified":auth_state["otp_verified"],"phone_binding":auth_state["phone_binding"],**scope}
    try:
        if old:
            result=await db.push_devices.update_one(selector,{"$set":row,"$unset":{"revoked_at":""}})
            if not result.matched_count:raise HTTPException(409,"Push registration changed; retry")
        else:await db.push_devices.insert_one({"_id":ident,**row})
    except DuplicateKeyError:raise HTTPException(409,"An active push registration already exists; revoke it first") from None
    if not await current_device(db,{"_id":ident,**row}):
        await deactivate(db,{"_id":ident,"binding_id":binding,"session_digest":auth_state["session_digest"]})
        raise HTTPException(403,"Push registration unavailable")
    return {"registered":True,"binding_id":binding,"expires_at":expires.isoformat(),"delivery_enabled":False}

async def revoke_device(db,user,auth_state,ident):
    if user["role"] not in ("customer","provider"):raise HTTPException(403,"Push registration unavailable")
    if not installation(ident):raise HTTPException(400,"Invalid push registration request")
    await deactivate(db,{"_id":digest("installation",ident),"user_id":user["sub"],"role":user["role"],"session_digest":auth_state["session_digest"]})
    return {"revoked":True}

async def revoke_session(db,user,auth_state):
    if user["role"] not in ("customer","provider"):raise HTTPException(403,"Push registration unavailable")
    uid=user["sub"];sid=auth_state["session_digest"]
    try:await db.push_revoked_sessions.update_one({"_id":digest(uid,sid)},{"$setOnInsert":{"user_id":uid,"expires_at":auth_state["session_expires_at"]}},upsert=True)
    except DuplicateKeyError:pass
    await deactivate(db,{"user_id":uid,"role":user["role"],"session_digest":sid})
    return {"revoked":True}

async def ensure_indexes(db):
    await db.push_devices.create_index("token_hash",unique=True,sparse=True)
    await db.push_devices.create_index("active_owner",unique=True,sparse=True)
    await db.push_devices.create_index("expires_at",expireAfterSeconds=0)
    await db.push_revoked_sessions.create_index("expires_at",expireAfterSeconds=0)
    await db.push_rate_limits.create_index("expires_at",expireAfterSeconds=0)
    await db.push_outbox.create_index("expires_at",expireAfterSeconds=0)
    await db.push_outbox.create_index([("state",1),("event_at",1)])

def install(router,db_getter,auth):
    @router.get("/push/config")
    async def push_config(request:Request,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        eligible=registration_config() is not None and user["role"] in ("customer","provider") and await eligibility(db_getter(),user["sub"],user["role"],session(request,user)) is not None
        return {"registration_enabled":eligible,"delivery_enabled":False}
    @router.post("/push/devices/register")
    async def push_register(request:Request,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        cfg=registration_config()
        if cfg is None:raise HTTPException(403,"Push registration unavailable")
        return await register(db_getter(),cfg,user,session(request,user),await body(request,("installation_id","token","platform","consent")))
    @router.post("/push/devices/revoke")
    async def push_revoke(request:Request,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await revoke_device(db_getter(),user,session(request,user),(await body(request,("installation_id",)))["installation_id"])
    @router.post("/push/devices/revoke-session")
    async def push_revoke_session(request:Request,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await revoke_session(db_getter(),user,session(request,user))

async def enqueue_for_device(db,device):
    if not await current_device(db,device):return 0
    stamp=now();cutoff=max(dt(device["registered_at"]),stamp-EVENT_MAX_AGE)
    since=cutoff.isoformat()
    field="customer_id" if device["role"]=="customer" else "provider_id"
    query={field:device["user_id"],"$or":[{"created_at":{"$gte":since}},{"timeline.at":{"$gte":since}},{"assignment_audit.at":{"$gte":since}},
        {"cash_provider_report.at":{"$gte":since}},{"cash_customer_acknowledgement.at":{"$gte":since}},{"cash_admin_reconciliation.at":{"$gte":since}}]}
    fields={k:1 for k in ("_id","customer_id","provider_id","created_at","timeline","assignment_version","assignment_audit","dispatch_preference",
         "status","payment_mode","payment_status","payment_order_id","cash_expected_amount_paise","cash_provider_report","cash_customer_acknowledgement","cash_admin_reconciliation")}
    bookings=await db.bookings.find(query,fields).sort("created_at",-1).to_list(MAX_BOOKINGS_PER_DEVICE)
    identity={"sub":device["user_id"],"role":device["role"]};events=[]
    for booking in bookings:
        for event in booking_notifications.events_for(identity,booking,cutoff):
            point=dt(event["at"])
            if event["kind"] in EVENT_KINDS and point and cutoff<point<=stamp:
                events.append((booking["_id"],event,point))
    events.sort(key=lambda e:(e[2],e[1]["id"]),reverse=True)
    count=0
    for booking_id,event,point in reversed(events[:MAX_EVENTS_PER_DEVICE]):
        ident=digest("push-event",device["_id"],device["binding_id"],event["id"])
        record={"user_id":device["user_id"],"role":device["role"],"device_id":device["_id"],
            "binding_id":device["binding_id"],"booking_id":booking_id,"event_id":event["id"],"event_at":point,
            "state":"pending","expires_at":point+OUTBOX_RETENTION}
        try:res=await db.push_outbox.update_one({"_id":ident},{"$setOnInsert":record},upsert=True)
        except DuplicateKeyError:continue
        count+=bool(res.upserted_id)
    return count

async def event_current(db,row,device):
    if not await current_device(db,device):return False
    if device.get("binding_id")!=row["binding_id"] or device.get("user_id")!=row["user_id"] or device.get("role")!=row["role"]:return False
    point=dt(row["event_at"]);stamp=now()
    if not point or not stamp-EVENT_MAX_AGE<point<=stamp or point<=dt(device["registered_at"]):return False
    booking=await db.bookings.find_one({"_id":row["booking_id"]})
    if not booking:return False
    events=booking_notifications.events_for({"sub":row["user_id"],"role":row["role"]},booking,stamp-EVENT_MAX_AGE)
    return any(e["id"]==row["event_id"] and e["kind"] in EVENT_KINDS for e in events)

async def finish(db,ident,state):
    await db.push_outbox.update_one({"_id":ident,"state":"attempting"},{"$set":{"state":state,"finished_at":now()}})

async def attempt(db,cfg,row,transport):
    # No retries after uncertain transport outcome; native binding/dedupe is
    # still required because an in-flight provider call cannot be recalled.
    claimed=await db.push_outbox.update_one({"_id":row["_id"],"state":"pending"},{"$set":{"state":"attempting","attempted_at":now()}})
    if not claimed.modified_count:return False
    try:
        device=await db.push_devices.find_one({"_id":row["device_id"],"binding_id":row["binding_id"],"active":True})
        if not device or not await event_current(db,row,device) or registration_config()!=cfg:
            await finish(db,row["_id"],"discarded");return False
        token=unseal(cfg,device)
        payload={"kind":"booking_update","destination":"bookings","binding_id":device["binding_id"],"notification_id":row["_id"]}
        # Final read after decrypt; no provider call if revoked/reassigned.
        latest=await db.push_devices.find_one({"_id":row["device_id"],"binding_id":row["binding_id"],"active":True})
        if not latest or latest.get("token_hash")!=device.get("token_hash") or not await event_current(db,row,latest) or registration_config()!=cfg:
            await finish(db,row["_id"],"discarded");return False
        outcome=await transport.send(token,payload)
        if outcome=="unregistered":
            await deactivate(db,{"_id":device["_id"],"binding_id":device["binding_id"],"token_hash":device["token_hash"]})
        state=outcome if outcome in ("provider_accepted","mock_accepted","unregistered","not_sent") else "uncertain"
        await finish(db,row["_id"],state)
        return state in ("provider_accepted","mock_accepted")
    except Exception:
        # Exception may mean provider accepted before network interruption; do
        # not replay or log token/response/credential. Durable attempt is terminal.
        await finish(db,row["_id"],"uncertain");return False

async def run_cycle(db,transport=None,after=None):
    """Explicit injectable runner. No transport is installed by application.
    A future dedicated scheduler should repeat every ~5 s, passing next cursor.
    """
    cfg=registration_config()
    if cfg is None or transport is None or (isinstance(transport,FCMHTTPTransport) and not transport.approved()):
        return {"enabled":False,"next_cursor":None,"queued":0,"accepted":0}
    query={"active":True,"expires_at":{"$gt":now()}}
    if after is not None:query["_id"]={"$gt":after}
    devices=await db.push_devices.find(query).sort("_id",1).to_list(MAX_DEVICES_PER_CYCLE)
    queued=0
    for device in devices:
        if await current_device(db,device):queued+=await enqueue_for_device(db,device)
        else:await deactivate(db,{"_id":device["_id"],"binding_id":device.get("binding_id"),"session_digest":device.get("session_digest")})
    # Old pending events are marked discarded, and interrupted attempts are not retried.
    await db.push_outbox.update_many({"state":"pending","event_at":{"$lte":now()-EVENT_MAX_AGE}},{"$set":{"state":"discarded","finished_at":now()}})
    await db.push_outbox.update_many({"state":"attempting","attempted_at":{"$lte":now()-timedelta(minutes=2)}},{"$set":{"state":"uncertain","finished_at":now()}})
    rows=await db.push_outbox.find({"state":"pending"}).sort("event_at",1).to_list(MAX_SENDS_PER_CYCLE)
    accepted=0
    for row in rows:accepted+=bool(await attempt(db,cfg,row,transport))
    return {"enabled":True,"next_cursor":devices[-1]["_id"] if len(devices)==MAX_DEVICES_PER_CYCLE else None,"queued":queued,"accepted":accepted}

class FCMHTTPTransport:
    """FCM v1 data-only adapter. Token supplier/HTTP client must be explicitly
    injected after separate project, authorization, and native approval.
    No credential store or google service account is discovered by this module.
    """
    def __init__(self,project,credential_supplier,http_client):
        if not isinstance(project,str) or not re.fullmatch(r"[a-z][a-z0-9-]{4,29}",project):raise ValueError("Invalid push project")
        self.project=project;self.supplier=credential_supplier;self.http=http_client
    def approved(self):
        return (registration_config() is not None and os.getenv("ENDLESSPATH_PUSH_FCM_APPROVED")=="1" and
                os.getenv("ENDLESSPATH_PUSH_FCM_PROJECT")==self.project)
    async def send(self,token,data):
        if not self.approved():return "not_sent"
        if not isinstance(token,str) or not TOKEN_PATTERN.fullmatch(token) or not isinstance(data,dict) or set(data)!={"kind","destination","binding_id","notification_id"} or data["kind"]!="booking_update" or data["destination"]!="bookings" or not isinstance(data["binding_id"],str) or not BINDING_PATTERN.fullmatch(data["binding_id"]) or not isinstance(data["notification_id"],str) or not re.fullmatch(r"[a-f0-9]{64}",data["notification_id"]):return "not_sent"
        # A vetted supplier returns a short-lived FCM-scoped OAuth access token.
        # Caller must never log it or provider response. Only fixed HTTPS origin.
        access=await self.supplier()
        if not isinstance(access,str) or not 20<=len(access)<=4096 or any(c.isspace() for c in access) or not self.approved():return "not_sent"
        response=await self.http.post("https://fcm.googleapis.com/v1/projects/"+self.project+"/messages:send",
            json={"message":{"token":token,"data":data,"android":{"priority":"high","ttl":"60s"}}},
            headers={"Authorization":"Bearer "+access},timeout=10.0,follow_redirects=False)
        # Provider acceptance is not proof of device receipt.
        if response.status_code==200:
            try:
                result=response.json()
                if isinstance(result,dict) and isinstance(result.get("name"),str) and result["name"].startswith("projects/"+self.project+"/messages/"):return "provider_accepted"
            except (ValueError,TypeError):pass
        if response.status_code==404:
            try:
                details=response.json().get("error",{}).get("details",[])
                if any(isinstance(x,dict) and x.get("errorCode")=="UNREGISTERED" and x.get("@type")=="type.googleapis.com/google.firebase.fcm.v1.FcmError" for x in details):return "unregistered"
            except (ValueError,TypeError,AttributeError):pass
        return "uncertain"

async def enqueue_on_booking(db,booking_id):
    """Best-effort post-commit hook; never change the committed business result.
    Periodic run_cycle scans committed events again if this hook is unavailable.
    """
    if registration_config() is None:return
    try:
        ident=ObjectId(booking_id) if isinstance(booking_id,str) and ObjectId.is_valid(booking_id) else booking_id
        b=await db.bookings.find_one({"_id":ident},{"customer_id":1,"provider_id":1})
        if not b:return
        owners=[v for v in (b.get("customer_id"),b.get("provider_id")) if isinstance(v,str)]
        if not owners:return
        for device in await db.push_devices.find({"user_id":{"$in":owners},"active":True,"expires_at":{"$gt":now()}}).to_list(2):
            await enqueue_for_device(db,device)
    except Exception:
        # No identifiers, tokens, provider records or payload logged; committed
        # booking remains successful, the bounded source scan can reconcile.
        return

async def revoke_account(db,uid):
    try:await deactivate(db,{"user_id":uid,"active":True})
    except Exception:pass  # current deletion/approval marker still denies sends

async def run_loop(db,transport,stop_event):
    """Future independently provisioned worker; never scheduled automatically.
    A durable outbox is not an always-on service on a sleeping free instance.
    """
    cursor=None
    while not stop_event.is_set():
        try:
            outcome=await run_cycle(db,transport,cursor)
            if not outcome["enabled"]:return
            cursor=outcome["next_cursor"]
        except Exception:
            # Resume bounded catch-up without logging payloads or credential errors.
            cursor=None
        try:await asyncio.wait_for(stop_event.wait(),timeout=5)
        except asyncio.TimeoutError:pass
