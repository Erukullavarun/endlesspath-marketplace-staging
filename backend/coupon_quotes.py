"""Private fictional QA coupon quotes, never redemption, reservation, or payment."""
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Literal
from fastapi import HTTPException, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator
from pymongo.errors import DuplicateKeyError
from account_deletion import ensure_no_pending_request
from cash_booking import expected_amount
import provider_access
import commission

def now():
    return datetime.now(timezone.utc)

def enabled():
    return (os.getenv("COUPON_QUOTE_QA_ENABLED") == "1" and
            os.getenv("ENDLESS_PATH_DEPLOYMENT") == "preview" and
            os.getenv("STAGING_MODE") == "1")

def require_enabled():
    if not enabled():
        raise HTTPException(403, "Coupon quotes are unavailable")

def require_role(user, role):
    if user.get("role") != role:
        raise HTTPException(403, f"{role.capitalize()} access required")

def code_value(value):
    if not isinstance(value, str):
        raise ValueError("Enter a valid coupon code")
    value = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{2,23}", value):
        raise ValueError("Coupon code must contain 3–24 letters, numbers, hyphens or underscores")
    return value

class CodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=3, max_length=24)
    @field_validator("code", mode="before")
    @classmethod
    def normalize(cls, value):
        return code_value(value)

class CouponCreate(CodeBody):
    discount_kind: Literal["fixed_paise", "percentage_bps"]
    discount_value: StrictInt = Field(gt=0, le=100_000_000)
    expires_at: datetime
    max_uses: StrictInt = Field(ge=1, le=100_000)
    audience: Literal["paid", "advance", "elite"] = "paid"
    @model_validator(mode="after")
    def valid(self):
        if self.discount_kind == "percentage_bps" and self.discount_value > 1000:
            raise ValueError("Percentage coupon cannot exceed proposed 10% platform funding cap")
        if self.expires_at.tzinfo is None:
            raise ValueError("Expiry must include timezone")
        expiry = self.expires_at.astimezone(timezone.utc)
        if not now() < expiry <= now() + timedelta(days=366):
            raise ValueError("Choose a future expiry within 366 days")
        return self

class Activate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["ACTIVATE_QUOTE_ONLY"]

class Deactivate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["DEACTIVATE_QUOTE_ONLY"]

class QuoteRequest(CodeBody):
    service_id: str = Field(min_length=1, max_length=128)

def view(row):
    return {k: row[k] for k in ("code", "discount_kind", "discount_value", "expires_at", "max_uses", "audience", "active")}

async def active_plan(db, subject):
    # Membership is a separately reviewed feature. No matching legacy plans,
    # client claims, or fallback database scans grant eligibility.
    try:
        import membership
    except ModuleNotFoundError as exc:
        if exc.name != "membership":
            raise
        return None
    entitlement = await membership.active_entitlement(db, subject)
    if (not isinstance(entitlement, dict) or
        entitlement.get("origin") not in ("fictional_qa_fixture", "cashfree_sandbox") or
        entitlement.get("plan_type") not in ("advance", "elite")):
        return None
    return entitlement["plan_type"]

def projection(gross, row):
    value = row.get("discount_value")
    if type(value) is not int or value <= 0:
        raise HTTPException(409, "Coupon cannot be quoted")
    kind = row.get("discount_kind")
    if kind == "fixed_paise":
        discount = value
    elif kind == "percentage_bps" and value <= 1000:
        discount = gross * value // 10_000
    else:
        raise HTTPException(409, "Coupon cannot be quoted")
    share = commission.calculate(gross)
    if share is None:
        raise HTTPException(409,"Coupon cannot be quoted")
    # Funding cap always conservatively floors exactly 10% of gross; the
    # existing commission ledger rounds half-up and partner gets residual.
    # Use the same canonical split for projections, never alter booked share.
    funding_cap = gross * 1000 // 10_000
    platform = share["platform_paise"]
    if discount <= 0 or discount >= gross or discount > funding_cap:
        raise HTTPException(409, "Coupon exceeds the proposed platform-funded discount cap for this service")
    return {
        "listed_amount_paise": gross,
        "discount_paise": discount,
        "projected_customer_amount_paise": gross - discount,
        "proposed_gross_commission_paise": platform,
        "proposed_partner_share_paise": share["partner_paise"],
        "proposed_net_commission_paise": platform - discount,
        "quote_only": True, "redeemable": False,
        "booking_created": False, "payment_created": False,
        "funding_policy": "platform_funded_projection_pending_approval"
    }

