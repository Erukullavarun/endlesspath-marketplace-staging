"""Admin-managed service creation; never updates an existing service or price."""
import hashlib
import json
import os
from datetime import datetime, timezone
from bson import ObjectId
from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel,ConfigDict,Field,StrictBool,StrictInt,UUID4
from pymongo.errors import DuplicateKeyError
from models import ServiceResponse
import account_deletion
import provider_access

MAX_PRICE_PAISE=1_000_000_000
FICTIONAL_DB="endlesspath_admin_service_fictional_qa"

class AdminServiceCreate(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    request_id:UUID4
    provider_id:str=Field(min_length=1,max_length=80,pattern=r"^[A-Za-z0-9_-]+$")
    category_id:str=Field(min_length=1,max_length=80,pattern=r"^[A-Za-z0-9_-]+$")
    title:str=Field(min_length=1,max_length=150)
    description:str=Field(min_length=1,max_length=2000)
    duration_minutes:StrictInt=Field(gt=0,le=1440)
    location:str=Field(min_length=1,max_length=150)
    price_paise:StrictInt=Field(gt=0,le=MAX_PRICE_PAISE)
    publish:StrictBool=False

def doc_id(value):return ObjectId(value) if ObjectId.is_valid(value) else value

def require_admin(user):
    if user.get("role")!="admin":raise HTTPException(403,"Admin access required")

def fictional_default(db):
    # This display default is deliberately restricted to the dedicated local
    # fictional QA database plus explicit opt-in, never ordinary preview/live.
    return (getattr(db,"name",None)==FICTIONAL_DB and os.getenv("DB_NAME")==FICTIONAL_DB and
        os.getenv("ENDLESS_PATH_DEPLOYMENT")=="preview" and os.getenv("STAGING_MODE")=="1" and
        os.getenv("ENDLESSPATH_ADMIN_SERVICE_FICTIONAL_QA")=="1")

async def ensure_indexes(db):
    await db.services.create_index("admin_creation_key",unique=True,sparse=True)

async def options(db):
    approved=await account_deletion.eligible_provider_ids(db,await db.provider_profiles.distinct("user_id",{"status":"approved"}))
    providers=[]
    if approved:
        rows=await db.users.find({"_id":{"$in":[doc_id(i) for i in approved]},"role":"provider","is_active":True},{"full_name":1}).sort("full_name",1).to_list(100)
        providers=[{"id":str(r["_id"]),"name":r["full_name"]} for r in rows if isinstance(r.get("full_name"),str) and r["full_name"].strip()]
    cats=await db.categories.find({},{"name":1}).sort("name",1).to_list(100)
    result={"providers":providers,"categories":[{"id":str(r["_id"]),"name":r["name"]} for r in cats if isinstance(r.get("name"),str)],
        "max_price_paise":MAX_PRICE_PAISE,"fictional_qa":fictional_default(db)}
    if result["fictional_qa"]:result["qa_default_price_paise"]=100
    return result

def fingerprint(data):
    return hashlib.sha256(json.dumps(data.model_dump(mode="json",exclude={"request_id"}),sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def response(row,expected):
    if row.get("admin_creation_fingerprint")!=expected:raise HTTPException(409,"This request was already used with different service details")
    return ServiceResponse(id=str(row["_id"]),**row)

async def create(db,user,data):
    require_admin(user)
    key=hashlib.sha256((user["sub"]+":"+str(data.request_id)).encode()).hexdigest()
    expected=fingerprint(data)
    await ensure_indexes(db)
    existing=await db.services.find_one({"admin_creation_key":key})
    if existing:return response(existing,expected)
    await account_deletion.ensure_no_pending_request(db,data.provider_id,provider=True)
    await provider_access.require_active_approved(db,data.provider_id)
    provider=await db.users.find_one({"_id":doc_id(data.provider_id),"role":"provider","is_active":True},{"full_name":1})
    if not provider or not isinstance(provider.get("full_name"),str) or not provider["full_name"].strip():raise HTTPException(409,"Choose an active, approved provider")
    category=await db.categories.find_one({"_id":doc_id(data.category_id)},{"name":1})
    if not category:raise HTTPException(404,"Category not found")
    await account_deletion.ensure_no_pending_request(db,data.provider_id,provider=True)
    await provider_access.require_active_approved(db,data.provider_id)
    row={"provider_id":data.provider_id,"provider_name":provider["full_name"],"category_id":data.category_id,"category_name":category["name"],
        "title":data.title,"description":data.description,"duration_minutes":data.duration_minutes,"location":data.location,
        "price":data.price_paise/100,"is_active":data.publish,"rating":0.0,"reviews_count":0,
        "payment_review_status":"requires_review","created_at":datetime.now(timezone.utc).isoformat(),
        "admin_creation_key":key,"admin_creation_fingerprint":expected,"created_by_admin_id":user["sub"]}
    try:
        result=await db.services.insert_one(row)
        row["_id"]=result.inserted_id
    except DuplicateKeyError:
        row=await db.services.find_one({"admin_creation_key":key})
        if not row:raise HTTPException(409,"Service creation changed; retry the same request") from None
    return response(row,expected)

def install(router,db_getter,auth):
    @router.get("/admin/services/options")
    async def admin_service_options(response:Response,user:dict=Depends(auth)):
        require_admin(user);response.headers["Cache-Control"]="no-store, private"
        return await options(db_getter())
    @router.post("/admin/services",response_model=ServiceResponse)
    async def admin_service_create(data:AdminServiceCreate,response:Response,user:dict=Depends(auth)):
        require_admin(user);response.headers["Cache-Control"]="no-store, private"
        return await create(db_getter(),user,data)
