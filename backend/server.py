from fastapi import FastAPI, APIRouter, HTTPException, Depends, status, Request, Response, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
from pathlib import Path
from datetime import datetime, timezone, timedelta
import os
import logging
import razorpay
import cashfree_sandbox
import cashfree_live
import cash_booking
import otp_login
import phone_pilot
import booking_assignment
import booking_dispatch
import cashfree_webhook
import account_deletion
import provider_access
import booking_tracking
import service_categories
import commission
import production_db_readiness
from cashfree_checkout import CheckoutRequest, create_checkout, confirm_checkout
import re
import secrets
import math
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from typing import List, Optional

from models import (
    UserRegister, UserLogin, UserResponse, UserRole, ProviderStatus, BookingStatus,
    ServiceCategoryCreate, ServiceCategoryResponse, ServiceCreate, ServiceResponse, ServiceVisibility,
    BookingCreate, BookingResponse, BookingStatusUpdate, BookingAssignmentRequest, ProviderLocationUpdate, ReviewCreate, ReviewResponse,
    SubscriptionCreate, SubscriptionResponse, PaymentCreate, PaymentResponse, PaymentStatus, PaymentVerify
)
ROOT_DIR = Path(__file__).parent
if os.getenv("ENDLESS_PATH_DEPLOYMENT") != "production":
    load_dotenv(ROOT_DIR / ".env")
if os.getenv("ENDLESS_PATH_DEPLOYMENT") == "production" and (ROOT_DIR / ".env").exists():
    raise RuntimeError("Production requires managed environment configuration; .env file not allowed")

from auth import (
    get_password_hash, verify_password, create_access_token, decode_token, 
    get_current_user as get_token_claims
)

production_preflight = production_db_readiness.configure(os.environ)
mongo_url = os.environ['MONGO_URL']
if production_preflight is not None:
    try:
        client = AsyncIOMotorClient(mongo_url,serverSelectionTimeoutMS=5000,connectTimeoutMS=5000)
    except Exception:
        raise production_db_readiness.ReadinessError('PRODUCTION_ATLAS_CLIENT_INITIALIZATION_FAILED') from None
else:
    client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

razorpay_key_id = os.environ.get("RAZORPAY_KEY_ID")
razorpay_key_secret = os.environ.get("RAZORPAY_KEY_SECRET")
razorpay_client = razorpay.Client(auth=(razorpay_key_id, razorpay_key_secret)) if razorpay_key_id and razorpay_key_id.startswith("rzp_test_") and razorpay_key_secret else None
PLAN_AMOUNTS = {"monthly": 9900, "yearly": 119900}

def document_id(value):
    return ObjectId(value) if isinstance(value, str) and ObjectId.is_valid(value) else value

async def get_current_user(claims: dict = Depends(get_token_claims)):
    user = await db.users.find_one({"_id": document_id(claims["sub"])})
    if not user or not user.get("is_active", True):
        raise HTTPException(status_code=401, detail="Account unavailable")
    if "phone_pilot_binding" in claims and not await phone_pilot.valid_session(db,user,claims["phone_pilot_binding"]):
        raise HTTPException(status_code=401, detail="Sign-in method unavailable. Sign in again.")
    if "public_mobile_binding" in claims and not await public_mobile_signup.valid_session(db,user,claims["public_mobile_binding"]):
        raise HTTPException(status_code=401, detail="Sign-in method unavailable. Sign in again.")
    if otp_login.required_for(user) and claims.get("otp_verified") is not True:
        raise HTTPException(status_code=401, detail="Verification required. Sign in again.")
    return {"sub": str(user["_id"]), "role": user["role"], "email": user["email"]}


app = FastAPI(title="Endless Path API")
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@api_router.post("/auth/register")
async def register():
    # Retired unverified password registration; private staging middleware
    # also denies this endpoint. Customer activation must follow an approved
    # verified mobile proof; provider onboarding remains staff-reviewed.
    raise HTTPException(status_code=403, detail="Registration requires approved verified mobile signup")

@api_router.post("/auth/login")
async def login(credentials: UserLogin, request: Request):
    login_only=getattr(request.app.state,"staging_login_only",False)
    email=str(credentials.email).strip().lower()
    if login_only:
        from staging_gate import consume_login_attempt
        try:await consume_login_attempt(db,email,request.client.host if request.client else "unknown")
        except HTTPException:raise
        except Exception:raise HTTPException(503,"Sign-in unavailable")
        if len(credentials.password.encode("utf-8"))>72:raise HTTPException(401,"Invalid credentials")
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(credentials.password, user["password"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not user.get("is_active", True):
        raise HTTPException(status_code=403, detail="Account is inactive")
    
    if otp_login.required_for(user):
        if login_only or os.getenv("ENDLESS_PATH_DEPLOYMENT")=="production":raise HTTPException(403,"Verified sign-in unavailable; contact the administrator.")
        return await otp_login.begin(db,user)
    return await login_session(user, otp_verified=False)

@api_router.get("/auth/phone-pilot/capability")
async def phone_pilot_capability(response: Response):
    response.headers["Cache-Control"]="no-store, private"
    return {"enabled": phone_pilot.enabled()}

@api_router.post("/auth/phone-pilot/begin",status_code=202)
async def begin_phone_pilot(request: phone_pilot.PhoneRequest, background_tasks: BackgroundTasks, response: Response, http_request: Request):
    if not phone_pilot.enabled():
        raise HTTPException(404,"Sign-in method unavailable")
    response.headers["Cache-Control"]="no-store, private"
    direct=None
    if getattr(http_request.app.state,"staging_login_only",False):
        direct=phone_pilot.direct_run()
        if direct is None or request.activation_id!=phone_pilot.activation_id(direct) or not request.client_request_id:raise HTTPException(403,"Private phone sign-in unavailable")
        try:await phone_pilot.consume_direct_attempt(db,direct,"begin",http_request.client.host if http_request.client else "unknown")
        except HTTPException:raise
        except Exception:raise HTTPException(503,"Sign-in unavailable")
    challenge=phone_pilot.direct_challenge_id(direct,request.phone,request.client_request_id) if direct is not None else phone_pilot.issue_id()
    # Send the same response before the protected background task looks up any account or calls a provider.
    background_tasks.add_task(phone_pilot.try_begin,db,request.phone,challenge,direct)
    return phone_pilot.generic_ack(challenge)

@api_router.post("/auth/phone-pilot/verify")
async def verify_phone_pilot(request: phone_pilot.PhoneVerifyRequest, response: Response, http_request: Request):
    response.headers["Cache-Control"]="no-store, private"
    direct=None
    if getattr(http_request.app.state,"staging_login_only",False):
        direct=phone_pilot.direct_run()
        if direct is None or request.activation_id!=phone_pilot.activation_id(direct) or not request.client_request_id:raise HTTPException(403,"Private phone sign-in unavailable")
        try:await phone_pilot.consume_direct_attempt(db,direct,"verify",http_request.client.host if http_request.client else "unknown")
        except HTTPException:raise
        except Exception:raise HTTPException(503,"Sign-in unavailable")
    user=await phone_pilot.confirm(db,request,direct)
    # The only possible successful account is the already-created, active customer pilot.
    changed=await db.users.update_one({"_id":user["_id"],"role":"customer","is_active":True,"email":user["email"],"phone":user["phone"]},{"$set":{"sms_verified":True}})
    binding=phone_pilot.session_binding(user,direct)
    if not changed.matched_count or not binding or not await phone_pilot.valid_session(db,user,binding):raise phone_pilot.invalid()
    return await login_session(user, otp_verified=True, phone_pilot_binding=binding)

@api_router.post("/auth/otp/verify")
async def verify_login_otp(request: otp_login.VerifyLoginOTP):
    if otp_login.mode() == "off":
        raise HTTPException(503,"OTP verification is not configured")
    user_id,channel = await otp_login.confirm(db,request)
    user=await db.users.find_one({"_id":document_id(user_id)})
    if not user or not user.get("is_active",True) or not otp_login.required_for(user):
        raise HTTPException(401,"Account unavailable")
    await db.users.update_one({"_id":user["_id"]},{"$set":{channel+"_verified":True}})
    return await login_session(user, otp_verified=True)

async def login_session(user, otp_verified, phone_pilot_binding=None, public_mobile_binding=None):
    provider_status = None
    if user["role"] == UserRole.PROVIDER:
        provider = await db.provider_profiles.find_one({"user_id": str(user["_id"])})
        provider_status = provider.get("status") if provider else ProviderStatus.PENDING
    
    token_data = {
        "sub": str(user["_id"]),
        "email": user["email"],
        "role": user["role"],
        "otp_verified": otp_verified
    }
    if phone_pilot_binding is not None:
        token_data["phone_pilot_binding"]=phone_pilot_binding
    if public_mobile_binding is not None:
        token_data["public_mobile_binding"]=public_mobile_binding
    access_token = create_access_token(data=token_data)
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": str(user["_id"]),
            "email": user["email"],
            "full_name": user["full_name"],
            "phone": user["phone"],
            "role": user["role"],
            "credits": user.get("credits", 5),
            "provider_status": provider_status
        }
    }

