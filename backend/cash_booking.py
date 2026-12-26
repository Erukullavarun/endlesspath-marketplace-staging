"""Manual pay-at-service bookkeeping; never payment gateway verification or settlement."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from bson import ObjectId
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

MAX_CASH_PAISE = 1_000_000_000
PAYMENT_LINK_KEYS = ("payment_order_id", "payment_id", "cashfree_order_id")
DUE = "cash_due"
REPORTED = "cash_reported"
ACKNOWLEDGED = "cash_acknowledged"
DISPUTED = "cash_disputed"
RECONCILED = "cash_reconciled_record"
CANCELLED = "cash_cancelled"

class CashAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_paise: StrictInt = Field(gt=0, le=MAX_CASH_PAISE)

class CashAcknowledgement(CashAmount):
    decision: Literal["confirm", "dispute"]

def now():
    return datetime.now(timezone.utc).isoformat()

def document_id(value):
    return ObjectId(value) if isinstance(value, str) and ObjectId.is_valid(value) else value

def expected_amount(price):
    try:
        amount = Decimal(str(price)) * 100
        if not amount.is_finite() or amount != amount.to_integral_value() or not 0 < amount <= MAX_CASH_PAISE:
            raise ValueError()
        return int(amount)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise HTTPException(422, "Cash requires a positive price with at most two decimal places and within the supported limit")

def creation_fields(price):
    return {"payment_mode": "cash", "payment_status": DUE, "cash_expected_amount_paise": expected_amount(price)}

async def linked_payment(db, booking):
    ident = booking["_id"]
    refs = [ident, str(ident)]
    query = {"$or": [
        {"booking_id": {"$in": refs}}, {"reference_id": {"$in": refs}},
        {"reference": {"$in": refs}}, {"booking.id": {"$in": refs}},
        {"booking._id": {"$in": refs}},
    ]}
    for name in ("payments", "cashfree_orders", "cashfree_live_orders"):
        if await db[name].find_one(query, {"_id": 1}):
            return True
    return False

def public_record(booking):
    return {
        "booking_id": str(booking["_id"]),
        "payment_mode": "cash",
        "payment_status": booking["payment_status"],
        "cash_expected_amount_paise": booking["cash_expected_amount_paise"],
        "cash_verified": False,
        "payout_created": False,
        "message": {
            DUE: "Cash is due directly to the service partner.",
            REPORTED: "Partner reported cash collected. Customer confirmation is pending.",
            ACKNOWLEDGED: "Customer acknowledged the partner report. Admin record review is pending.",
            DISPUTED: "Customer disputed the report. Contact support; no payment or refund is verified.",
            RECONCILED: "Admin recorded reconciliation of the two statements. This does not verify cash, earnings or settlement.",
            CANCELLED: "Booking cancelled before cash collection was recorded.",
        }.get(booking["payment_status"], "Manual cash record only."),
    }

async def load(db, booking_id, actor, role, amount):
    if actor["role"] != role:
        raise HTTPException(403, role.capitalize() + " access required")
    booking = await db.bookings.find_one({"_id": document_id(booking_id)})
    if not booking:
        raise HTTPException(404, "Booking not found")
    if role in ("provider", "customer") and booking.get(f"{role}_id") != actor["sub"]:
        raise HTTPException(403, "Not authorized for this booking")
    # Cash is an immutable method selected on creation, not a way to edit
    # gateway payments or convert a legacy booking after the fact.
    if (booking.get("payment_mode") != "cash" or booking.get("status") != "completed"
        or any(booking.get(k) is not None for k in PAYMENT_LINK_KEYS)
        or type(booking.get("cash_expected_amount_paise")) is not int
        or await linked_payment(db, booking)):
        raise HTTPException(409, "Only a completed pay-in-cash booking without a digital payment link can be recorded")
    expected = booking["cash_expected_amount_paise"]
    if expected_amount(booking.get("price")) != expected or amount != expected:
        raise HTTPException(409, "Cash amount must match the booked price; contact support about differences")
    return booking

def event_matches(event, actor_id, amount, decision=None):
    return (isinstance(event, dict) and event.get("actor_id") == actor_id and event.get("amount_paise") == amount
            and (decision is None or event.get("decision") == decision))

def selector(booking, stage, field):
    return {
        "_id": booking["_id"], "status": "completed", "payment_mode": "cash",
        "payment_status": stage, "cash_expected_amount_paise": booking["cash_expected_amount_paise"],
        "price": booking["price"], "customer_id": booking["customer_id"], "provider_id": booking["provider_id"],
        **{k: None for k in PAYMENT_LINK_KEYS}, field: {"$exists": False},
    }

async def update(db, booking, actor, role, stage, field, new_status, event, extra=None):
    """Single booking document CAS, with harmless matching retry after a race."""
    query = selector(booking, stage, field)
    if extra:
        query.update(extra)
    result = await db.bookings.update_one(query, {"$set": {"payment_status": new_status, field: event}})
    current = await load(db, str(booking["_id"]), actor, role, event["amount_paise"])
    if not result.modified_count and not event_matches(current.get(field), actor["sub"], event["amount_paise"], event.get("decision")):
        raise HTTPException(409, "Cash record changed; refresh and retry")
    return public_record(current)

async def report(db, booking_id, data, actor):
    b = await load(db, booking_id, actor, "provider", data.amount_paise)
    event = {"actor_id": actor["sub"], "amount_paise": data.amount_paise, "at": now()}
    if event_matches(b.get("cash_provider_report"), actor["sub"], data.amount_paise):
        return public_record(b)
    if b.get("payment_status") != DUE or "cash_provider_report" in b:
        raise HTTPException(409, "Cash collection was already recorded or is not due")
    return await update(db, b, actor, "provider", DUE, "cash_provider_report", REPORTED, event,
        {"cash_customer_acknowledgement": {"$exists": False}, "cash_admin_reconciliation": {"$exists": False}})

async def acknowledge(db, booking_id, data, actor):
    b = await load(db, booking_id, actor, "customer", data.amount_paise)
    if event_matches(b.get("cash_customer_acknowledgement"), actor["sub"], data.amount_paise, data.decision):
        return public_record(b)
    if b.get("payment_status") != REPORTED or "cash_customer_acknowledgement" in b:
        raise HTTPException(409, "Only a reported cash collection can be acknowledged once")
    report = b.get("cash_provider_report")
    if not event_matches(report, b["provider_id"], data.amount_paise):
        raise HTTPException(409, "Partner report is missing or inconsistent; contact support")
    event = {"actor_id": actor["sub"], "amount_paise": data.amount_paise, "decision": data.decision, "at": now()}
    status = ACKNOWLEDGED if data.decision == "confirm" else DISPUTED
    return await update(db, b, actor, "customer", REPORTED, "cash_customer_acknowledgement", status, event,
        {"cash_provider_report": report, "cash_admin_reconciliation": {"$exists": False}})

async def reconcile(db, booking_id, data, actor):
    b = await load(db, booking_id, actor, "admin", data.amount_paise)
    if event_matches(b.get("cash_admin_reconciliation"), actor["sub"], data.amount_paise):
        return public_record(b)
    if b.get("payment_status") != ACKNOWLEDGED or "cash_admin_reconciliation" in b:
        raise HTTPException(409, "Only a customer-acknowledged report can be recorded as reconciled; disputes require support")
    report = b.get("cash_provider_report")
    ack = b.get("cash_customer_acknowledgement")
    if not event_matches(report, b["provider_id"], data.amount_paise) or not event_matches(ack, b["customer_id"], data.amount_paise, "confirm"):
        raise HTTPException(409, "The two statements do not match; contact support")
    event = {"actor_id": actor["sub"], "amount_paise": data.amount_paise, "at": now()}
    return await update(db, b, actor, "admin", ACKNOWLEDGED, "cash_admin_reconciliation", RECONCILED, event,
        {"cash_provider_report": report, "cash_customer_acknowledgement": ack})
