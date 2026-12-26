"""Default-off passwordless PHONE PILOT on protected staging only; never production.
No account lookups or SMS provider calls in pre-response path; same opaque response for all phones.
No new accounts. Re-check fixed pilot account/phone and challenge purpose before AND after OTP.
"""
import asyncio, hmac, logging, os, re, secrets, time
from datetime import datetime,timezone
from fastapi import HTTPException
from typing import Literal
from pydantic import BaseModel,Field,field_validator
import otp_login

PURPOSE="phone_pilot"
class PhoneRequest(BaseModel):
    phone:str=Field(min_length=1,max_length=40)
    consent:Literal[True]

    @field_validator('consent', mode='before')
    @classmethod
    def require_explicit_boolean(cls,value):
        if value is not True:raise ValueError('Explicit consent required')
        return value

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

async def try_begin(db,supplied_phone,challenge):
    # Executed only after generic 202 response. A single global daily request cap (same for all numbers)
    # reduces review-gate abuse; existing destination daily cap and per-account cooldown remain.
    try:
        if not enabled():return
        await otp_login.limit_daily(db,"phone-pilot-request-global",datetime.now(timezone.utc))
        user=await eligible_user(db,supplied_phone=supplied_phone)
        if not user:return
        await otp_login.begin(db,user,purpose=PURPOSE,challenge_id=challenge)
    except Exception:
        # No personal data, exception text, provider URLs or verification identifiers logged.
        logging.getLogger(__name__).warning("Phone pilot delivery did not complete")

async def wait_failed_window(started):
    # Pad generic failures past the bounded provider wait, so a wrong phone/challenge/code
    # does not disclose whether a provider lookup occurred. Protected QA only.
    await asyncio.sleep(max(0,13-(time.monotonic()-started)))

async def confirm(db,request):
    if not enabled():raise HTTPException(404,"Sign-in method unavailable")
    started=time.monotonic()
    try:
        return await asyncio.wait_for(confirm_bound(db,request),timeout=12)
    except Exception:
        await wait_failed_window(started)
        raise invalid() from None

async def confirm_bound(db,request):
    user=await eligible_user(db)
    if not user:raise invalid()
    cfg=config()
    if not cfg:raise invalid()
    binding=otp_login.digest("recipient:"+cfg[1]); uid=str(user["_id"])
    try:
        verified_id,channel=await otp_login.confirm(db,request,purpose=PURPOSE,user_id=uid,recipient_binding=binding)
    except Exception:raise invalid() from None
    if channel!="sms" or not hmac.compare_digest(str(verified_id),uid):raise invalid()
    # Feature, identity binding and account state must remain valid as verification completes.
    current=await eligible_user(db,expected_id=uid)
    after=config()
    if not current or not after or not hmac.compare_digest(otp_login.digest("recipient:"+after[1]),binding):raise invalid()
    return current

def session_binding(user):
    cfg=config()
    if not cfg:return None
    return otp_login.digest("phone-session:"+str(user["_id"])+":"+cfg[0]+":"+cfg[1])

async def valid_session(db,user,claim):
    eligible=await eligible_user(db,expected_id=str(user["_id"]))
    binding=session_binding(user)
    return bool(eligible and isinstance(claim,str) and binding and hmac.compare_digest(claim,binding))
