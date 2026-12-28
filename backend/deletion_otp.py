"""Fresh, action- and authenticated-session-bound OTP for deletion requests only.
No actual account deletion; the production health-only gate remains authoritative.
Uses the existing public signup provider, durable challenge indexes and shared budgets.
"""
import base64
from datetime import timedelta
import re
from typing import Literal
from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
import logging
import os
import public_mobile_signup as sms

ACTIONS = ("request", "withdraw")
REVIEW = "deletion-otp-request-only-v1"

async def phone_only(db, user, document_id):
    if user.get("role") != "customer": return False
    row = await db.users.find_one({"_id": document_id(user["sub"])}, {"auth_method":1})
    return bool(row and row.get("auth_method") == "public_mobile_signup_v1")

async def service_for(db):
    if os.getenv("PUBLIC_MOBILE_SIGNUP_DELETION_OTP_ENABLED") != "1": return None
    try:
        service = await sms.context(db)
        if not service: return None
        marker = await db[sms.MARKERS].find_one({"_id": sms.RELEASE}, {"deletion_otp_review":1})
        return service if marker and marker.get("deletion_otp_review") == REVIEW else None
    except Exception:return None

async def capabilities(db, user, document_id):
    if not await phone_only(db,user,document_id):return {}
    config = {"verification_method":"sms", "otp_available":False}
    try:
        service=await service_for(db)
        if service and isinstance(service.risk,sms.public_turnstile.TurnstileRiskAdapter):
            config.update(otp_available=True,risk=service.risk.public_config())
    except Exception:pass
    return config

def session_hash(service, request):
    token=request.headers.get("authorization", "")
    # Auth dependency independently verifies this bearer; never persist the raw value.
    return service.digest("deletion-session-v1",token) if token.lower().startswith("bearer ") and 10<len(token)<4096 else None

