"""Default-off passwordless PHONE PILOT on protected staging only; never production.
No account lookups or SMS provider calls in pre-response path; same opaque response for all phones.
No new accounts. Re-check fixed pilot account/phone and challenge purpose before AND after OTP.
"""
import asyncio, hashlib, hmac, logging, os, re, secrets, time
from datetime import datetime,timezone,timedelta
from dataclasses import dataclass
from pymongo.errors import DuplicateKeyError
from fastapi import HTTPException
from typing import Literal,Optional
from pydantic import BaseModel,Field,field_validator
import otp_login

PURPOSE="phone_pilot"
class PhoneRequest(BaseModel):
    phone:str=Field(min_length=1,max_length=40)
    consent:Literal[True]
    activation_id:Optional[str]=Field(default=None,pattern=r"^[0-9a-f]{64}$")
    client_request_id:Optional[str]=Field(default=None,pattern=r"^[0-9a-f]{64}$")

    @field_validator('consent', mode='before')
    @classmethod
    def require_explicit_boolean(cls,value):
        if value is not True:raise ValueError('Explicit consent required')
        return value

class PhoneVerifyRequest(otp_login.VerifyLoginOTP):
    activation_id:Optional[str]=Field(default=None,pattern=r"^[0-9a-f]{64}$")
    client_request_id:Optional[str]=Field(default=None,pattern=r"^[0-9a-f]{64}$")

def normalize_phone(value):
    raw=re.sub(r"[\s-]","",str(value or ""))
    if re.fullmatch(r"[6-9][0-9]{9}",raw):raw="+91"+raw
    return raw if re.fullmatch(r"\+91[6-9][0-9]{9}",raw) else None

def config():
    if os.getenv("OTP_PHONE_FIRST_PILOT")!="1" or os.getenv("STAGING_MODE")!="1" or os.getenv("ENDLESS_PATH_DEPLOYMENT")!="preview" or os.getenv("OTP_MODE", "off").lower()!="sms":return None
    # Private review gate is a mandatory prerequisite; production never enabled.
    if len(os.getenv("STAGING_ACCESS_PASSWORD", ""))<32 or len(os.getenv("OTP_SIGNING_SECRET", ""))<32:return None
    phone=normalize_phone(os.getenv("OTP_STAGING_ALLOWED_PHONE")); email=os.getenv("OTP_STAGING_PILOT_EMAIL", "").strip().lower()
    # Require canonical approved destination because existing recipient_for restricts exact equality.
    if not phone or phone!=os.getenv("OTP_STAGING_ALLOWED_PHONE", "").strip() or not email or "@" not in email:return None
    provider=os.getenv("OTP_SMS_PROVIDER","2factor")
    if provider=="messagecentral":
        if not os.getenv("MC_AUTH_TOKEN"):return None
    elif provider=="2factor":
        if not os.getenv("TWOFACTOR_API_KEY") or not os.getenv("TWOFACTOR_OTP_TEMPLATE"):return None
    else:return None
    return email,phone

def enabled():return config() is not None

@dataclass(frozen=True)
class DirectRun:
    key: str
    purpose: str
    expires: datetime

