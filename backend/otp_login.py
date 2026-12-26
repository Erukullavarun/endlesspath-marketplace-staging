"""Opt-in, password-first OTP login. External delivery is disabled until configured.

Never returns a code to the caller; application sessions are issued only after an
atomic one-time challenge confirmation. Staging sends only to explicitly approved
test recipients. Provider calls are mocked in local tests.
"""
import hashlib
import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

class VerifyLoginOTP(BaseModel):
    challenge_id: str = Field(min_length=32, max_length=100)
    code: str = Field(pattern=r"^[0-9]{6}$")

def mode():
    value = os.getenv("OTP_MODE", "off").lower()
    if value not in ("off","email","sms"):
        raise RuntimeError("OTP_MODE must be off, email, or sms")
    return value

def required_for(user):
    if mode()=="off":
        return False
    pilot=os.getenv("OTP_STAGING_PILOT_EMAIL","").strip().lower()
    # A pilot is opt-in only on the password-protected staging site.
    # Production always requires OTP when mode is enabled.
    if os.getenv("STAGING_MODE")=="1" and pilot:
        return str(user.get("email","")).strip().lower()==pilot
    return True

def signing_key():
    key = os.getenv("OTP_SIGNING_SECRET", "")
    if len(key) < 32:
        raise RuntimeError("OTP_SIGNING_SECRET must be configured")
    return key.encode()

def digest(label):
    return hmac.new(signing_key(), label.encode(), hashlib.sha256).hexdigest()

def recipient_for(user):
    channel=mode()
    # The service owner can select email for administrators independently of SMS users.
    if user.get("role")=="admin" and channel=="sms":
        channel=os.getenv("OTP_ADMIN_CHANNEL","email")
    if channel == "email":
        recipient=str(user["email"]).strip().lower()
        masked=recipient[:2]+"***@"+recipient.split("@",1)[-1]
        permitted=os.getenv("OTP_STAGING_ALLOWED_EMAIL","").strip().lower()
    elif channel == "sms":
        raw=re.sub(r"[\s-]", "", str(user.get("phone", "")))
        if re.fullmatch(r"[6-9][0-9]{9}",raw):raw="+91"+raw
        if not re.fullmatch(r"\+91[6-9][0-9]{9}",raw):
            raise HTTPException(422,"A valid Indian mobile number is required for SMS verification")
        recipient=raw; masked="+91 ******"+raw[-4:]
        permitted=os.getenv("OTP_STAGING_ALLOWED_PHONE","").strip()
    else:
        raise HTTPException(503,"OTP service is not configured")
    if os.getenv("STAGING_MODE")=="1" and (not permitted or recipient!=permitted):
        raise HTTPException(403,"OTP delivery is restricted to the approved staging test recipient")
    return channel,recipient,masked

async def deliver(channel,recipient,code,challenge_id):
    # REST APIs, never raw SMTP; compatible with Render free staging.
    if channel=="email":
        key=os.getenv("RESEND_API_KEY","");sender=os.getenv("OTP_EMAIL_FROM","")
        if not key or not sender:
            raise HTTPException(503,"Email OTP delivery is not configured")
        url="https://api.resend.com/emails"
        headers={"Authorization":"Bearer "+key,"Idempotency-Key":"endlesspath-login-"+challenge_id}
        payload={"from":sender,"to":[recipient],"subject":"Your Endless Path sign-in code","text":f"Your Endless Path verification code is {code}. It expires in five minutes. Do not share this code. If you did not request it, ignore this message."}
    elif channel=="sms":
        key=os.getenv("TWOFACTOR_API_KEY","");template=os.getenv("TWOFACTOR_OTP_TEMPLATE","")
        if not key or not template:
            raise HTTPException(503,"SMS OTP delivery is not configured")
        url="https://2factor.in/API/V1/OTP/SEND"
        headers={"X-API-Key":key}
        payload={"to":recipient,"template_name":template,"var1":code}
    else:
        raise HTTPException(503,"OTP delivery is not configured")
    try:
        async with httpx.AsyncClient(timeout=12,follow_redirects=False) as client:
            response=await client.post(url,json=payload,headers=headers)
        if not response.is_success:
            raise HTTPException(503,"Unable to deliver verification code. Try again later.")
        result=response.json()
        if channel=="email" and not result.get("id"):
            raise HTTPException(503,"Unable to deliver verification code. Try again later.")
        if channel=="sms" and str(result.get("status","")).lower()!="sent":
            raise HTTPException(503,"Unable to deliver verification code. Try again later.")
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503,"Unable to deliver verification code. Try again later.")

MC_BASE="https://cpaas.messagecentral.com/verification/v3"

def messagecentral_enabled(channel):
    return channel=="sms" and os.getenv("OTP_SMS_PROVIDER","2factor")=="messagecentral"

async def mc_call(method,endpoint,params):
    token=os.getenv("MC_AUTH_TOKEN","")
    if not token:raise HTTPException(503,"SMS OTP delivery is not configured")
    # OTP verification is passed as a query parameter by the provider. Never log request URLs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        async with httpx.AsyncClient(timeout=12,follow_redirects=False) as client:
            response=await client.request(method,MC_BASE+endpoint,params=params,headers={"authToken":token})
        result=response.json()
        if not isinstance(result,dict):raise ValueError("Unexpected response")
        return response.is_success,result
    except (httpx.HTTPError,ValueError,TypeError):
        raise HTTPException(503,"SMS verification service unavailable. Try again later.")