async def deletion_limit(service, phase, phone_key, peer):
    # Shared regional peer/global caps and absolute SMS budget are unchanged.
    # Reserve two deletion-specific sends daily so signup cannot block an immediate
    # first request and withdrawal. Verification attempts remain tightly bounded.
    stamp=sms.now();day=stamp.strftime("%Y-%m-%d")
    expiry=(stamp+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    caps=sms.BEGIN_CAPS if phase=="begin" else sms.VERIFY_CAPS
    if not await service.tick(service.digest("deletion-phone-rate-v1",phase,day,phone_key),2 if phase=="begin" else 6,expiry):return False
    for dimension,value in (("peer",peer),("global","global")):
        if not await service.tick(service.digest("rate",phase,day,dimension,value),caps[dimension],expiry):return False
    return True

async def owner(service, user, phone):
    if not isinstance(phone,str) or sms.normalize_phone(phone)!=phone:return None
    row=await service.eligible_signin(phone,service.digest("phone",phone))
    if not row or row.get("auth_method")!="public_mobile_signup_v1" or str(row["_id"])!=str(user["sub"]):return None
    return row

def challenge_id(service,action,account,phone,nonce,session):
    digest=service.digest("deletion-challenge-v1",service.epoch,action,account,phone,nonce,session)
    return base64.urlsafe_b64encode(bytes.fromhex(digest)).decode("ascii").rstrip("=")

def install(router,db_get,auth,document_id,record_request,withdraw_request,status_view,pending):
    def denied():return JSONResponse({"verified":False,"message":"Unable to verify this request."},status_code=403,headers=sms.HEADERS)
    def unavailable():return JSONResponse({"available":False,"message":"SMS re-verification is unavailable."},status_code=404,headers=sms.HEADERS)
    async def expected_state(db,user,action):
        return bool(await pending(db,str(user["sub"]))) == (action == "withdraw")

    @router.post("/auth/account-deletion/otp/begin")
    async def begin(request:Request,user:dict=Depends(auth)):
        db=db_get();service=await service_for(db)
        if not service or not await phone_only(db,user,document_id):return unavailable()
        data=await sms.body(request,{"action","phone","consent","consent_version","client_nonce","risk_token"})
        action=data.get("action");phone=data.get("phone");nonce=data.get("client_nonce");session=session_hash(service,request)
        if (action not in ACTIONS or not sms.valid_nonce(nonce) or not session or data.get("consent") is not True or data.get("consent_version")!=sms.CONSENT):return denied()
        row=await owner(service,user,phone)
        if not row or not await expected_state(db,user,action):return denied()
        ident=str(user["sub"]);purpose="deletion-"+action;phone_key=service.digest("phone",phone)
        challenge=challenge_id(service,action,ident,phone,nonce,session)
        if not await service.check_risk(request,data.get("risk_token"),purpose+"-begin"):return denied()
        try:
            if await db[sms.CHALLENGES].find_one({"_id":challenge},{"_id":1}):return JSONResponse(sms.ack(challenge),status_code=202,headers=sms.HEADERS)
            # The unique challenge row reserves this exact action/nonce/account/session
            # before any provider call. Lost / uncertain send is never duplicated.
            await db[sms.CHALLENGES].insert_one({"_id":challenge,"status":"reserved","attempts":0,"purpose":purpose,"account_id":ident,
                 "session_hash":session,"phone_key":phone_key,"nonce_hash":service.digest("nonce",nonce),"release_epoch":service.epoch,
                 "consent_version":sms.CONSENT,"consent_at":sms.now(),"expires_at":sms.now()+timedelta(seconds=sms.TTL)})
        except DuplicateKeyError:return JSONResponse(sms.ack(challenge),status_code=202,headers=sms.HEADERS)
        try:
            peer=request.client.host if request.client else "unknown"
            if not await deletion_limit(service,"begin",phone_key,peer) or not await service.tick("public-mobile-signup-absolute-send-budget-v1",service.cap):raise ValueError("budget")
            latest=await service_for(db)
            if not latest or latest.key!=service.key or latest.epoch!=service.epoch or latest.cap!=service.cap or not await owner(latest,user,phone) or not await expected_state(db,user,action):raise ValueError("state")
            provider_id,timeout=await latest.gateway.send(phone)
            if not isinstance(provider_id,str) or not re.fullmatch(r"[0-9]{1,64}",provider_id) or type(timeout) is not int or not 0<timeout<=sms.TTL:raise ValueError("invalid provider result")
            await db[sms.CHALLENGES].update_one({"_id":challenge,"status":"reserved"},{"$set":{"status":"sent","provider_id":provider_id,"provider_ref_hash":service.digest("provider-reference",provider_id),"expires_at":sms.now()+timedelta(seconds=timeout)}})
        except Exception:
            try:await db[sms.CHALLENGES].update_one({"_id":challenge,"status":"reserved"},{"$set":{"status":"failed"}})
            except Exception:logging.getLogger(__name__).warning("Deletion OTP reservation could not be marked failed")
        return JSONResponse(sms.ack(challenge),status_code=202,headers=sms.HEADERS)

    @router.post("/auth/account-deletion/otp/verify")
    async def verify(request:Request,user:dict=Depends(auth)):
        db=db_get();service=await service_for(db)
        if not service or not await phone_only(db,user,document_id):return unavailable()
        data=await sms.body(request,{"action","phone","challenge_id","code","client_nonce","risk_token","confirmation"})
        action=data.get("action");phone=data.get("phone");nonce=data.get("client_nonce");challenge=data.get("challenge_id");code=data.get("code");session=session_hash(service,request)
        if (action not in ACTIONS or not sms.valid_nonce(nonce) or not session or not isinstance(challenge,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",challenge) or not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code) or data.get("confirmation")!=("REQUEST_ACCOUNT_DELETION" if action=="request" else "WITHDRAW_ACCOUNT_DELETION")):return denied()
        if not await owner(service,user,phone) or not await expected_state(db,user,action):return denied()
        ident=str(user["sub"]);purpose="deletion-"+action;phone_key=service.digest("phone",phone)
        if challenge!=challenge_id(service,action,ident,phone,nonce,session):return denied()
        if not await service.check_risk(request,data.get("risk_token"),purpose+"-verify"):return denied()
        peer=request.client.host if request.client else "unknown"
        if not await deletion_limit(service,"verify",phone_key,peer):return denied()
        row=await db[sms.CHALLENGES].find_one_and_update({"_id":challenge,"account_id":ident,"session_hash":session,"purpose":purpose,"phone_key":phone_key,
            "nonce_hash":service.digest("nonce",nonce),"release_epoch":service.epoch,"status":"sent","expires_at":{"$gt":sms.now()},"attempts":{"$lt":sms.MAX_TRIES}},
            {"$set":{"status":"verifying"},"$inc":{"attempts":1}},return_document=ReturnDocument.AFTER)
        if not row:return denied()
        try:verified=await service.gateway.verify(row["provider_id"],code) is True
        except Exception:verified=False
        if not verified:
            await db[sms.CHALLENGES].update_one({"_id":challenge,"status":"verifying"},{"$set":{"status":"sent" if row["attempts"]<sms.MAX_TRIES else "failed"}})
            return denied()
        result=await db[sms.CHALLENGES].update_one({"_id":challenge,"status":"verifying","expires_at":{"$gt":sms.now()}},{"$set":{"status":"consumed"},"$unset":{"provider_id":""}})
        if result.modified_count!=1:return denied()
        latest=await service_for(db)
        if not latest or latest.key!=service.key or latest.epoch!=service.epoch or latest.cap!=service.cap or not await owner(latest,user,phone) or not await expected_state(db,user,action):return denied()
        # Consume proof first, then record/withdraw only the request. No final deletion.
        if action=="request":await record_request(db,ident,user["role"])
        else:await withdraw_request(db,ident)
        result=await status_view(db,ident)
        result.update(await capabilities(db,user,document_id))
        return JSONResponse(result,status_code=202 if action=="request" else 200,headers=sms.HEADERS)
