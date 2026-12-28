"""Account deletion *requests*. Deliberately no deletion or session/client changes.

Existing financial history remains intact; administrative processing is not yet
implemented. Only an authenticated, reverified account holder can submit/withdraw.
"""
from datetime import datetime, timezone, timedelta
from typing import Literal
from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument
import time

TERMINAL_BOOKING = ("completed", "cancelled", "rejected")
PENDING = "requested"
REAUTH_WINDOW_SECONDS = 10 * 60
REAUTH_ATTEMPT_LIMIT = 8

class ShowIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=72)
    confirmation: Literal["REQUEST_ACCOUNT_DELETION"]

class WithdrawIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=72)
    confirmation: Literal["WITHDRAW_ACCOUNT_DELETION"]

def now():
    return datetime.now(timezone.utc).isoformat()

async def pending(db, account_id):
    return await db.account_deletion_requests.find_one({"_id": str(account_id), "status": PENDING}, {"_id": 1})

async def ensure_no_pending_request(db, account_id, *, provider=False):
    if await pending(db, account_id):
        message = "Service provider is unavailable" if provider else "New commitments are paused while your account deletion request is pending. Existing obligations can still be settled."
        raise HTTPException(409, message)

async def eligible_provider_ids(db, approved):
    from provider_access import eligible_ids
    approved=await eligible_ids(db, approved)
    if not approved:
        return []
    unavailable = set(await db.account_deletion_requests.distinct("_id", {"status": PENDING, "_id": {"$in": approved}}))
    return [account_id for account_id in approved if account_id not in unavailable]

async def blockers(db, account_id):
    """Current known obligations only; an empty result never authorizes deletion."""
    items = []
    ids = {"$or": [{"customer_id": account_id}, {"provider_id": account_id}]}
    if await db.bookings.find_one({**ids, "status": {"$nin": list(TERMINAL_BOOKING)}}, {"_id": 1}):
        items.append("active_booking")
    if await db.bookings.find_one({**ids, "payment_mode": "cash", "payment_status": {"$nin": ["cash_cancelled", "cash_reconciled_record"]}}, {"_id": 1}):
        items.append("unresolved_cash_record")
    if await db.cashfree_orders.find_one({"$or": [{"user_id": account_id}, {"booking.provider_id": account_id}], "status": {"$nin": ["fulfilled", "closed"]}}, {"_id": 1}):
        items.append("unresolved_checkout")
    # Production orders are deliberately held in a different ledger. Treat every
    # unrecognized/nonterminal state as unresolved, including malformed rows.
    live_actor = {"$or": [{"user_id": account_id}, {"booking.provider_id": account_id}]}
    if await db.cashfree_live_orders.find_one({**live_actor, "status": {"$nin": ["fulfilled", "closed"]}}, {"_id": 1}):
        items.append("unresolved_live_checkout")
    # No trusted settlement/refund processor exists in this candidate. Captured or
    # amount-mismatch orders must remain under review even if the booking completed.
    if await db.cashfree_live_orders.find_one({**live_actor, "status": {"$in": ["paid_verified", "fulfilling", "paid_pending_review", "payment_mismatch_review", "fulfilled"]}}, {"_id": 1}):
        items.append("live_payment_reconciliation")
    if await db.payments.find_one({"user_id": account_id, "status": {"$nin": ["success", "failed"]}}, {"_id": 1}):
        items.append("unresolved_payment")
    # Successful legacy payment not paired with its eventual subscription still needs review.
    paid = db.payments.find({"user_id": account_id, "status": "success", "purpose": "subscription"}, {"payment_id": 1})
    async for payment in paid:
        if not payment.get("payment_id") or not await db.subscriptions.find_one({"user_id": account_id, "payment_id": payment["payment_id"]}, {"_id": 1}):
            items.append("payment_fulfilment_review")
            break
    # Missing end date treated conservatively: a still-active unknown subscription needs review.
    if await db.subscriptions.find_one({"user_id": account_id, "is_active": True, "$or": [{"end_date": {"$gte": now()}}, {"end_date": {"$exists": False}}, {"end_date": None}]}, {"_id": 1}):
        items.append("active_subscription")
    return items

async def status_view(db, account_id):
    row = await db.account_deletion_requests.find_one({"_id": account_id}, {"status": 1, "requested_at": 1, "withdrawn_at": 1})
    result = {"status": row.get("status", "not_requested") if row else "not_requested", "deletion_completed": False, "finalisation_available": False, "known_blockers": await blockers(db, account_id)}
    if row and row.get("requested_at"):
        result["requested_at"] = row["requested_at"]
    if row and row.get("withdrawn_at"):
        result["withdrawn_at"] = row["withdrawn_at"]
    return result

async def consume_reverification_attempt(db, account_id):
    """Atomic per-account fixed-window gate before the costly password check.

    Counts every request/withdraw re-verification, including success. TTL limits
    retention of the internal account ID/count; no password, OTP, or IP is stored.
    A fixed window permits bursts across the boundary, so production abuse/load
    acceptance remains separate. No account closure is performed.
    """
    bucket = int(time.time()) // REAUTH_WINDOW_SECONDS
    ident = f"{account_id}:{bucket}"
    expiry = datetime.fromtimestamp((bucket + 1) * REAUTH_WINDOW_SECONDS, timezone.utc) + timedelta(seconds=60)
    selector = {"_id": ident}
    changes = {"$inc": {"attempts": 1}, "$setOnInsert": {"expires_at": expiry}}
    try:
        row = await db.account_deletion_reauth_limits.find_one_and_update(selector, changes, upsert=True, return_document=ReturnDocument.AFTER)
    except DuplicateKeyError:
        row = await db.account_deletion_reauth_limits.find_one_and_update(selector, changes, return_document=ReturnDocument.AFTER)
    if not row or row.get("attempts", REAUTH_ATTEMPT_LIMIT + 1) > REAUTH_ATTEMPT_LIMIT:
        retry = max(1, (bucket + 1) * REAUTH_WINDOW_SECONDS - int(time.time()))
        raise HTTPException(429, "Too many identity verification attempts. Try again later.", headers={"Retry-After": str(retry)})

