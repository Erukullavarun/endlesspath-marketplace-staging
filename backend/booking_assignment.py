"""Opt-in, pending/unpaid booking assignment; no paid booking is reassigned.
Single-document compare-and-set protects booking transitions. Service, payment,
and account eligibility checks span collections and need production transaction QA.
"""
from datetime import datetime, timezone
import math
from fastapi import HTTPException
from bson import ObjectId

SCOPE_FIELDS = ("title", "description", "category_id", "category_name", "price", "duration_minutes", "location")
PAYMENT_KEYS = ("payment_order_id", "payment_mode", "payment_id", "cashfree_order_id")
MAX_ASSIGNMENTS = 100

def document_id(value):
    return ObjectId(value) if isinstance(value, str) and ObjectId.is_valid(value) else value

def snapshot(service):
    if not isinstance(service, dict) or any(k not in service for k in SCOPE_FIELDS):
        return None
    data = {key: service[key] for key in SCOPE_FIELDS}
    if any(not isinstance(data[k], str) or not data[k] for k in SCOPE_FIELDS if k not in ("price", "duration_minutes")):
        return None
    price, duration = data["price"], data["duration_minutes"]
    if (type(price) not in (float, int) or not math.isfinite(price) or price < 0 or type(duration) is not int or not 0 < duration <= 1440):
        return None
    return data

def future_booking(booking, now=None):
    try:
        scheduled = datetime.fromisoformat(booking["scheduled_date"].replace("Z", "+00:00"))
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)
        return scheduled > (now or datetime.now(timezone.utc))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False

def basic_eligible(booking):
    scope = snapshot(booking.get("assignment_service_snapshot"))
    version = booking.get("assignment_version")
    return bool(
        booking.get("status") == "pending"
        and booking.get("payment_status") == "unpaid"
        and all(booking.get(key) is None for key in PAYMENT_KEYS)
        and booking.get("allow_partner_reassignment") is True
        and isinstance(booking.get("provider_id"), str) and booking["provider_id"]
        and type(version) is int and 0 <= version < MAX_ASSIGNMENTS
        and scope and booking.get("service_title") == scope["title"]
        and booking.get("price") == scope["price"]
        and future_booking(booking)
    )

async def payment_linked(db, booking):
    ident = booking["_id"]
    refs = [ident, str(ident)]
    query = {"$or": [
        {"booking_id": {"$in": refs}},
        {"reference_id": {"$in": refs}},
        {"reference": {"$in": refs}},
        {"booking.id": {"$in": refs}},
        {"booking._id": {"$in": refs}},
    ]}
    # Include both old and new checkout collections, even if not yet
    # installed. Fail closed on any record linked to this booking.
    for name in ("payments", "cashfree_orders", "cashfree_live_orders"):
        if await db[name].find_one(query, {"_id": 1}):
            return True
    return False

async def eligible_booking(db, booking):
    if not basic_eligible(booking) or await payment_linked(db, booking):
        return False
    customer_id = booking.get("customer_id")
    if not isinstance(customer_id, str) or not customer_id:
        return False
    # Preserve request-only deletion pause: do not allocate a new partner
    # while the customer is winding down existing commitments.
    return not await db.account_deletion_requests.find_one({"_id": customer_id, "status": "requested"}, {"_id": 1})

async def eligible_partner(db, service):
    if not service or service.get("is_active") is not True:
        return None
    provider_id = service.get("provider_id")
    if not isinstance(provider_id, str) or not provider_id:
        return None
    profile = await db.provider_profiles.find_one({"user_id": provider_id, "status": "approved"}, {"_id": 1})
    if not profile:
        return None
    user = await db.users.find_one({"_id": document_id(provider_id), "role": "provider", "is_active": True}, {"full_name": 1})
    if not user or not isinstance(user.get("full_name"), str) or not user["full_name"]:
        return None
    # Same account closure state and collection as account_deletion.py in
    # the combined candidate. Querying an absent collection is harmless.
    if await db.account_deletion_requests.find_one({"_id": provider_id, "status": "requested"}, {"_id": 1}):
        return None
    return user

def equivalent(service, booking):
    scope = snapshot(booking.get("assignment_service_snapshot"))
    return scope is not None and snapshot(service) == scope

def require_assignable():
    raise HTTPException(409, "Booking is not eligible for partner assignment. Refresh and check consent, booking status, schedule and payment.")

