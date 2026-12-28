"""Default-off public mobile registration candidate, separate from the private pilot.

Turnstile risk integration is default-off, and the independent production
health-only preflight remains closed. The MC adapter is reachable only after
all gates succeed. Tests inject transports; no migration or provisioning.
"""
from datetime import datetime,timedelta,timezone
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from email_validator import validate_email, EmailNotValidError
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from auth import get_password_hash
from phone_pilot import normalize_phone
import otp_login
import public_turnstile

RELEASE="approved-public-mobile-signup-v1"
SCHEMA="canonical-phone-binding-v1"
CONSENT="mobile-signup-sms-v1"
MARKERS="public_mobile_signup_release"
CHALLENGES="public_mobile_signup_challenges"
LIMITS="public_mobile_signup_limits"
BLOCKS="public_mobile_signup_phone_blocks"
TTL=300
MAX_TRIES=3
BEGIN_CAPS={"phone":2,"peer":5,"global":30}
VERIFY_CAPS={"phone":8,"peer":20,"global":100}
REQUIRED_FLAGS=("PUBLIC_MOBILE_SIGNUP_PROVIDER_APPROVED","PUBLIC_MOBILE_SIGNUP_ABUSE_APPROVED",
    "PUBLIC_MOBILE_SIGNUP_IDENTITY_MIGRATION_APPROVED","PUBLIC_MOBILE_SIGNUP_PRIVACY_APPROVED",
    "PUBLIC_MOBILE_SIGNUP_RECOVERY_APPROVED","PUBLIC_MOBILE_SIGNUP_DURABLE_DB_APPROVED")
HEADERS={"Cache-Control":"no-store, private","X-Robots-Tag":"noindex,nofollow"}
SEP="[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000-]*"

def now():return datetime.now(timezone.utc)

def bool_env(name):return os.getenv(name)=="1"

def limit_env():
    raw=os.getenv("PUBLIC_MOBILE_SIGNUP_SMS_CAP_TOTAL","0")
    if not re.fullmatch(r"[0-9]{1,4}",raw):return 0
    cap=int(raw)
    return cap if 0<cap<=1000 else 0

class MessageCentralSignupAdapter:
    """Use the existing audited provider transport only after release gates."""
    async def send(self,phone):
        return await otp_login.mc_begin(phone)
    async def verify(self,provider_id,code):
        return await otp_login.mc_confirm({"provider_id":provider_id},code)

def get_gateway():
    return MessageCentralSignupAdapter()

def get_abuse_and_recovery_adapter():
    # Real provider adapter only, with independent reviewed manual support.
    # No automated recovery or release transition is implied by this adapter.
    return public_turnstile.from_env()

def exact_index(indexes,name,keys,**required):
    spec=indexes.get(name,{})
    return spec.get("key")==keys and all(spec.get(k)==v for k,v in required.items())

async def durable_schema_ready(db,cap,key,epoch):
    # DB is selected by deployment, not caller; marker is provisioned only
    # after a reviewed migration and actual durable/transaction/restore test.
    expected=os.getenv("PUBLIC_MOBILE_SIGNUP_DB_NAME","")
    if not expected or db.name!=expected:return False
    record=await db[MARKERS].find_one({"_id":RELEASE})
    if not record or any(record.get(k)!=v for k,v in {
        "approved":True,"deployment":"production","schema_version":SCHEMA,
        "db_name":expected,"provider":"messagecentral","sms_cap_total":cap,
        "consent_version":CONSENT,"tombstone_policy_approved":True,"binding_key_fingerprint":hashlib.sha256(key).hexdigest(),"session_release_epoch":epoch}.items()):return False
    indexes=await db.users.index_information()
    phone_ok=exact_index(indexes,"public_unique_phone_canonical",[("phone_canonical",1)],unique=True,partialFilterExpression={"phone_canonical":{"$type":"string"}})
    email_ok=any(spec.get("key")==[("email",1)] and spec.get("unique") is True for spec in indexes.values())
    challenge_indexes=await db[CHALLENGES].index_information()
    limit_indexes=await db[LIMITS].index_information()
    return (phone_ok and email_ok and exact_index(challenge_indexes,"public_signup_challenge_ttl",[("expires_at",1)],expireAfterSeconds=0)
            and exact_index(challenge_indexes,"public_signup_unique_provider_ref",[("provider_ref_hash",1)],unique=True,partialFilterExpression={"provider_ref_hash":{"$type":"string"}})
            and exact_index(limit_indexes,"public_signup_limit_ttl",[("expires_at",1)],expireAfterSeconds=0))