def direct_run():
    """Short-lived, separately authorized direct-stage pilot; never general login."""
    if os.getenv("OTP_DIRECT_PHONE_PILOT") != "1" or os.getenv("OTP_SMS_PROVIDER") != "messagecentral":
        return None
    cfg=config()
    if not cfg:return None
    nonce=os.getenv("OTP_DIRECT_PHONE_PILOT_NONCE","")
    raw=os.getenv("OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC","")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}",nonce):return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",raw):return None
    try: expires=datetime.strptime(raw,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:return None
    remaining=(expires-datetime.now(timezone.utc)).total_seconds()
    if not 0<remaining<=900:return None
    # Run key deliberately depends on nonce only: changing recipient/config cannot authorize a second send.
    key=hashlib.sha256(("direct-phone-run:"+nonce).encode()).hexdigest()
    purpose="direct_phone:"+otp_login.digest("direct-phone-purpose:"+nonce+":"+raw+":"+cfg[0]+":"+cfg[1])
    return DirectRun(key,purpose,expires)

def activation_id(run):
    return otp_login.digest("direct-client-activation:"+run.purpose)

def direct_activation():
    run=direct_run()
    return activation_id(run) if run else None

def direct_enabled():return direct_run() is not None

def direct_challenge_id(run,submitted_phone,client_request_id):
    """Same-client retry ID before any account lookup, also for ineligible inputs."""
    canonical=normalize_phone(submitted_phone)
    input_key="mobile:"+canonical if canonical else "invalid:"+submitted_phone
    return otp_login.digest("direct-phone-challenge:"+run.purpose+":"+client_request_id+":"+input_key)


async def consume_direct_attempt(db,run,kind,peer):
    """Durable, atomic per-run and per-peer budgets, no raw identities/IP or nonce."""
    if run!=direct_run() or kind not in ("begin","verify"):
        raise HTTPException(403,"Private phone sign-in unavailable")
    # Small bounded budgets for an explicitly supervised single test attempt.
    total,per_peer=(12,6) if kind=="begin" else (24,12)
    for name,maximum in (("global",total),("peer:"+str(peer or "unknown")[:200],per_peer)):
        key=otp_login.digest("direct-phone-limit:"+run.key+":"+kind+":"+name)
        try:
            await db.otp_limits.update_one({"_id":key},{"$setOnInsert":{"count":0,"expires_at":run.expires+timedelta(hours=1)}},upsert=True)
        except DuplicateKeyError:
            pass
        result=await db.otp_limits.update_one({"_id":key,"count":{"$lt":maximum}},{"$inc":{"count":1}})
        if not result.modified_count:raise HTTPException(429,"Too many sign-in attempts. Try again later.")

async def claim_direct_send(db,run):
    # Persist one irrevocable send authorization before the provider call. Do not release on timeout,
    # failure or restart, because actual delivery may be unknown. No expiry: never reuse a nonce.
    if run!=direct_run():return False
    try:
        await db.otp_limits.insert_one({"_id":run.key,"direct_send_claimed":True})
        return True
    except DuplicateKeyError:return False

def issue_id():return secrets.token_urlsafe(32)
def generic_ack(challenge):return {"otp_required":True,"challenge_id":challenge,"channel":"sms","expires_in":300,"message":"If this number is eligible, a verification code will arrive shortly."}

def invalid():return HTTPException(400,"Invalid or expired verification code")

async def eligible_user(db, supplied_phone=None, expected_id=None):
    cfg=config()
    if not cfg:return None
    email,phone=cfg
    if supplied_phone is not None and normalize_phone(supplied_phone)!=phone:return None
    user=await db.users.find_one({"email":email,"role":"customer","is_active":True})
    if not user or normalize_phone(user.get("phone"))!=phone or not otp_login.required_for(user):return None
    if expected_id is not None and str(user["_id"])!=str(expected_id):return None
    try:
        channel,recipient,_=otp_login.recipient_for(user)
    except HTTPException:return None
    if channel!="sms" or recipient!=phone:return None
    return user

async def try_begin(db,supplied_phone,challenge,direct=None):
    # Executed only after generic 202 response. A single global daily request cap (same for all numbers)
    # reduces review-gate abuse; existing destination daily cap and per-account cooldown remain.
    try:
        if not enabled() or (direct is not None and direct!=direct_run()):return
        await otp_login.limit_daily(db,"phone-pilot-request-global",datetime.now(timezone.utc))
        user=await eligible_user(db,supplied_phone=supplied_phone)
        if not user:return
        if direct is not None:
            if not await claim_direct_send(db,direct):return
            async def send_guard():
                return direct==direct_run() and bool(await eligible_user(db,supplied_phone=supplied_phone,expected_id=str(user["_id"]))) and direct==direct_run()
            await otp_login.begin(db,user,purpose=direct.purpose,challenge_id=challenge,send_guard=send_guard)
        else:
            await otp_login.begin(db,user,purpose=PURPOSE,challenge_id=challenge)
    except Exception:
        # No personal data, exception text, provider URLs or verification identifiers logged.
        logging.getLogger(__name__).warning("Phone pilot delivery did not complete")

async def wait_failed_window(started):
    # Pad generic failures past the bounded provider wait, so a wrong phone/challenge/code
    # does not disclose whether a provider lookup occurred. Protected QA only.
    await asyncio.sleep(max(0,13-(time.monotonic()-started)))

async def confirm(db,request,direct=None):
    if not enabled():raise HTTPException(404,"Sign-in method unavailable")
    started=time.monotonic()
    try:
        return await asyncio.wait_for(confirm_bound(db,request,direct),timeout=12)
    except Exception:
        await wait_failed_window(started)
        raise invalid() from None

async def confirm_bound(db,request,direct=None):
    if direct is not None and direct!=direct_run():raise invalid()
    user=await eligible_user(db)
    if not user:raise invalid()
    cfg=config()
    if not cfg:raise invalid()
    if direct is not None:
        client_id=getattr(request,"client_request_id",None)
        if not client_id or getattr(request,"activation_id",None)!=activation_id(direct):raise invalid()
        # Possession of a phone number alone, or even a leaked challenge ID, cannot resume another
        # client's attempt. Verify against independently derived client ID as well as the OTP.
        if not hmac.compare_digest(request.challenge_id,direct_challenge_id(direct,cfg[1],client_id)):raise invalid()
    binding=otp_login.digest("recipient:"+cfg[1]); uid=str(user["_id"])
    try:
        verified_id,channel=await otp_login.confirm(db,request,purpose=direct.purpose if direct is not None else PURPOSE,user_id=uid,recipient_binding=binding)
    except Exception:raise invalid() from None
    if channel!="sms" or not hmac.compare_digest(str(verified_id),uid):raise invalid()
    # Feature, identity binding and account state must remain valid as verification completes.
    current=await eligible_user(db,expected_id=uid)
    after=config()
    if direct is not None and direct!=direct_run():raise invalid()
    if not current or not after or not hmac.compare_digest(otp_login.digest("recipient:"+after[1]),binding):raise invalid()
    return current

def session_binding(user,direct=None):
    cfg=config()
    if not cfg:return None
    if direct is not None:
        if direct!=direct_run():return None
        return "direct:"+otp_login.digest("direct-phone-session:"+direct.purpose+":"+str(user["_id"]))
    return otp_login.digest("phone-session:"+str(user["_id"])+":"+cfg[0]+":"+cfg[1])

async def valid_session(db,user,claim):
    eligible=await eligible_user(db,expected_id=str(user["_id"]))
    direct=direct_run() if isinstance(claim,str) and claim.startswith("direct:") else None
    if isinstance(claim,str) and claim.startswith("direct:") and direct is None:return False
    binding=session_binding(user,direct)
    return bool(eligible and isinstance(claim,str) and binding and hmac.compare_digest(claim,binding))