async def load_assignable(db, booking_id):
    booking = await db.bookings.find_one({"_id": document_id(booking_id)})
    if not booking:
        raise HTTPException(404, "Booking not found")
    if not await eligible_booking(db, booking):
        require_assignable()
    return booking

async def list_options(db, booking_id):
    booking = await load_assignable(db, booking_id)
    scope = booking["assignment_service_snapshot"]
    query = {**scope, "is_active": True, "provider_id": {"$ne": booking["provider_id"]}}
    services = await db.services.find(query).to_list(100)
    options = []
    for service in services:
        partner = await eligible_partner(db, service)
        if partner:
            options.append({
                "target_service_id": str(service["_id"]),
                "provider_id": service["provider_id"],
                "provider_name": partner["full_name"],
                "service_title": service["title"],
            })
    options.sort(key=lambda x: (x["provider_name"].casefold(), x["target_service_id"]))
    return {
        "booking_id": str(booking["_id"]),
        "expected_provider_id": booking["provider_id"],
        "expected_assignment_version": booking["assignment_version"],
        "options": options,
    }

async def assign(db, booking_id, data, admin_id):
    booking = await load_assignable(db, booking_id)
    if (data.expected_provider_id != booking["provider_id"]
        or data.expected_assignment_version != booking["assignment_version"]):
        raise HTTPException(409, "Booking assignment changed; refresh and retry")
    service = await db.services.find_one({"_id": document_id(data.target_service_id)})
    if not service or not equivalent(service, booking) or service.get("provider_id") == booking["provider_id"]:
        raise HTTPException(409, "Choose an equivalent service from a different eligible partner")
    partner = await eligible_partner(db, service)
    if not partner:
        raise HTTPException(409, "Selected partner is unavailable")
    # Recheck cross-collection payment linkage and future time immediately
    # before the atomic booking change. This does not make cross-collection
    # payment/provider changes transactional.
    if not await eligible_booking(db, booking):
        require_assignable()
    version = booking["assignment_version"]
    now = datetime.now(timezone.utc).isoformat()
    audit = {
        "at": now, "admin_id": admin_id,
        "previous_provider_id": booking["provider_id"], "previous_service_id": booking["service_id"],
        "target_provider_id": service["provider_id"], "target_service_id": str(service["_id"]),
        "version": version + 1,
    }
    selector = {
        "_id": booking["_id"], "status": "pending", "payment_status": "unpaid",
        **{key: None for key in PAYMENT_KEYS},
        "allow_partner_reassignment": True, "provider_id": data.expected_provider_id,
        "assignment_version": data.expected_assignment_version,
        "scheduled_date": booking["scheduled_date"], "service_id": booking["service_id"],
        "assignment_service_snapshot": booking["assignment_service_snapshot"],
        "price": booking["price"], "service_title": booking["service_title"],
    }
    result = await db.bookings.update_one(selector, {
        "$set": {
            "provider_id": service["provider_id"],
            "provider_name": partner["full_name"],
            "service_id": str(service["_id"]),
            "partner_assigned_by_admin": True,
        },
        "$inc": {"assignment_version": 1},
        "$push": {"assignment_audit": audit},
        "$unset": {"provider_location": "", "customer_job_pin": "", "provider_live_location":"", "provider_live_session":"", "tracking_last_sample_at":"", "tracking_last_started_at":""},
    })
    if not result.modified_count:
        raise HTTPException(409, "Booking changed; refresh and retry")
    # A pin was consented for the previous assignment only. Versioned pin reads
    # immediately deny access to stale rows even if physical TTL cleanup fails.
    try:
        await db.booking_job_pins.delete_many({"_id":booking["_id"],"assignment_version":{"$lte":version}})
        await db.booking_tracking_points.delete_many({"booking_id":str(booking["_id"]),"provider_id":booking["provider_id"]})
    except Exception:
        pass
    return {
        "booking_id": str(booking["_id"]), "provider_id": service["provider_id"],
        "provider_name": partner["full_name"], "assignment_version": version + 1,
        "partner_assigned_by_admin": True,
    }

async def recheck_assigned_acceptance(db, booking):
    if booking.get("partner_assigned_by_admin") is not True:
        return
    service = await db.services.find_one({"_id": document_id(booking["service_id"])})
    if (not equivalent(service, booking)
        or not service or service.get("provider_id") != booking.get("provider_id")
        or not await eligible_partner(db, service)):
        raise HTTPException(409, "Assigned service or partner is no longer eligible; ask admin to review the booking")