async def context(db):
    try:
        if (os.getenv("ENDLESS_PATH_DEPLOYMENT")!="production" or bool_env("STAGING_MODE")
                or bool_env("OTP_PHONE_FIRST_PILOT") or bool_env("OTP_DIRECT_PHONE_PILOT")
                or not bool_env("PUBLIC_MOBILE_SIGNUP_ENABLED")
                or os.getenv("PUBLIC_MOBILE_SIGNUP_RELEASE")!=RELEASE
                or not all(bool_env(name) for name in REQUIRED_FLAGS)
                or os.getenv("OTP_MODE","off").lower()!="sms"
                or os.getenv("OTP_SMS_PROVIDER")!="messagecentral"
                or not os.getenv("MC_AUTH_TOKEN","").strip()
                or len(os.getenv("OTP_SIGNING_SECRET",""))<32):
            return None
        cap=limit_env();secret=os.getenv("PUBLIC_MOBILE_SIGNUP_HMAC_KEY","")
        epoch=os.getenv("PUBLIC_MOBILE_SIGNUP_SESSION_EPOCH","")
        if cap<=0 or len(secret)<32 or not re.fullmatch(r"[a-f0-9]{32,64}",epoch):return None
        risk=get_abuse_and_recovery_adapter()
        if risk is None or risk.ready() is not True:return None
        if not await durable_schema_ready(db,cap,secret.encode(),epoch):return None
        if isinstance(risk,public_turnstile.TurnstileRiskAdapter) and not await risk.bind(db,secret.encode(),epoch):return None
        return Signup(db,get_gateway(),risk,secret.encode(),cap,epoch)
    except Exception:return None

def unavailable():
    return JSONResponse({"available":False,"message":"Mobile registration is unavailable."},status_code=404,headers=HEADERS)

def ack(challenge):
    return {"challenge_id":challenge,"message":"If eligible, a verification code will arrive.", "expires_in":TTL}

def failed():
    return {"verified":False,"message":"Unable to verify or create this account."}