def install(router, db_getter, auth, document_id):
    def private(response):
        response.headers["Cache-Control"] = "no-store"

    @router.get("/coupons/capability")
    async def capability(response: Response, user: dict = Depends(auth)):
        private(response)
        require_role(user, "customer")
        # No membership lookup when feature is disabled.
        plan = await active_plan(db_getter(), user["sub"]) if enabled() else None
        return {"quote_enabled": bool(enabled() and plan), "paid_membership_required": True, "redeem_enabled": False}

    @router.get("/admin/coupons")
    async def list_codes(response: Response, user: dict = Depends(auth)):
        private(response)
        require_role(user, "admin")
        require_enabled()
        rows = await db_getter().coupon_quotes.find({}).sort("created_at", -1).limit(100).to_list(100)
        return {"quote_only": True, "coupons": [view(row) for row in rows]}

    @router.post("/admin/coupons", status_code=201)
    async def create(data: CouponCreate, response: Response, user: dict = Depends(auth)):
        private(response)
        require_role(user, "admin")
        require_enabled()
        row = data.model_dump(mode="json")
        row.update(_id=data.code, expires_at=data.expires_at.astimezone(timezone.utc).isoformat(),
                   active=False, created_at=now().isoformat(), created_by=str(user["sub"]))
        try:
            await db_getter().coupon_quotes.insert_one(row)
        except DuplicateKeyError:
            raise HTTPException(409, "Coupon code already exists")
        return view(row)

    @router.post("/admin/coupons/{code}/activate")
    async def activate(code: str, data: Activate, response: Response, user: dict = Depends(auth)):
        private(response)
        require_role(user, "admin")
        require_enabled()
        try: code=code_value(code)
        except ValueError: raise HTTPException(422,"Invalid coupon code")
        db=db_getter()
        row = await db.coupon_quotes.find_one({"_id":code})
        if not row or row["expires_at"] <= now().isoformat():
            raise HTTPException(409, "Coupon unavailable or expired")
        await db.coupon_quotes.update_one({"_id":code,"active":False},
            {"$set":{"active":True,"activated_at":now().isoformat(),"activated_by":str(user["sub"])}})
        latest=await db.coupon_quotes.find_one({"_id":code})
        return view(latest)

    @router.post("/admin/coupons/{code}/deactivate")
    async def deactivate(code: str, data: Deactivate, response: Response, user: dict = Depends(auth)):
        private(response)
        require_role(user, "admin")
        require_enabled()
        try: code=code_value(code)
        except ValueError: raise HTTPException(422,"Invalid coupon code")
        db=db_getter()
        row=await db.coupon_quotes.find_one({"_id":code})
        if not row: raise HTTPException(404,"Coupon unavailable")
        await db.coupon_quotes.update_one({"_id":code},{"$set":{"active":False,"deactivated_at":now().isoformat(),"deactivated_by":str(user["sub"])}})
        return view(await db.coupon_quotes.find_one({"_id":code}))

    @router.post("/coupons/quote")
    async def quote(data: QuoteRequest, response: Response, user: dict = Depends(auth)):
        private(response)
        require_role(user, "customer")
        require_enabled()
        db=db_getter()
        customer=str(user["sub"])
        await ensure_no_pending_request(db,customer)
        plan=await active_plan(db,customer)
        if not plan:
            raise HTTPException(403, "An eligible active paid membership is required")
        # Coupon validation never reserves or increments a use. Existing recorded
        # committed uses are consulted; future checkout must atomically consume.
        row=await db.coupon_quotes.find_one({"_id":data.code,"active":True})
        if (not row or row.get("expires_at","") <= now().isoformat()
            or row.get("audience") not in ("paid",plan)):
            raise HTTPException(409, "Coupon is unavailable, expired, or not eligible")
        max_uses=row.get("max_uses")
        if type(max_uses) is not int or max_uses < 1:
            raise HTTPException(409,"Coupon cannot be quoted")
        uses=db.coupon_redemptions
        if (await uses.count_documents({"coupon_code":data.code,"status":"redeemed"}) >= max_uses
            or await uses.find_one({"coupon_code":data.code,"customer_id":customer,"status":"redeemed"},{"_id":1})):
            raise HTTPException(409,"Coupon usage limit reached")
        service=await db.services.find_one({"_id":document_id(data.service_id)})
        if not service or not service.get("is_active",True):
            raise HTTPException(404,"Service unavailable")
        await ensure_no_pending_request(db,service["provider_id"],provider=True)
        await provider_access.require_active_approved(db,service["provider_id"],customer_context=True)
        gross=expected_amount(service.get("price"))
        return {"code":row["code"],"service_id":str(service["_id"]),
                "expires_at":row["expires_at"],**projection(gross,row)}