@api_router.get("/auth/me", response_model=UserResponse)
async def get_me(current_user: dict = Depends(get_current_user)):
    from bson import ObjectId
    try:
        user_id = ObjectId(current_user["sub"])
    except:
        user_id = current_user["sub"]
    
    user = await db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    provider_status = None
    if user["role"] == UserRole.PROVIDER:
        provider = await db.provider_profiles.find_one({"user_id": str(user["_id"])})
        provider_status = provider.get("status") if provider else None
    
    return UserResponse(
        id=str(user["_id"]),
        email=user["email"],
        full_name=user["full_name"],
        phone=user["phone"],
        role=user["role"],
        credits=user.get("credits", 5),
        is_active=user.get("is_active", True),
        provider_status=provider_status,
        created_at=user["created_at"]
    )

@api_router.post("/categories", response_model=ServiceCategoryResponse)
async def create_category(
    category_data: ServiceCategoryCreate,
    current_user: dict = Depends(get_current_user)
):
    if current_user.get("role") != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    category_dict = {
        **category_data.dict(),
        "service_count": 0,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    try:
        result = await service_categories.insert_admin_category(db, category_dict)
    except service_categories.CategoryNameConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ServiceCategoryResponse(id=str(result.inserted_id), **category_data.dict())

@api_router.post("/admin/categories/home-service-preset")
async def add_home_service_preset(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    return await service_categories.install_home_categories(db)

@api_router.get("/categories", response_model=List[ServiceCategoryResponse])
async def get_categories():
    categories = await db.categories.find({}).to_list(100)
    approved=await account_deletion.eligible_provider_ids(db, await db.provider_profiles.distinct("user_id",{"status":"approved"}))
    result = []
    for cat in categories:
        cat_id = str(cat["_id"])
        service_count = await db.services.count_documents({"category_id": cat_id,"is_active":{"$ne":False},"provider_id":{"$in":approved}})
        result.append(ServiceCategoryResponse(
            id=cat_id,
            name=cat["name"],
            description=cat["description"],
            icon=cat.get("icon"),
            service_count=service_count,
            sub_services=cat.get("sub_services", [])
        ))
    return result

@api_router.post("/services", response_model=ServiceResponse)
async def create_service(
    service_data: ServiceCreate,
    current_user: dict = Depends(get_current_user)
):
    if current_user.get("role") != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Provider access required")
    await account_deletion.ensure_no_pending_request(db, current_user["sub"])
    await provider_access.require_active_approved(db,current_user["sub"])
    
    user = await db.users.find_one({"_id": document_id(current_user["sub"])})
    category = await db.categories.find_one({"_id": document_id(service_data.category_id)})
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    
    service_dict = {
        **service_data.dict(),
        "provider_id": current_user["sub"],
        "provider_name": user["full_name"],
        "is_active":True,
        "category_name": category["name"] if category else "Unknown",
        "rating": 0.0,
        "reviews_count": 0,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    result = await db.services.insert_one(service_dict)
    return ServiceResponse(id=str(result.inserted_id), **service_dict)

@api_router.get("/services", response_model=List[ServiceResponse])
async def get_services(category_id: Optional[str] = None, search: Optional[str] = None):
    approved=await account_deletion.eligible_provider_ids(db, await db.provider_profiles.distinct("user_id",{"status":"approved"}))
    query = {"is_active":{"$ne":False},"provider_id":{"$in":approved}}
    if category_id:
        query["category_id"] = category_id
    if search:
        query["$or"] = [
            {"title": {"$regex": re.escape(search[:120]), "$options": "i"}},
            {"description": {"$regex": re.escape(search[:120]), "$options": "i"}}
        ]
    
    services = await db.services.find(query).to_list(100)
    result = []
    for s in services:
        result.append(ServiceResponse(
            id=str(s["_id"]),
            provider_id=s["provider_id"],
            provider_name=s["provider_name"],
            title=s["title"],
            description=s["description"],
            category_id=s["category_id"],
            category_name=s["category_name"],
            price=s["price"],
            duration_minutes=s["duration_minutes"],
            location=s["location"],
            rating=s.get("rating", 0.0),
            reviews_count=s.get("reviews_count", 0),
            is_active=s.get("is_active",True),
            created_at=s["created_at"]
        ))
    return result

@api_router.get("/services/provider/me", response_model=List[ServiceResponse])
async def get_my_services(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Provider access required")
    services = await db.services.find({"provider_id": current_user["sub"]}).to_list(100)
    result = []
    for s in services:
        result.append(ServiceResponse(
            id=str(s["_id"]),
            provider_id=s["provider_id"],
            provider_name=s["provider_name"],
            title=s["title"],
            description=s["description"],
            category_id=s["category_id"],
            category_name=s["category_name"],
            price=s["price"],
            duration_minutes=s["duration_minutes"],
            location=s["location"],
            rating=s.get("rating", 0.0),
            reviews_count=s.get("reviews_count", 0),
            is_active=s.get("is_active",True),
            created_at=s["created_at"]
        ))
    return result

def booking_customer_view(b):
    fields = {k:v for k,v in b.items() if k not in ("_id", "assignment_audit", "assignment_service_snapshot", "assignment_version", "cash_provider_report", "cash_customer_acknowledgement", "cash_admin_reconciliation", "customer_job_pin", "provider_live_session", "provider_live_location", "provider_location", "tracking_last_started_at", "tracking_last_sample_at", "location_consent_epoch", "provider_work_epoch", "commission_snapshot", "commission_breakdown")} 
    fields["dispatch_state"] = booking_dispatch.display_state(b)
    for key in ("dispatch_offers","dispatch_scope","dispatch_request_fingerprint","dispatch_credit_state","dispatch_slot_start","dispatch_slot_end","dispatch_expires_at"):
        fields.pop(key,None)
    fields.setdefault("timeline", [{"status": fields["status"], "at": fields["created_at"]}])
    fields.setdefault("tracking_reference", "EP-" + str(b["_id"])[-12:].upper())
    return BookingResponse(id=str(b["_id"]), **fields)

@api_router.put("/services/{service_id}",response_model=ServiceResponse)
async def edit_service(service_id: str,data: ServiceCreate,user: dict=Depends(get_current_user)):
    if user["role"]!="provider":raise HTTPException(403,"Provider access required")
    await provider_access.require_active_approved(db,user["sub"])
    category=await db.categories.find_one({"_id":document_id(data.category_id)})
    if not category:raise HTTPException(404,"Category not found")
    query={"_id":document_id(service_id),"provider_id":user["sub"]}
    result=await db.services.update_one(query,{"$set":{**data.model_dump(),"category_name":category["name"],"updated_at":datetime.now(timezone.utc).isoformat(),"payment_review_status":"requires_review"}})
    if not result.matched_count:raise HTTPException(404,"Service not found")
    row=await db.services.find_one(query)
    return ServiceResponse(id=str(row["_id"]),**row)

@api_router.patch("/services/{service_id}/visibility")
async def service_visibility(service_id: str,data:ServiceVisibility,user:dict=Depends(get_current_user)):
    if user["role"]!="provider":raise HTTPException(403,"Provider access required")
    await provider_access.require_active_approved(db,user["sub"])
    if data.is_active:
        await account_deletion.ensure_no_pending_request(db, user["sub"])
    result=await db.services.update_one({"_id":document_id(service_id),"provider_id":user["sub"]},{"$set":{"is_active":data.is_active}})
    if not result.matched_count:raise HTTPException(404,"Service not found")
    return {"is_active":data.is_active}

@api_router.post("/bookings", response_model=BookingResponse)
async def create_booking(
    booking_data: BookingCreate,
    current_user: dict = Depends(get_current_user)
):
    if current_user.get("role") != UserRole.CUSTOMER:
        raise HTTPException(status_code=403, detail="Customer access required")
    
    await account_deletion.ensure_no_pending_request(db, current_user["sub"])
    if booking_data.dispatch_preference == "matched_partners":
        if booking_data.allow_partner_reassignment or booking_data.payment_method is not None:
            raise HTTPException(422,"Matched dispatch is for unpaid enquiries only; no cash or manual reassignment")
        matched = await booking_dispatch.matched_create(db, booking_data, current_user)
        return booking_customer_view(matched)

    from bson import ObjectId
    try:
        user_id = ObjectId(current_user["sub"])
    except:
        user_id = current_user["sub"]
    
    user = await db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    service = await db.services.find_one({"_id": document_id(booking_data.service_id)})
    if not service or not service.get("is_active",True):
        raise HTTPException(status_code=404, detail="Service unavailable")
    await account_deletion.ensure_no_pending_request(db, service["provider_id"], provider=True)
    await provider_access.require_active_approved(db,service["provider_id"],customer_context=True)
    try:
        scheduled = datetime.fromisoformat(booking_data.scheduled_date.replace("Z", "+00:00"))
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)
        if scheduled <= datetime.now(timezone.utc):
            raise ValueError("past date")
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Select a future booking time")
    if booking_data.payment_method=="cash" and booking_data.allow_partner_reassignment:
        raise HTTPException(422, "Cash booking keeps the selected partner; reassignment consent is for unpaid enquiries only")
    assignment_scope = booking_assignment.snapshot(service)
    if cashfree_live.production_context() and (assignment_scope is None or service.get("is_active") is not True):
        raise HTTPException(409, "Service details are incomplete or unavailable")
    if booking_data.allow_partner_reassignment and assignment_scope is None:
        raise HTTPException(409, "Service details are incomplete; choose a different service before allowing reassignment")
    cash_fields = {}
    if booking_data.payment_method == "cash":
        cash_fields = cash_booking.creation_fields(service["price"])

    has_active_subscription = await db.subscriptions.find_one({
        "user_id": current_user["sub"], "plan_type":{"$in":["monthly","yearly"]}, "is_active": True,
        "end_date": {"$gte": datetime.now(timezone.utc).isoformat()}
    })
    await provider_access.require_active_approved(db,service["provider_id"],customer_context=True)
    # Until official store billing is implemented, preview subscriptions never grant production entitlement.
    charged_credit = not cashfree_live.production_context() and not bool(has_active_subscription)
    if charged_credit:
        updated = await db.users.update_one({"_id": user_id, "credits": {"$gte": 1}}, {"$inc": {"credits": -1}})
        if not updated.modified_count:
            raise HTTPException(status_code=400, detail="Insufficient credits. Please purchase a subscription.")
    booking_dict = {
        "customer_id": current_user["sub"],
        "customer_name": user["full_name"],
        "service_id": booking_data.service_id,
        "service_title": service["title"],
        "provider_id": service["provider_id"],
        "provider_name": service["provider_name"],
        "status": BookingStatus.PENDING,
        "scheduled_date": booking_data.scheduled_date,
        "notes": booking_data.notes,
        "service_address": booking_data.service_address,
        "payment_status": "unpaid",
        "allow_partner_reassignment": booking_data.allow_partner_reassignment,
        "partner_assigned_by_admin": False,
        "assignment_service_snapshot": assignment_scope,
        "assignment_version": 0,
        **cash_fields,
        **commission.snapshot_fields(service["price"]),
        "price": service["price"],
        "tracking_reference": "EP-" + secrets.token_hex(6).upper(),
        "timeline": [{"status": "pending", "at": datetime.now(timezone.utc).isoformat()}],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None
    }
    
    try:
        result = await db.bookings.insert_one(booking_dict)
    except Exception:
        if charged_credit:
            await db.users.update_one({"_id": user_id}, {"$inc": {"credits": 1}})
        raise
    return BookingResponse(id=str(result.inserted_id), **booking_dict)

@api_router.get("/bookings/customer/me", response_model=List[BookingResponse])
async def get_my_bookings(response: Response, current_user: dict = Depends(get_current_user)):
    response.headers["Cache-Control"]="no-store, private"
    if current_user.get("role") != UserRole.CUSTOMER:
        raise HTTPException(status_code=403, detail="Customer access required")
    bookings = await db.bookings.find({"customer_id": current_user["sub"]}).to_list(100)
    return [booking_customer_view(b).model_copy(update={**await booking_tracking.tracking_view(db,b,"customer"),"assigned_provider_available":await provider_access.active_approved(db,b.get("provider_id"))}) for b in bookings]

@api_router.get("/bookings/provider/me", response_model=List[BookingResponse])
async def get_provider_bookings(response: Response, current_user: dict = Depends(get_current_user)):
    response.headers["Cache-Control"]="no-store, private"
    if current_user.get("role") != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Provider access required")
    bookings = await db.bookings.find({"provider_id": current_user["sub"]}).to_list(100)
    result=[]
    for b in bookings:
        latest=await db.bookings.find_one({"_id":b["_id"],"provider_id":current_user["sub"]})
        if latest is None:continue
        b=latest
        share=commission.breakdown(b)
        # A partner denied operations may still view an amount/reference/status
        # and submit a statement for an already-completed cash obligation.
        # Never expose customer identity, address, notes, or coordinates.
        approved=await provider_access.active_approved(db,current_user["sub"])
        tracking=await booking_tracking.tracking_view(db,b,"provider") if approved else {}
        if not approved or not await provider_access.active_approved(db,current_user["sub"]):
            result.append(booking_customer_view(b).model_copy(update={
                "customer_id":"","customer_name":"Customer details restricted","service_address":None,"notes":None,
                "timeline":[{k:event[k] for k in ("status","at") if k in event} for event in (b.get("timeline") or []) if isinstance(event,dict)],
                "customer_job_pin":None,"provider_live_location":None,"provider_location":None,
                "foreground_tracking_allowed":False,"location_sharing_blocked":True,
                "provider_work_allowed":False,"provider_access_restricted":True,"assigned_provider_available":False,"commission_breakdown":share}))
            continue
        result.append(booking_customer_view(b).model_copy(update={
            **tracking,"provider_work_allowed":b["status"] in provider_access.ACTIVE_JOB_STATES and not (b["status"]=="pending" and await account_deletion.pending(db,current_user["sub"])),
            "provider_access_restricted":False,"assigned_provider_available":True,"commission_breakdown":share}))
    return result

@api_router.patch("/bookings/{booking_id}/status")
async def update_booking_status(
    booking_id: str,
    status_update: BookingStatusUpdate,
    current_user: dict = Depends(get_current_user)
):
    from bson import ObjectId
    try:
        booking_obj_id = ObjectId(booking_id)
    except:
        booking_obj_id = booking_id
        
    booking = await db.bookings.find_one({"_id": booking_obj_id})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    
    role = current_user["role"]
    current = booking["status"]
    requested = status_update.status
    if role == UserRole.PROVIDER and booking["provider_id"] == current_user["sub"]:
        await provider_access.require_active_approved(db,current_user["sub"])
        if requested==BookingStatus.ACCEPTED:await account_deletion.ensure_no_pending_request(db,current_user["sub"])
        transitions = {"pending": {"accepted", "rejected"}, "accepted": {"on_the_way", "completed", "cancelled"}, "on_the_way": {"in_progress", "cancelled"}, "in_progress": {"completed", "cancelled"}}
    elif role == UserRole.CUSTOMER and booking["customer_id"] == current_user["sub"]:
        transitions = {"pending": {"cancelled"}}
    elif role == UserRole.ADMIN:
        transitions = {"pending": {"cancelled"}, "accepted": {"cancelled"}, "on_the_way": {"cancelled"}, "in_progress": {"cancelled"}}
    else:
        raise HTTPException(status_code=403, detail="Not authorized")
    if booking.get("dispatch_preference")=="matched_partners" and requested==BookingStatus.COMPLETED and current!="in_progress":
        raise HTTPException(409,"Start the matched job before completion")
    if requested not in transitions.get(current, set()):
        raise HTTPException(status_code=409, detail="Invalid booking transition")
    if booking.get("payment_status")=="paid" and requested in ("cancelled","rejected"):
        raise HTTPException(409,"Paid booking requires support-managed refund review before cancellation. No refund has been issued.")
    if role == UserRole.PROVIDER and requested == BookingStatus.ACCEPTED:
        await booking_assignment.recheck_assigned_acceptance(db, booking)
        if booking_dispatch.enabled() or cashfree_live.production_context():
            return await booking_dispatch.accept_selected(db, booking, current_user["sub"])
    update_data = {"status": requested}
    if booking.get("payment_mode") == "cash" and requested in ("cancelled", "rejected"):
        if booking.get("payment_status") != cash_booking.DUE:
            raise HTTPException(409, "Cash record requires support review before cancellation")
        update_data["payment_status"] = cash_booking.CANCELLED
    if booking.get("dispatch_preference")=="matched_partners" and requested==BookingStatus.CANCELLED:
        update_data["dispatch_state"]="cancelled"
    if requested == BookingStatus.COMPLETED:
        update_data["completed_at"] = datetime.now(timezone.utc).isoformat()
    update = {"$set": update_data, "$push": {"timeline": {"status": requested, "at": datetime.now(timezone.utc).isoformat()}}}
    if requested in ("completed", "cancelled", "rejected"):
        update["$unset"] = {"provider_location": "", "customer_job_pin": "", "provider_live_session": "", "tracking_last_sample_at": "", "tracking_last_started_at": ""}
    selector = {"_id": booking_obj_id, "status": current}
    if role == UserRole.PROVIDER:
        selector["provider_id"] = current_user["sub"]
        selector["assignment_version"] = booking.get("assignment_version", {"$exists": False})
        selector["provider_work_epoch"] = booking.get("provider_work_epoch", {"$exists": False})
    if booking.get("payment_mode") == "cash":
        selector.update({"payment_mode": "cash", "payment_status": booking.get("payment_status")})
    if role==UserRole.PROVIDER:await provider_access.require_active_approved(db,current_user["sub"])
    changed = await db.bookings.update_one(selector, update)
    if not changed.modified_count:
        raise HTTPException(status_code=409, detail="Booking changed; refresh and retry")
    if requested in ("completed", "cancelled", "rejected"):
        # Access is already revoked atomically by status/session change; TTL also bounds orphaned GPS points.
        try:
            await db.booking_tracking_points.delete_many({"booking_id": str(booking_obj_id)})
            await db.booking_job_pins.delete_one({"_id": booking_obj_id})
        except Exception:
            logger.warning("Tracking cleanup will expire through TTL")
    if requested == BookingStatus.COMPLETED:
        await db.provider_profiles.update_one({"user_id": booking["provider_id"]}, {"$inc": {"completed_jobs": 1}})
    return {"status": "updated"}

@api_router.patch("/bookings/{booking_id}/cash/report")
async def report_cash(booking_id: str, data: cash_booking.CashAmount, user: dict = Depends(get_current_user)):
    return await cash_booking.report(db, booking_id, data, user)

@api_router.patch("/bookings/{booking_id}/cash/acknowledge")
async def acknowledge_cash(booking_id: str, data: cash_booking.CashAcknowledgement, user: dict = Depends(get_current_user)):
    return await cash_booking.acknowledge(db, booking_id, data, user)

@api_router.patch("/admin/bookings/{booking_id}/cash/reconcile")
async def reconcile_cash(booking_id: str, data: cash_booking.CashAmount, user: dict = Depends(get_current_user)):
    return await cash_booking.reconcile(db, booking_id, data, user)

@api_router.put("/bookings/{booking_id}/location")
async def share_location(booking_id: str, data: ProviderLocationUpdate, user: dict = Depends(get_current_user)):
    if user["role"] != "provider":
        raise HTTPException(403, "Assigned provider access required")
    await provider_access.require_active_approved(db,user["sub"])
    # Until real-device consent and location verification, keep production location closed.
    if cashfree_live.production_context():
        raise HTTPException(403, "Location sharing is not enabled for production")
    # Approximate position only, shared manually for this active booking.
    if not math.isfinite(data.latitude) or not math.isfinite(data.longitude):
        raise HTTPException(422, "Invalid coordinates")
    query={"_id": document_id(booking_id), "provider_id": user["sub"], "status": {"$in": ["on_the_way", "in_progress"]}}
    active=await db.bookings.find_one(query)
    if not active:raise HTTPException(404,"Active assigned booking not found")
    await booking_tracking.require_location_allowed(db,active)
    query["location_consent_epoch"]=active.get("location_consent_epoch",{"$exists":False})
    query["provider_work_epoch"]=active.get("provider_work_epoch",{"$exists":False})
    await provider_access.require_active_approved(db,user["sub"])
    result = await db.bookings.update_one(query, {"$set": {"provider_location": {
        "latitude": round(data.latitude, 3), "longitude": round(data.longitude, 3),
        "updated_at": datetime.now(timezone.utc).isoformat()}}})
    if not result.matched_count:
        raise HTTPException(404, "Active assigned booking not found")
    latest=await db.bookings.find_one(query)
    if not latest or await booking_tracking.location_blocked(db,latest) or not await provider_access.active_approved(db,user["sub"]):
        await db.bookings.update_one({"_id":document_id(booking_id),"provider_id":user["sub"]},{"$unset":{"provider_location":""}})
        raise HTTPException(409,"Location sharing no longer available")
    return {"status": "shared"}

@api_router.delete("/bookings/{booking_id}/location")
async def stop_location(booking_id: str, user: dict = Depends(get_current_user)):
    if user["role"] != "provider":
        raise HTTPException(403, "Assigned provider access required")
    result = await db.bookings.update_one({"_id": document_id(booking_id), "provider_id": user["sub"]},
                                      {"$unset": {"provider_location": ""}})
    if not result.matched_count:
        raise HTTPException(404, "Assigned booking not found")
    return {"status": "stopped"}

@api_router.get("/admin/bookings")
async def admin_bookings(response: Response,user: dict = Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required")
    response.headers["Cache-Control"]="no-store, private"
    records = await db.bookings.find({}).sort("created_at", -1).to_list(100)
    return [{"id": str(b["_id"]), "tracking_reference": b.get("tracking_reference", "EP-" + str(b["_id"])[-12:].upper()),
             "customer_name": b["customer_name"], "provider_name": b.get("provider_name"), "service_title": b["service_title"],
             "dispatch_preference": b.get("dispatch_preference","selected_provider"), "dispatch_state": booking_dispatch.display_state(b),
             "status": b["status"], "payment_status": b.get("payment_status", "unpaid"), "payment_mode": b.get("payment_mode"), "price": b.get("price"),
             "cash_expected_amount_paise": b.get("cash_expected_amount_paise"),
             "commission_breakdown": commission.breakdown(b),
             "scheduled_date": b["scheduled_date"], "service_address":b.get("service_address"), "provider_id": b.get("provider_id"),
             "assignment_version": b.get("assignment_version", 0),
             "allow_partner_reassignment": b.get("allow_partner_reassignment") is True,
             "partner_assigned_by_admin": b.get("partner_assigned_by_admin") is True,
             "assignment_eligible": await booking_assignment.eligible_booking(db, b),
             "assigned_provider_available":await provider_access.active_approved(db,b.get("provider_id"))} for b in records]

@api_router.get("/admin/bookings/{booking_id}/assignment-options")
async def admin_assignment_options(booking_id: str, user: dict = Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required")
    return await booking_assignment.list_options(db, booking_id)

@api_router.patch("/admin/bookings/{booking_id}/assignment")
async def admin_assign_partner(booking_id: str, data: BookingAssignmentRequest, user: dict = Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required")
    return await booking_assignment.assign(db, booking_id, data, user["sub"])

@api_router.post("/reviews", response_model=ReviewResponse)
async def create_review(
    review_data: ReviewCreate,
    current_user: dict = Depends(get_current_user)
):
    if current_user.get("role") != UserRole.CUSTOMER:
        raise HTTPException(status_code=403, detail="Customer access required")
    booking = await db.bookings.find_one({"_id": document_id(review_data.booking_id)})
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    
    if booking["customer_id"] != current_user["sub"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if booking["status"] != BookingStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Can only review completed bookings")
    
    user = await db.users.find_one({"_id": document_id(current_user["sub"])})
    
    if await db.reviews.find_one({"booking_id": review_data.booking_id}):
        raise HTTPException(status_code=409, detail="A review already exists for this booking")
    review_dict = {
        **review_data.dict(),
        "customer_name": user["full_name"],
        "provider_id": booking["provider_id"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    try:
        result = await db.reviews.insert_one(review_dict)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="A review already exists for this booking")
    
    reviews = await db.reviews.find({"provider_id": booking["provider_id"]}).to_list(1000)
    avg_rating = sum(r["rating"] for r in reviews) / len(reviews)
    
    await db.provider_profiles.update_one(
        {"user_id": booking["provider_id"]},
        {"$set": {"rating": avg_rating}}
    )
    
    await db.services.update_many(
        {"provider_id": booking["provider_id"]},
        {"$set": {"rating": avg_rating, "reviews_count": len(reviews)}}
    )
    
    return ReviewResponse(id=str(result.inserted_id), **review_dict)

@api_router.post("/payments/create-order")
async def create_payment_order(
    payment_data: PaymentCreate,
    current_user: dict = Depends(get_current_user)
):
    if cashfree_live.production_context():
        raise HTTPException(403,"Legacy sandbox payments are disabled in production")
    if current_user.get("role")==UserRole.CUSTOMER:
        await account_deletion.ensure_no_pending_request(db,current_user["sub"])
    raise HTTPException(403,"Legacy subscription checkout retired; use the membership catalogue")

@api_router.post("/payments/verify")
async def verify_payment(payment: PaymentVerify, current_user: dict = Depends(get_current_user)):
    if cashfree_live.production_context():
        raise HTTPException(403,"Legacy sandbox payments are disabled in production")
    if not razorpay_client:
        raise HTTPException(status_code=503, detail="Payments are not configured")
    record = await db.payments.find_one({"order_id": payment.order_id, "user_id": current_user["sub"]})
    if not record:
        raise HTTPException(status_code=404, detail="Payment order not found")
    if record.get("status") == PaymentStatus.SUCCESS:
        if record.get("payment_id") == payment.payment_id:
            return {"status": "success"}
        raise HTTPException(status_code=409, detail="Payment already processed")
    try:
        razorpay_client.utility.verify_payment_signature({
            "razorpay_payment_id": payment.payment_id,
            "razorpay_order_id": payment.order_id,
            "razorpay_signature": payment.signature,
        })
    except Exception:
        raise HTTPException(status_code=400, detail="Payment verification failed")
    await db.payments.update_one({"_id": record["_id"]}, {"$set": {"status": PaymentStatus.SUCCESS, "payment_id": payment.payment_id}})
    return {"status": "success"}

@api_router.post("/subscriptions", response_model=SubscriptionResponse)
async def create_subscription(subscription_data: SubscriptionCreate, current_user: dict = Depends(get_current_user)):
    if cashfree_live.production_context():
        raise HTTPException(403,"Digital subscriptions require approved store billing")
    if current_user["role"] != UserRole.CUSTOMER:
        raise HTTPException(status_code=403, detail="Customer access required")
    expected = PLAN_AMOUNTS[subscription_data.plan_type]
    payment = await db.payments.find_one({
        "payment_id": subscription_data.payment_id,
        "user_id": current_user["sub"], "status": PaymentStatus.SUCCESS,
        "purpose": "subscription", "amount": expected, "currency": "INR",
    })
    if not payment or round(subscription_data.amount * 100) != expected:
        raise HTTPException(status_code=400, detail="Verified subscription payment required")
    existing = await db.subscriptions.find_one({"payment_id": subscription_data.payment_id, "user_id": current_user["sub"]})
    if existing:
        return SubscriptionResponse(id=str(existing["_id"]), **{k:v for k,v in existing.items() if k!="_id"})
    duration = 30 if subscription_data.plan_type == "monthly" else 365
    start_date = datetime.now(timezone.utc)
    end_date = start_date + timedelta(days=duration)
    data = {"user_id": current_user["sub"], "plan_type": subscription_data.plan_type, "amount": expected / 100,
        "start_date": start_date.isoformat(), "end_date": end_date.isoformat(), "is_active": True,
        "payment_id": subscription_data.payment_id, "created_at": start_date.isoformat()}
    try:
        result = await db.subscriptions.insert_one(data)
    except DuplicateKeyError:
        existing = await db.subscriptions.find_one({"payment_id": subscription_data.payment_id, "user_id": current_user["sub"]})
        if not existing:
            raise HTTPException(status_code=409, detail="Payment already used")
        return SubscriptionResponse(id=str(existing["_id"]), **{k:v for k,v in existing.items() if k!="_id"})
    return SubscriptionResponse(id=str(result.inserted_id), **data)

@api_router.get("/subscriptions/me")
async def get_my_subscription(current_user: dict = Depends(get_current_user)):
    if cashfree_live.production_context():
        return None
    subscription = await db.subscriptions.find_one({"user_id": current_user["sub"], "plan_type":{"$in":["monthly","yearly"]}, "is_active": True, "end_date": {"$gte": datetime.now(timezone.utc).isoformat()}}, sort=[("end_date", -1)])
    if subscription:
        return SubscriptionResponse(id=str(subscription["_id"]), **{k:v for k,v in subscription.items() if k!="_id"})
    return None

@api_router.get("/admin/providers", response_model=List[dict])
async def get_pending_providers(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    providers = await db.provider_profiles.find({}, {"_id": 0}).to_list(100)
    result = []
    for provider in providers:
        user = await db.users.find_one({"_id": document_id(provider["user_id"])})
        if user:
            result.append({
                **provider,
                "email": user["email"],
                "full_name": user["full_name"],
                "phone": user["phone"]
            })
    return result

@api_router.patch("/admin/providers/{user_id}/status")
async def update_provider_status(
    user_id: str,
    status: ProviderStatus,
    current_user: dict = Depends(get_current_user)
):
    if current_user.get("role") != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    profile=await db.provider_profiles.find_one({"user_id":user_id})
    if not profile:
        raise HTTPException(404,"Provider not found")
    if status==ProviderStatus.APPROVED:
        account=await db.users.find_one({"_id":document_id(user_id),"role":"provider","is_active":True},{"_id":1})
        if not account:raise HTTPException(409,"Inactive or missing partner account cannot be approved")
        if profile.get("status")!=status:
            # Do not restore stale location or work permission on approval.
            await provider_access.fence_existing_work(db,user_id)
            await booking_tracking.revoke_account(db,user_id)
    status_fields={"status":status}
    if profile.get("status")!=status:
        status_fields["status_transition_at"]=datetime.now(timezone.utc).isoformat()
    updated=await db.provider_profiles.update_one({"user_id":user_id,"status":profile.get("status")},{"$set":status_fields})
    if not updated.matched_count:raise HTTPException(409,"Partner approval changed; refresh and retry")
    if status!=ProviderStatus.APPROVED:
        # Approval status already denies work/coordinate read/write. Fence
        # in-flight CAS and remove sensitive location; preserve booking and funds.
        try:
            await provider_access.fence_existing_work(db,user_id)
            await booking_tracking.revoke_account(db,user_id)
        except Exception:
            logger.warning("Partner location cleanup requires retry; work remains denied")
    return {"status":"updated"}

@api_router.get("/admin/users")
async def get_all_users(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    users = await db.users.find({}, {"_id": 0, "password": 0}).to_list(1000)
    return users

@api_router.get("/admin/stats")
async def get_admin_stats(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    total_users = await db.users.count_documents({})
    total_bookings = await db.bookings.count_documents({})
    total_providers = await db.provider_profiles.count_documents({})
    pending_approvals = await db.provider_profiles.count_documents({"status": ProviderStatus.PENDING})
    
    payments = await db.payments.find({"status": PaymentStatus.SUCCESS}).to_list(1000)
    # Sandbox values must stay separate. Captured live money is gross transaction value,
    # not earned platform revenue, vendor payout, settlement or net of refunds.
    test_orders=await db.cashfree_orders.find({"status":"fulfilled"},{"amount_paise":1}).to_list(1000)
    sandbox_total=(sum(p["amount"] for p in payments)+sum(x.get("amount_paise",0) for x in test_orders))/100
    total_revenue = 0
    payment_mode = cashfree_live.configured_mode()
    live_summary = {"gross_confirmed":0,"gross_confirmed_order_count":0,"paid_review_count":0,"payment_mismatch_count":0}
    if payment_mode == "production":
        try:
            config=cashfree_live.get_config(db)
            await cashfree_live.assert_live_database(db,config)
        except HTTPException:
            payment_mode = "disabled"
        else:
            live_summary = await cashfree_live.gross_confirmed(db)
    return {
        "total_users": total_users,
        "total_bookings": total_bookings,
        "total_providers": total_providers,
        "pending_approvals": pending_approvals,
        "total_revenue": total_revenue,
        "sandbox_payment_total":sandbox_total,
        "payment_mode":payment_mode,
        "production_gross_confirmed":live_summary["gross_confirmed"],
        "production_gross_confirmed_order_count":live_summary["gross_confirmed_order_count"],
        "production_paid_review_count":live_summary["paid_review_count"],
        "production_payment_mismatch_count":live_summary["payment_mismatch_count"],
        "commission_projection":await commission.summary(db)
    }

@api_router.get("/provider/earnings")
async def get_provider_earnings(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != UserRole.PROVIDER:
        raise HTTPException(status_code=403, detail="Provider access required")
    provider = await db.provider_profiles.find_one({"user_id": current_user["sub"]})
    if not provider:
        raise HTTPException(status_code=404, detail="Provider profile not found")
    completed_bookings = await db.bookings.count_documents({
        "provider_id": current_user["sub"],
        "status": BookingStatus.COMPLETED
    })
    
    reviews = await db.reviews.find({"provider_id": current_user["sub"]}).to_list(100)
    
    return {
        "total_earnings": 0 if cashfree_live.production_context() else provider.get("total_earnings", 0),
        "settlement_verified": False,
        "completed_jobs": completed_bookings,
        "rating": provider.get("rating", 0),
        "total_reviews": len(reviews),
        "commission_projection":await commission.summary(db,current_user["sub"])
    }

@api_router.get("/")
async def root():
    return {"message": "Endless Path API", "status": "running"}

@api_router.get("/cashfree/config")
async def cashfree_config():
    mode=cashfree_live.configured_mode()
    if mode=="production":
        try:
            config=cashfree_live.get_config(db)
            await cashfree_live.assert_live_database(db,config)
        except HTTPException: mode="disabled"
    elif mode=="sandbox" and not cashfree_sandbox.configured(): mode="disabled"
    response={"mode":mode,"booking":mode=="sandbox" or (mode=="production" and cashfree_live.new_checkouts_enabled()),"subscription":mode=="sandbox" and membership.sandbox_enabled(),
              "booking_credits_required":not cashfree_live.production_context()}
    if mode=="production":
        response.update({"terms_url":config.terms_url,"refund_policy_url":config.refund_policy_url,"policy_version":config.policy_version,"public_origin":config.public_origin})
    return response

@api_router.get("/cashfree/eligibility/{service_id}")
async def cashfree_eligibility(service_id: str,user: dict=Depends(get_current_user)):
    if user["role"]!="customer":return {"allowed":False}
    mode=cashfree_live.configured_mode()
    try:
        if mode=="sandbox" and cashfree_sandbox.configured():
            from cashfree_checkout import sandbox_eligible
            _,_,amount=await sandbox_eligible(db,user,service_id)
        elif mode=="production":
            config=cashfree_live.get_config(db)
            await cashfree_live.assert_live_database(db,config)
            if not cashfree_live.new_checkouts_enabled():return {"allowed":False}
            _,service=await cashfree_live._eligible(db,user["sub"],service_id)
            amount=cashfree_sandbox.paise(service["price"])
        else:return {"allowed":False}
    except HTTPException:
        return {"allowed":False}
    return {"allowed":True,"mode":mode,"amount_paise":amount}

async def _live_gateway():
    config=cashfree_live.get_config(db)
    await cashfree_live.assert_live_database(db,config)
    return config,cashfree_live.LiveGateway(config)

def _sandbox_only():
    if cashfree_live.configured_mode()!="sandbox":
        raise HTTPException(503,"Sandbox payments are not available in this environment")

@api_router.post("/cashfree/checkout")
async def cashfree_start(data: CheckoutRequest, request: Request, user: dict = Depends(get_current_user)):
    if cashfree_live.configured_mode()=="production":
        config,gateway=await _live_gateway()
        if request.headers.get("origin")!=config.public_origin:
            raise HTTPException(403,"Start live checkout only from the verified payment website")
        return await cashfree_live.create_checkout(db,gateway,config,data,user)
    _sandbox_only()
    return await create_checkout(db,cashfree_sandbox,data,user)

@api_router.post("/cashfree/checkout/{order_id}/confirm")
async def cashfree_confirm(order_id: str, user: dict = Depends(get_current_user)):
    if cashfree_live.configured_mode()=="production":
        config,gateway=await _live_gateway()
        return await cashfree_live.confirm_checkout(db,gateway,order_id,user["sub"])
    _sandbox_only()
    return await confirm_checkout(db,cashfree_sandbox,order_id,user)

async def _bounded_webhook(request):
    parts=[]; total=0
    async for chunk in request.stream():
        total+=len(chunk)
        if total>cashfree_webhook.MAX_BODY:
            raise HTTPException(413,"Webhook too large")
        parts.append(chunk)
    return b"".join(parts)

@api_router.post("/cashfree/webhook")
async def cashfree_callback(request: Request):
    _sandbox_only()
    return await cashfree_webhook.handle(db,cashfree_sandbox,await _bounded_webhook(request),request.headers.get("x-webhook-signature"),request.headers.get("x-webhook-timestamp"))

@api_router.post("/cashfree/live/webhook")
async def cashfree_live_callback(request: Request):
    config,gateway=await _live_gateway()
    return await cashfree_live.webhook(db,gateway,config,await _bounded_webhook(request),request.headers.get("x-webhook-signature"),request.headers.get("x-webhook-timestamp"))

@api_router.get("/cashfree/checkouts")
async def cashfree_pending(user: dict = Depends(get_current_user)):
    if cashfree_live.configured_mode()=="production":
        config=cashfree_live.get_config(db)
        await cashfree_live.assert_live_database(db,config)
        return await cashfree_live.list_checkouts(db,user)
    _sandbox_only()
    records=await db.cashfree_orders.find({"user_id":user["sub"],"status":{"$in":["created","paid_verified","fulfilling","paid_pending_review","payment_mismatch_review"]}}).sort("created_at",-1).to_list(50)
    available=set(await account_deletion.eligible_provider_ids(db,[r.get("booking",{}).get("provider_id") for r in records if r.get("booking",{}).get("provider_id")]))
    can_start=not await account_deletion.pending(db,user["sub"])
    return [{"order_id":r["_id"],"kind":r["kind"],"amount_paise":r["amount_paise"],"label":r.get("booking",{}).get("service_title") or r.get("plan"),"has_session":bool(r.get("session")),"can_check":bool(r.get("session") or r["status"] in ("paid_verified","fulfilling","paid_pending_review","payment_mismatch_review")),"mode":"sandbox","status":r["status"],"can_resume":bool(r["status"]=="created" and can_start and ((r["kind"]=="subscription" and r.get("plan") in membership.PLAN_AMOUNTS and membership.sandbox_enabled()) or (r["kind"]=="booking" and r.get("booking",{}).get("provider_id") in available)))} for r in records]

@api_router.post("/cashfree/checkout/{order_id}/resume")
async def cashfree_resume(order_id: str,request: Request,user: dict=Depends(get_current_user)):
    if cashfree_live.configured_mode()=="production":
        config,gateway=await _live_gateway()
        if request.headers.get("origin")!=config.public_origin:
            raise HTTPException(403,"Resume live checkout only from the verified payment website")
        record=await db[cashfree_live.LIVE_COLLECTION].find_one({**cashfree_live._scope(order_id,user["sub"]),"status":"created"})
        if not record:raise HTTPException(404,"Pending checkout not found")
        return await cashfree_live.create_checkout(db,gateway,config,CheckoutRequest(**record["request"]),user)
    _sandbox_only()
    record=await db.cashfree_orders.find_one({"_id":order_id,"user_id":user["sub"],"status":"created"})
    if not record:raise HTTPException(404,"Pending checkout not found")
    return await create_checkout(db,cashfree_sandbox,CheckoutRequest(**record["request"]),user)

account_deletion.install(api_router, lambda: db, get_current_user, verify_password, document_id)
api_router.include_router(booking_tracking.create_router(lambda: db, get_current_user, document_id))
import booking_notifications
booking_notifications.install(api_router, lambda: db, get_current_user)
import admin_services
admin_services.install(api_router,lambda:db,get_current_user)
import membership
membership.install(api_router, lambda: db, get_current_user)
import loyalty_rewards
api_router.include_router(loyalty_rewards.create_router(lambda: db, get_current_user))
import coupon_quotes
coupon_quotes.install(api_router,lambda:db,get_current_user,document_id)
booking_dispatch.install(api_router,lambda:db,get_current_user)
import public_mobile_signup
api_router.include_router(public_mobile_signup.create_router(lambda: db, login_session))
import push_integration
push_integration.install(api_router, get_current_user)
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=[origin.strip() for origin in os.environ.get('CORS_ORIGINS', 'http://localhost:3000,http://127.0.0.1:3000').split(',') if origin.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup_event():
    if production_preflight is not None:
        await production_db_readiness.verify(db,production_preflight)
        app.state.production_preflight_ready=True
        logger.info('Production database preflight complete; public application remains closed')
        return
    import phone_binding_diagnostics
    await phone_binding_diagnostics.run_on_startup(db)
    if getattr(app.state,"staging_login_only",False):
        await db.staging_login_limits.create_index("expires_at",expireAfterSeconds=0)
    await booking_tracking.ensure_tracking_indexes(db)
    await booking_notifications.ensure_indexes(db)
    await membership.ensure_indexes(db)
    await admin_services.ensure_indexes(db)
    await db.users.create_index("email", unique=True)
    import phone_pilot_provision
    await phone_pilot_provision.run_on_startup(db, getattr(app.state,"staging_login_only",False))
    await db.account_deletion_requests.create_index([("status", 1), ("requested_at", 1)])
    await db.account_deletion_reauth_limits.create_index("expires_at", expireAfterSeconds=0)
    if otp_login.mode() != "off":
        otp_login.signing_key()
        await otp_login.prepare_indexes(db)
    await db.reviews.create_index("booking_id", unique=True)
    await db.subscriptions.create_index("payment_id", unique=True, sparse=True)
    await db.provider_profiles.create_index("user_id", unique=True)
    admin_exists = await db.users.find_one({"role": UserRole.ADMIN})
    admin_email = os.environ.get("ADMIN_EMAIL")
    admin_password = os.environ.get("ADMIN_PASSWORD")
    if not admin_exists and admin_email and admin_password:
        if not 12 <= len(admin_password.encode("utf-8")) <= 72:
            raise RuntimeError("Configure a strong ADMIN_PASSWORD between 12 and 72 bytes.")
        await db.users.insert_one({
            "email": admin_email.strip().lower(), "password": get_password_hash(admin_password),
            "full_name": "Administrator", "phone": "", "role": UserRole.ADMIN,
            "credits": 0, "is_active": True, "created_at": datetime.now(timezone.utc).isoformat()
        })
        logger.info("Configured administrator created")
    categories_count = await db.categories.count_documents({})
    if categories_count == 0:
        categories = [
            {
                "name": "Emergency Services",
                "description": "Bike and car repair • Tyre puncture services • Fuel assistance",
                "icon": "alert-circle",
                "sub_services": ["Bike repair", "Car repair", "Tyre puncture", "Fuel assistance"]
            },
            {
                "name": "Technical & Utility Services",
                "description": "Electronics repair • Electrical works • Mobile and laptop repair",
                "icon": "wrench",
                "sub_services": ["Electronics repair", "Electrical works", "Mobile repair", "Laptop repair"]
            },
            {
                "name": "Home & Daily Need Services",
                "description": "Home cleaning • Water can delivery • Grocery delivery from local kirana stores",
                "icon": "home",
                "sub_services": ["Home cleaning", "Water can delivery", "Grocery delivery"]
            },
            {
                "name": "Printing & Business Support",
                "description": "DTP services • Visiting card printing • Pamphlets and all types of printing",
                "icon": "printer",
                "sub_services": ["DTP services", "Visiting cards", "Pamphlets", "Business printing"]
            },
            {
                "name": "Transport & Travel Services",
                "description": "Cab sharing • Traveling car services • Driver services",
                "icon": "truck",
                "sub_services": ["Cab sharing", "Car rental", "Driver services", "Travel assistance"]
            },
            {
                "name": "Food Services",
                "description": "Daily lunch box and parcel services",
                "icon": "utensils",
                "sub_services": ["Daily lunch box", "Parcel services", "Tiffin delivery"]
            },
            {
                "name": "Real Estate & Event Services",
                "description": "Real estate services • Event management services",
                "icon": "building",
                "sub_services": ["Real estate", "Event management", "Property consultation"]
            },
            {
                "name": "Manpower & Construction Support",
                "description": "Daily wage manpower • Construction support • Building material supply",
                "icon": "hard-hat",
                "sub_services": ["Daily wage workers", "Construction support", "Building materials"]
            },
            {
                "name": "Education & Training",
                "description": "Tuition services • Skill development and training",
                "icon": "book",
                "sub_services": ["Tuition services", "Skill development", "Training programs"]
            },
            {
                "name": "Agriculture Support",
                "description": "Farm labour booking • Tractor rental • Fertilizer and seed delivery",
                "icon": "tractor",
                "sub_services": ["Farm labour", "Tractor rental", "Equipment rental", "Fertilizer delivery"]
            },
            {
                "name": "Waste Management",
                "description": "Scrap pickup • E-waste collection and recycling",
                "icon": "recycle",
                "sub_services": ["Scrap pickup", "E-waste collection", "Recycling services"]
            },
            {
                "name": "Open Platform Services",
                "description": "Other businesses and individuals can register and offer services through the app",
                "icon": "grid",
                "sub_services": ["Custom services", "Business listings", "Individual services"]
            }
        ]
        for cat in categories:
            cat["service_count"] = 0
            cat["created_at"] = datetime.now(timezone.utc).isoformat()
        await db.categories.insert_many(categories)
        await service_categories.install_home_categories(db)
        logger.info("Starter category catalogue created; no service listings added")

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()

@app.get("/healthz")
async def healthz():
    try:
        await db.command("ping")
        return {"status": "ok", "database": "connected"}
    except Exception:
        from fastapi.responses import JSONResponse
        return JSONResponse({"status": "unavailable"}, status_code=503)

if os.getenv("STAGING_MODE") == "1":
    from staging_gate import install_staging_gate
    async def authorize_staging_token(token):
        claims=decode_token(token)
        if "phone_pilot_binding" in claims and not str(claims["phone_pilot_binding"]).startswith("direct:"):
            raise HTTPException(401,"Sign-in unavailable")
        return await get_current_user(claims)
    # This private staging deployment uses direct existing-account login.
    # All other environments retain their existing route access behavior.
    install_staging_gate(app, login_only=True, authorize=authorize_staging_token, direct_pilot_enabled=phone_pilot.direct_activation)

if production_preflight is not None:
    production_db_readiness.install_health_only(app,production_preflight,lambda:db)

frontend_build = os.getenv("FRONTEND_BUILD_DIR")
if frontend_build:
    from spa import StagingFrontend
    app.mount("/", StagingFrontend(directory=frontend_build, html=True), name="staging_frontend")