async def mc_begin(recipient):
    number=recipient[3:]
    ok,result=await mc_call("POST","/send",{"countryCode":"91","mobileNumber":number,"flowType":"SMS","otpLength":"6"})
    data=result.get("data")
    if not ok or str(result.get("responseCode"))!="200" or not isinstance(data,dict):
        raise HTTPException(503,"Unable to deliver verification code. Try again later.")
    verification_id=str(data.get("verificationId") or "")
    if not re.fullmatch(r"[0-9]{1,64}",verification_id):
        raise HTTPException(503,"SMS verification service returned an invalid response.")
    try: timeout=int(data.get("timeout",60))
    except (ValueError,TypeError):timeout=60
    return verification_id,max(1,min(timeout,300))

async def mc_confirm(record,code):
    ok,result=await mc_call("GET","/validateOtp",{"verificationId":record["provider_id"],"code":code})
    data=result.get("data") or {}
    return (ok and str(result.get("responseCode"))=="200" and isinstance(data,dict)
        and str(data.get("verificationId"))==record["provider_id"]
        and data.get("verificationStatus")=="VERIFICATION_COMPLETED")

async def prepare_indexes(db):
    await db.otp_challenges.create_index("challenge_id",unique=True)
    await db.otp_challenges.create_index("expires_at",expireAfterSeconds=0)
    await db.otp_limits.create_index("expires_at",expireAfterSeconds=0)

async def limit_daily(db,recipient,now):
    day=now.strftime("%Y-%m-%d")
    key=digest("destination:"+recipient+":"+day)
    try:
        await db.otp_limits.update_one({"_id":key},{"$setOnInsert":{"count":0,"expires_at":now+timedelta(days=2)}},upsert=True)
    except DuplicateKeyError:
        pass
    update=await db.otp_limits.update_one({"_id":key,"count":{"$lt":10}},{"$inc":{"count":1}})
    if not update.modified_count:raise HTTPException(429,"Daily OTP limit reached. Try again tomorrow.")

async def begin(db,user,*,purpose="password",challenge_id=None,send_guard=None):
    channel,recipient,masked=recipient_for(user)
    now=datetime.now(timezone.utc)
    user_id=str(user["_id"])
    challenge=challenge_id or secrets.token_urlsafe(32)
    code=f"{secrets.randbelow(1000000):06d}"
    managed=messagecentral_enabled(channel)
    doc={"challenge_id":challenge,"channel":channel,"purpose":purpose,"recipient_binding":digest("recipient:"+recipient),"code_digest":None if managed else digest(challenge+":"+code),
         "provider":"messagecentral" if managed else "local","provider_id":None,
         "expires_at":now+timedelta(minutes=5),"next_send":now+timedelta(seconds=60),
         "attempts_left":5,"delivered":False,"used":False}
    try:
        await db.otp_challenges.update_one({"_id":user_id,"$or":[{"next_send":{"$lte":now}},{"next_send":{"$exists":False}}]},
            {"$set":doc},upsert=True)
    except DuplicateKeyError:
        raise HTTPException(429,"Please wait 60 seconds before requesting a new code.")
    try:
        await limit_daily(db,recipient,now)
        timeout=300
        updates={"delivered":True}
        if send_guard is not None:
            if not managed or not await send_guard():raise HTTPException(403,"Sign-in unavailable")
        if managed:
            provider_id,timeout=await mc_begin(recipient)
            updates.update({"provider_id":provider_id,"expires_at":datetime.now(timezone.utc)+timedelta(seconds=timeout)})
        else:
            await deliver(channel,recipient,code,challenge)
        await db.otp_challenges.update_one({"_id":user_id,"challenge_id":challenge},{"$set":updates})
    except HTTPException:
        # Failed provider attempts remain non-verifiable and obey the same cooldown.
        raise
    return {"otp_required":True,"challenge_id":challenge,"channel":channel,"destination":masked,"expires_in":timeout}

async def confirm(db,request,*,purpose="password",user_id=None,recipient_binding=None):
    now=datetime.now(timezone.utc)
    filters={"challenge_id":request.challenge_id,"used":False,"delivered":True,
             "expires_at":{"$gt":now},"attempts_left":{"$gt":0}}
    if purpose=="password":
        filters["$or"]=[{"purpose":"password"},{"purpose":{"$exists":False}}] # preserve legacy password-first challenges
    else:
        filters.update({"purpose":purpose,"_id":user_id,"recipient_binding":recipient_binding})
    record=await db.otp_challenges.find_one_and_update(filters,{"$inc":{"attempts_left":-1}},return_document=ReturnDocument.AFTER)
    if not record:
        raise HTTPException(400,"Invalid or expired verification code")
    if record.get("provider")=="messagecentral":
        valid=messagecentral_enabled(record["channel"]) and bool(record.get("provider_id")) and await mc_confirm(record,request.code)
    else:
        valid=bool(record.get("code_digest")) and hmac.compare_digest(record["code_digest"],digest(request.challenge_id+":"+request.code))
    if not valid:
        raise HTTPException(400,"Invalid or expired verification code")
    changed=await db.otp_challenges.update_one({"_id":record["_id"],"challenge_id":request.challenge_id,"used":False,
          "expires_at":{"$gt":datetime.now(timezone.utc)}},{"$set":{"used":True,"used_at":now}})
    if not changed.modified_count:raise HTTPException(400,"Invalid or expired verification code")
    return record["_id"],record["channel"]