async def record_request(db, account_id, role):
    stamp = now()
    try:
        await db.account_deletion_requests.update_one({"_id": account_id}, {"$setOnInsert": {"status": PENDING, "requested_at": stamp, "role": role}}, upsert=True)
    except DuplicateKeyError:
        # Existing request (simultaneous duplicate) is idempotent.
        pass
    await db.account_deletion_requests.update_one({"_id": account_id, "status": "withdrawn"}, {"$set": {"status": PENDING, "requested_at": stamp}, "$unset": {"withdrawn_at": ""}})
    # Request is already durable. Remove location while preserving all financial/history records.
    # If cleanup fails, reads/updates remain fenced until a withdrawal retry can clean it.
    try:
        from booking_tracking import revoke_account
        await revoke_account(db, account_id)
    except Exception:
        # No coordinates or identifiers in logs; request remains recorded.
        pass

async def withdraw_request(db, account_id):
    # Do not let a failed cleanup revive a stale location on withdrawal.
    if await pending(db,account_id):
        from booking_tracking import revoke_account
        try:
            await revoke_account(db,account_id)
        except Exception:
            raise HTTPException(503,"Cannot safely restore location permissions yet. Please retry.")
    await db.account_deletion_requests.update_one({"_id": account_id, "status": PENDING}, {"$set": {"status": "withdrawn", "withdrawn_at": now()}})

def install(router, db_getter, auth, verify_password, document_id):
    import deletion_otp
    deletion_otp.install(router,db_getter,auth,document_id,record_request,withdraw_request,status_view,pending)
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store"

    def self_service(user):
        if user.get("role") not in ("customer", "provider"):
            raise HTTPException(403, "Self-service account deletion requests are for customer and provider accounts.")
        return str(user["sub"])

    async def reverify(db, user, password):
        account_id = self_service(user)
        if await deletion_otp.phone_only(db,user,document_id):
            raise HTTPException(403,"Use fresh SMS verification for this request.")
        await consume_reverification_attempt(db, account_id)
        row = await db.users.find_one({"_id": document_id(account_id)}, {"password": 1, "is_active": 1})
        # Length is checked in bytes because bcrypt uses a bounded byte input.
        if not row or not row.get("is_active", True) or len(password.encode("utf-8")) > 72 or not verify_password(password, row.get("password")):
            raise HTTPException(403, "Unable to verify your identity. Check your credentials and try again.")
        return account_id

    @router.get("/auth/account-deletion")
    async def deletion_status(response: Response, user: dict = Depends(auth)):
        no_cache(response)
        db=db_getter()
        result=await status_view(db,self_service(user))
        result.update(await deletion_otp.capabilities(db,user,document_id))
        return result

    @router.post("/auth/account-deletion", status_code=202)
    async def request_deletion(data: ShowIntent, response: Response, user: dict = Depends(auth)):
        no_cache(response)
        db = db_getter()
        account_id = await reverify(db, user, data.password)
        await record_request(db, account_id, user["role"])
        return await status_view(db, account_id)

    @router.post("/auth/account-deletion/withdraw")
    async def withdraw_deletion(data: WithdrawIntent, response: Response, user: dict = Depends(auth)):
        no_cache(response)
        db = db_getter()
        account_id = await reverify(db, user, data.password)
        await withdraw_request(db, account_id)
        return await status_view(db, account_id)

    @router.get("/admin/account-deletion/requests")
    async def deletion_queue(response: Response, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100), user: dict = Depends(auth)):
        if user.get("role") != "admin":
            raise HTTPException(403, "Admin access required")
        no_cache(response)
        db = db_getter()
        query = {"status": PENDING}
        rows = await db.account_deletion_requests.find(query, {"requested_at": 1, "role": 1}).sort([("requested_at", 1), ("_id", 1)]).skip(offset).limit(limit).to_list(limit)
        total = await db.account_deletion_requests.count_documents(query)
        return {"requests": [{"account_id": row["_id"], "role": row.get("role"), "requested_at": row["requested_at"], "known_blockers": await blockers(db, row["_id"]), "deletion_completed": False, "finalisation_available": False} for row in rows], "offset": offset, "total": total}


    @router.get("/admin/account-deletion/requests/{account_id}/inventory")
    async def deletion_inventory(account_id: str, response: Response, user: dict = Depends(auth)):
        if user.get("role") != "admin":
            raise HTTPException(403, "Admin access required")
        no_cache(response)
        db = db_getter()
        row = await db.account_deletion_requests.find_one({"_id": account_id, "status": PENDING}, {"role": 1})
        if not row or row.get("role") not in ("customer", "provider"):
            raise HTTPException(404, "Pending deletion request not found")
        from deletion_inventory import inventory
        result = await inventory(db, account_id, row["role"])
        # Request could be withdrawn while counts are read. Never return a
        # stale inventory for an account that no longer has a pending request.
        result["known_blockers"] = await blockers(db, account_id)
        if not await pending(db, account_id):
            raise HTTPException(409, "Deletion request changed; refresh the queue")
        return result