async def body(request,keys):
    try:
        length=int(request.headers.get("content-length","0"))
        if (not 0<length<=public_turnstile.BODY_MAX or request.headers.get("transfer-encoding")
                or request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json"):
            return {}
        raw=await request.body()
        if len(raw)!=length:return {}
        data=json.loads(raw)
        return data if isinstance(data,dict) and set(data)==set(keys) else {}
    except (ValueError,UnicodeDecodeError,TypeError):return {}

def valid_nonce(value):return isinstance(value,str) and bool(re.fullmatch(r"[a-f0-9]{64}",value))
def valid_risk_token(value):return isinstance(value,str) and 1<=len(value)<=public_turnstile.TOKEN_MAX

class Signup:
    def __init__(self,db,gateway,risk,key,cap,epoch):
        self.db=db;self.gateway=gateway;self.risk=risk;self.key=key;self.cap=cap;self.epoch=epoch
    def digest(self,label,*parts):
        return hmac.new(self.key,json.dumps([label,*parts],separators=(",",":")).encode(),hashlib.sha256).hexdigest()
    def begin_id(self,data,purpose):
        # Stable opaque ID for transport retries with the same high-entropy nonce.
        phone=normalize_phone(data.get("phone")) if isinstance(data.get("phone"),str) and len(data["phone"])<=40 else None
        nonce=data.get("client_nonce")
        if not phone or not valid_nonce(nonce):return secrets.token_urlsafe(32)
        return base64.urlsafe_b64encode(bytes.fromhex(self.digest("public-mobile-begin-id-v1",self.epoch,purpose,phone,nonce))).decode("ascii").rstrip("=")

    async def check_risk(self,request,token,action):
        try:return valid_risk_token(token) and await self.risk.check(request,token,action) is True
        except Exception:return False
    async def tick(self,key,maximum,expiry=None):
        fields={"count":0}
        if expiry is not None:fields["expires_at"]=expiry
        try:
            await self.db[LIMITS].update_one({"_id":key},{"$setOnInsert":fields},upsert=True)
        except DuplicateKeyError:pass
        result=await self.db[LIMITS].update_one({"_id":key,"count":{"$lt":maximum}},{"$inc":{"count":1}})
        return result.modified_count==1
    async def limit(self,action,phone_key,peer):
        stamp=now();day=stamp.strftime("%Y-%m-%d")
        expiry=(stamp+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
        caps=BEGIN_CAPS if action=="begin" else VERIFY_CAPS
        for dimension,value in (("phone",phone_key),("peer",peer),("global","global")):
            if not await self.tick(self.digest("rate",action,day,dimension,value),caps[dimension],expiry):
                return False
        return True
    async def available(self,phone,phone_key,email=None):
        # Any existing identity, all roles/activity states, has priority.
        # Explicit Unicode whitespace/hyphens, optional +91 and legacy numeric.
        pattern="^"+SEP+r"(?:\+"+SEP+"9"+SEP+"1"+SEP+r")?"+SEP.join(phone[3:])+SEP+"$"
        alternatives=[{"phone_canonical":phone},{"phone":{"$regex":pattern}},{"phone":int(phone[3:])}]
        if email:
            alternatives.append({"email":{"$regex":"^"+SEP+re.escape(email)+SEP+"$","$options":"i"}})
        if await self.db.users.find_one({"$or":alternatives},{"_id":1}):return False
        return not await self.db[BLOCKS].find_one({"_id":phone_key},{"_id":1})

    async def eligible_signin(self,phone,phone_key):
        # Match every equivalent contact to fail closed on ambiguous legacy
        # bindings, even if one of them is the intended customer.
        pattern="^"+SEP+r"(?:\+"+SEP+"9"+SEP+"1"+SEP+r")?"+SEP.join(phone[3:])+SEP+"$"
        matches=await self.db.users.find({"$or":[{"phone_canonical":phone},{"phone":{"$regex":pattern}},{"phone":int(phone[3:])}]},
             {"phone":1,"phone_canonical":1,"role":1,"is_active":1,"sms_verified":1,"auth_method":1,"public_mobile_signin_eligible":1,"public_mobile_auth_epoch":1}).limit(2).to_list(2)
        if len(matches)!=1 or await self.db[BLOCKS].find_one({"_id":phone_key},{"_id":1}):return None
        row=matches[0]
        if (row.get("phone")!=phone or row.get("phone_canonical")!=phone or row.get("role")!="customer"
                or row.get("is_active") is not True or row.get("sms_verified") is not True
                or not isinstance(row.get("public_mobile_auth_epoch"),str) or not re.fullmatch(r"[a-f0-9]{32}",row["public_mobile_auth_epoch"])
                or not (row.get("auth_method")=="public_mobile_signup_v1" or row.get("public_mobile_signin_eligible") is True)):
            return None
        # Fetch complete session fields only after exact owner binding proved.
        return await self.db.users.find_one({"_id":row["_id"],"phone":phone,"phone_canonical":phone,"role":"customer","is_active":True,"sms_verified":True,
             "public_mobile_auth_epoch":row["public_mobile_auth_epoch"],
             "$or":[{"auth_method":"public_mobile_signup_v1"},{"public_mobile_signin_eligible":True}]})

    def session_binding(self,user):
        return self.digest("public-mobile-session",str(user["_id"]),user["phone_canonical"],user["public_mobile_auth_epoch"],self.epoch)

    async def background_begin(self,data,challenge,peer,purpose="signup"):
        # Pre-response checked risk; verify all operational gates now before
        # any SMS and never retry an unknown send outcome.
        try:
            latest=await context(self.db)
            if not latest or latest.cap!=self.cap or latest.key!=self.key or latest.epoch!=self.epoch:return
            phone=normalize_phone(data["phone"]) if isinstance(data.get("phone"),str) and len(data["phone"])<=40 else None
            nonce=data.get("client_nonce")
            if not phone or not valid_nonce(nonce) or data.get("consent") is not True or data.get("consent_version")!=CONSENT:return
            phone_key=self.digest("phone",phone)
            # Atomically reserve the retry identity before any rate limit,
            # absolute budget or provider call; unknown outcomes never resend.
            if not await self.tick(self.digest("public-mobile-begin-reservation-v1",self.epoch,purpose,phone_key,nonce),1,now()+timedelta(days=1)):return
            if not await self.limit("begin",phone_key,peer):return
            identity=None
            if purpose=="signup":
                if not await self.available(phone,phone_key):return
            elif purpose=="signin":
                user=await self.eligible_signin(phone,phone_key)
                if not user:return
                identity=str(user["_id"])
            else:return
            # Constant non-expiring global budget across dates, restarts and
            # HMAC key rotation. Operator-approved cap must equal DB marker.
            if not await self.tick("public-mobile-signup-absolute-send-budget-v1",self.cap):return
            # Revalidate release after reservations; consume budget if closed.
            latest=await context(self.db)
            if not latest or latest.cap!=self.cap or latest.key!=self.key or latest.epoch!=self.epoch:return
            await self.db[CHALLENGES].insert_one({"_id":challenge,"phone_key":phone_key,
                "nonce_hash":self.digest("nonce",nonce),"status":"sending","attempts":0,"purpose":purpose,"account_id":identity,"release_epoch":self.epoch,
                "consent_version":CONSENT,"consent_at":now(),"expires_at":now()+timedelta(seconds=TTL)})
            try:
                provider_id,timeout=await self.gateway.send(phone)
                if not isinstance(provider_id,str) or not re.fullmatch(r"[0-9]{1,64}",provider_id) or type(timeout) is not int or not 0<timeout<=TTL:
                    raise ValueError("Invalid provider response")
            except Exception:
                await self.db[CHALLENGES].update_one({"_id":challenge,"status":"sending"},{"$set":{"status":"failed"}})
                return
            await self.db[CHALLENGES].update_one({"_id":challenge,"status":"sending"},
                {"$set":{"status":"sent","provider_id":provider_id,"provider_ref_hash":self.digest("provider-reference",provider_id),"expires_at":now()+timedelta(seconds=timeout)}})
        except Exception:
            logging.getLogger(__name__).warning("Public mobile signup background request did not complete")

    async def verify(self,data,request,login_session,purpose="signup"):
        phone=normalize_phone(data["phone"]) if isinstance(data.get("phone"),str) and len(data["phone"])<=40 else None
        nonce=data.get("client_nonce");ch=data.get("challenge_id");code=data.get("code")
        if (not phone or not valid_nonce(nonce) or not isinstance(ch,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",ch)
                or not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code) or purpose not in ("signup","signin")):
            return failed()
        name=email=None
        if purpose=="signup":
            name=data.get("full_name");email_raw=data.get("email")
            if (not isinstance(name,str) or not 1<=len(name.strip())<=100 or any(ord(c)<32 for c in name)
                    or not isinstance(email_raw,str) or len(email_raw)>254):return failed()
            try:email=validate_email(email_raw.strip().lower(),check_deliverability=False).normalized.lower()
            except (EmailNotValidError,ValueError,TypeError):return failed()
        try:
            if not await self.check_risk(request,data.get("risk_token"),purpose+"-verify"):return failed()
            phone_key=self.digest("phone",phone);peer=request.client.host if request.client else "unknown"
            if not await self.limit("verify",phone_key,peer):return failed()
            claim={"_id":ch,"phone_key":phone_key,"nonce_hash":self.digest("nonce",nonce),"status":"sent","purpose":purpose,"release_epoch":self.epoch,
                   "consent_version":CONSENT,"expires_at":{"$gt":now()},"attempts":{"$lt":MAX_TRIES}}
            # Only one concurrent verifier can contact provider for this
            # challenge. Crash in verifying fails closed until TTL.
            record=await self.db[CHALLENGES].find_one_and_update(claim,{"$set":{"status":"verifying"},"$inc":{"attempts":1}},return_document=ReturnDocument.AFTER)
            if not record:return failed()
            try:
                verified=await self.gateway.verify(record["provider_id"],code) is True
            except Exception:
                verified=False
            if not verified:
                await self.db[CHALLENGES].update_one({"_id":ch,"status":"verifying"},{"$set":{"status":"sent" if record["attempts"]<MAX_TRIES else "failed"}})
                return failed()
            result=await self.db[CHALLENGES].update_one({"_id":ch,"status":"verifying","expires_at":{"$gt":now()}},
                {"$set":{"status":"consumed"},"$unset":{"provider_id":""}})
            if result.modified_count!=1:return failed()
            latest=await context(self.db)
            if not latest or latest.cap!=self.cap or latest.key!=self.key or latest.epoch!=self.epoch:return failed()
            if purpose=="signin":
                existing=await self.eligible_signin(phone,phone_key)
                if not existing or str(existing["_id"])!=record.get("account_id"):return failed()
                data=await login_session(existing,otp_verified=True,public_mobile_binding=self.session_binding(existing))
                return {"verified":True,**data}
            if not await self.available(phone,phone_key,email):return failed()
            # Existing unique email and canonical phone constraints serialize
            # competing valid proofs. Recovery, deletion tombstone
            # transactionality and migration are release-gated separately.
            user={"full_name":name.strip(),"email":email,"email_verified":False,
                  "phone":phone,"phone_canonical":phone,"sms_verified":True,"role":"customer",
                  "is_active":True,"credits":5,"password":get_password_hash(secrets.token_urlsafe(32)),
                  "auth_method":"public_mobile_signup_v1","public_mobile_auth_epoch":secrets.token_hex(16),"created_at":now().isoformat(),
                  "signup_consent_version":CONSENT,"signup_consent_at":record["consent_at"].isoformat()}
            try:
                inserted=await self.db.users.insert_one(user)
            except DuplicateKeyError:return failed()
            user["_id"]=inserted.inserted_id
            # Existing JWT path, only after active account insert.
            data=await login_session(user,otp_verified=True,public_mobile_binding=self.session_binding(user))
            return {"verified":True,**data}
        except Exception:
            return failed()

async def valid_session(db,user,binding):
    try:
        if not isinstance(binding,str):return False
        service=await context(db)
        if not service:return False
        phone=user.get("phone_canonical")
        if not isinstance(phone,str) or normalize_phone(phone)!=phone:return False
        existing=await service.eligible_signin(phone,service.digest("phone",phone))
        return bool(existing and str(existing["_id"])==str(user["_id"])
                    and hmac.compare_digest(service.session_binding(existing),binding))
    except Exception:return False

def create_router(db_get,login_session):
    r=APIRouter()
    @r.get("/auth/mobile-signup/capability")
    async def capability():
        service=await context(db_get())
        data={"enabled":service is not None}
        if service and isinstance(service.risk,public_turnstile.TurnstileRiskAdapter):data["risk"]=service.risk.public_config()
        return JSONResponse(data,headers=HEADERS)

    def begin_handler(purpose):
        async def begin(request:Request,background_tasks:BackgroundTasks):
            service=await context(db_get())
            if not service:return unavailable()
            data=await body(request,{"phone","consent","consent_version","client_nonce","risk_token"})
            challenge=service.begin_id(data,purpose)
            # Actual send/eligibility work after generic response. Risk proof uses
            # a real reviewed adapter, absent in this candidate.
            if (data.get("consent") is True and data.get("consent_version")==CONSENT
                    and valid_nonce(data.get("client_nonce"))
                    and await service.check_risk(request,data.get("risk_token"),purpose+"-begin")):
                peer=request.client.host if request.client else "unknown"
                background_tasks.add_task(service.background_begin,data,challenge,peer,purpose)
            return JSONResponse(ack(challenge),status_code=202,headers=HEADERS)
        return begin
    def verify_handler(purpose):
        async def verify(request:Request):
            service=await context(db_get())
            if not service:return unavailable()
            keys={"phone","challenge_id","code","client_nonce","risk_token"}
            if purpose=="signup":keys|={"full_name","email"}
            data=await body(request,keys)
            return JSONResponse(await service.verify(data,request,login_session,purpose),headers=HEADERS)
        return verify
    for purpose in ("signup","signin"):
        r.add_api_route(f"/auth/mobile-{purpose}/begin",begin_handler(purpose),methods=["POST"],name=f"mobile-{purpose}-begin")
        r.add_api_route(f"/auth/mobile-{purpose}/verify",verify_handler(purpose),methods=["POST"],name=f"mobile-{purpose}-verify")
    return r
