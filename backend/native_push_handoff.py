"""Isolated optional native handoff. No sender, deploy, provider call or install by import.
Integrate only with reviewed same-origin web consent and native client. Existing
background_push registration remains explicit preview-only and delivery disabled.
"""
import hashlib,secrets,re
from datetime import timedelta
from fastapi import HTTPException,Depends,Request,Response
from pymongo import ReturnDocument
import background_push as p

OPAQUE=re.compile(r"[A-Za-z0-9_-]{43}")
HEX=re.compile(r"[0-9a-f]{64}")
def opaque(value):return isinstance(value,str) and OPAQUE.fullmatch(value) is not None
def challenge(value):return isinstance(value,str) and HEX.fullmatch(value) is not None
def code():return secrets.token_urlsafe(32)
def sha(value):return hashlib.sha256(value.encode("ascii")).hexdigest()
def deny():return HTTPException(403,"Native push handoff unavailable")
def enabled():return p.registration_config() is not None

async def indexes(db):
    await db.native_push_codes.create_index("expires_at",expireAfterSeconds=0)
    await db.native_push_grants.create_index("expires_at",expireAfterSeconds=0)

async def issue(db,user,auth_state,data):
    if not enabled() or user.get("role")!="customer" or data.get("consent") is not True or not p.installation(data.get("installation_id")) or not challenge(data.get("challenge")):raise deny()
    marker=await p.eligibility(db,user["sub"],"customer",auth_state)
    if marker is None:raise deny()
    await indexes(db)
    await p.consume_rate(db,user["sub"])
    ts=p.now();session_expiry=p.dt(auth_state.get("session_expires_at"))
    if session_expiry is None:raise deny()
    expiry=min(session_expiry,ts+timedelta(minutes=2))
    if expiry<=ts:raise deny()
    ref=code()
    await db.native_push_codes.insert_one({"_id":sha(ref),"installation_id":data["installation_id"],"challenge":data["challenge"],"user_id":user["sub"],"role":"customer","auth_state":auth_state,"scope_marker":marker,"expires_at":expiry,"consumed":False})
    return {"handoff_code":ref,"expires_at":expiry.isoformat()}

async def exchange(db,data):
    if not enabled() or not opaque(data.get("handoff_code")) or not opaque(data.get("verifier")) or not p.installation(data.get("installation_id")):raise deny()
    ts=p.now()
    # Atomic consume of exact proof, never a lookup-then-delete replay window.
    row=await db.native_push_codes.find_one_and_update({"_id":sha(data["handoff_code"]),"installation_id":data["installation_id"],"challenge":sha(data["verifier"]),"consumed":False,"expires_at":{"$gt":ts}},{"$set":{"consumed":True}},return_document=ReturnDocument.AFTER)
    if not row or row.get("role")!="customer":raise deny()
    marker=await p.eligibility(db,row["user_id"],"customer",row["auth_state"])
    if marker is None or marker!=row.get("scope_marker"):raise deny()
    # Mongo returns naive UTC by default; normalise persisted expiry before comparison.
    session_expiry=p.dt(row["auth_state"].get("session_expires_at"))
    if session_expiry is None:raise deny()
    expiry=min(session_expiry,ts+timedelta(hours=24))
    if expiry<=ts:raise deny()
    raw=code()
    await db.native_push_grants.insert_one({"_id":sha(raw),"user_id":row["user_id"],"role":"customer","auth_state":row["auth_state"],"installation_id":row["installation_id"],"expires_at":expiry,"scope_marker":marker,"active":True})
    return {"grant":raw,"expires_at":expiry.isoformat(),"registration_enabled":True,"delivery_enabled":False}

async def scope(db,raw,require_enabled=True):
    if not opaque(raw) or (require_enabled and not enabled()):raise deny()
    row=await db.native_push_grants.find_one({"_id":sha(raw),"active":True,"expires_at":{"$gt":p.now()}})
    if not row or row.get("role")!="customer":raise deny()
    if require_enabled:
        marker=await p.eligibility(db,row["user_id"],"customer",row["auth_state"])
        if marker is None or marker!=row.get("scope_marker"):raise deny()
    return row

def raw_grant(request):
    header=request.headers.get("authorization","")
    return header[11:] if header.startswith("Push-Grant ") else None

async def register(db,raw,data):
    row=await scope(db,raw)
    if data.get("installation_id")!=row["installation_id"]:raise deny()
    session_expiry=p.dt(row["auth_state"].get("session_expires_at"));grant_expiry=p.dt(row.get("expires_at"))
    if session_expiry is None or grant_expiry is None or min(session_expiry,grant_expiry)<=p.now():raise deny()
    lease_state={**row["auth_state"],"session_expires_at":min(session_expiry,grant_expiry)}
    result=await p.register(db,p.registration_config(),{"sub":row["user_id"],"role":"customer"},lease_state,data)
    # A revoke that races the underlying registration must not revive a grant.
    try:await scope(db,raw)
    except HTTPException:
        await p.revoke_device(db,{"sub":row["user_id"],"role":"customer"},row["auth_state"],row["installation_id"])
        raise
    return result

async def revoke(db,raw,data):
    row=await scope(db,raw,require_enabled=False)
    if data.get("installation_id")!=row["installation_id"]:raise deny()
    await db.native_push_grants.update_one({"_id":row["_id"],"active":True},{"$set":{"active":False}})
    await p.revoke_device(db,{"sub":row["user_id"],"role":"customer"},row["auth_state"],row["installation_id"])
    return {"revoked":True}

def install(router,db_getter,auth):
    @router.post("/push/native/issue")
    async def issue_route(request:Request,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await issue(db_getter(),user,p.session(request,user),await p.body(request,("installation_id","challenge","consent")))
    @router.post("/push/native/exchange")
    async def exchange_route(request:Request,response:Response):
        response.headers["Cache-Control"]="no-store"
        return await exchange(db_getter(),await p.body(request,("installation_id","handoff_code","verifier")))
    @router.get("/push/native/config")
    async def config_route(request:Request,response:Response):
        response.headers["Cache-Control"]="no-store"
        await scope(db_getter(),raw_grant(request))
        return {"registration_enabled":True,"delivery_enabled":False}
    @router.post("/push/native/register")
    async def register_route(request:Request,response:Response):
        response.headers["Cache-Control"]="no-store"
        return await register(db_getter(),raw_grant(request),await p.body(request,("installation_id","token","platform","consent")))
    @router.post("/push/native/revoke")
    async def revoke_route(request:Request,response:Response):
        response.headers["Cache-Control"]="no-store"
        return await revoke(db_getter(),raw_grant(request),await p.body(request,("installation_id",)))
