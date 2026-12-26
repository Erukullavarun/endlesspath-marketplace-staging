"""Fixed-value Elite QA reward milestones. No claim is a transfer or prize draw."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional
import os
from fastapi import APIRouter, Depends, HTTPException, Response
from pymongo.errors import DuplicateKeyError
import cash_booking
import account_deletion

COLLECTION = "loyalty_reward_ledgers"
BLOCK_SIZE = 6
MAX_BOOKINGS = 1200
ALLOWED_AMOUNTS = {500, 1000, 2000}
BAD_MARKERS = ("refund_status", "refund_id", "refunded_at", "refunded_amount_paise",
               "dispute_status", "dispute_id", "disputed_at", "chargeback_status",
               "chargeback_id", "reconciliation_issue")

def now():
    return datetime.now(timezone.utc)

def stamp(raw):
    if not isinstance(raw, str):
        return None
    try:
        t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except ValueError:
        return None

def amount_setting():
    raw = os.getenv("ENDLESSPATH_LOYALTY_REWARD_PAISE", "1000")
    return int(raw) if raw in {"500", "1000", "2000"} else None

def mode_enabled():
    return (os.getenv("ENDLESSPATH_LOYALTY_QA_ENABLED") == "1"
            and os.getenv("STAGING_MODE") == "1"
            and os.getenv("ENDLESS_PATH_DEPLOYMENT") == "preview"
            and amount_setting() in ALLOWED_AMOUNTS)

async def active_entitlement(db, customer_id):
    # Membership worker owns proof. Missing/disabled module must grant nothing.
    try:
        import membership
    except ImportError:
        return None
    return await membership.active_entitlement(db, customer_id)

async def elite_period(db, customer_id):
    if not mode_enabled() or await account_deletion.pending(db, customer_id):
        return None
    record = await active_entitlement(db, customer_id)
    if not record or record.get("plan_type") != "elite":
        return None
    start, end = stamp(record.get("start_date")), stamp(record.get("end_date"))
    if not start or not end or not start <= now() < end:
        return None
    return {"start_date": start.isoformat(), "end_date": end.isoformat()}

def no_refund_or_dispute(row):
    return all(row.get(k) in (None, False, 0, "", "none", "not_refunded", "not_disputed") for k in BAD_MARKERS)

def positive_paise(price):
    try:
        raw = Decimal(str(price)) * 100
        if not raw.is_finite() or raw != raw.to_integral_value() or not 0 < raw <= cash_booking.MAX_CASH_PAISE:
            return None
        return int(raw)
    except (InvalidOperation, ValueError, TypeError):
        return None

async def eligible_booking(db, b, customer_id, period=None):
    completed = stamp(b.get("completed_at"))
    if (b.get("customer_id") != customer_id or b.get("status") != "completed"
            or not completed or completed > now() or not no_refund_or_dispute(b)):
        return False
    if period and not stamp(period["start_date"]) <= completed < stamp(period["end_date"]):
        return False
    amount = positive_paise(b.get("price"))
    if not amount:
        return False
    if b.get("payment_mode") == "cash":
        if (b.get("payment_status") not in (cash_booking.ACKNOWLEDGED, cash_booking.RECONCILED)
                or b.get("cash_expected_amount_paise") != amount
                or any(b.get(k) is not None for k in cash_booking.PAYMENT_LINK_KEYS)
                or await cash_booking.linked_payment(db,b)):
            return False
        report, ack = b.get("cash_provider_report"), b.get("cash_customer_acknowledgement")
        if not b.get("provider_id") or not cash_booking.event_matches(report,b["provider_id"],amount) or not cash_booking.event_matches(ack,customer_id,amount,"confirm"):
            return False
        if (not stamp(report.get("at")) or not stamp(ack.get("at"))
                or not completed <= stamp(report["at"]) <= stamp(ack["at"]) <= now()):
            return False
        if b["payment_status"] == cash_booking.RECONCILED:
            reconciled=b.get("cash_admin_reconciliation")
            if (not isinstance(reconciled,dict) or not reconciled.get("actor_id")
                    or reconciled.get("amount_paise")!=amount or not stamp(reconciled.get("at"))
                    or not stamp(ack["at"])<=stamp(reconciled["at"])<=now()):
                return False
        return True
    if b.get("payment_mode") != "cashfree_production" or b.get("payment_status") != "paid":
        return False  # Sandbox or unverified/manual legacy 'paid' never qualifies.
    key=b.get("payment_order_id")
    if not isinstance(key,str) or not key or b.get("payment_amount_paise") != amount:
        return False
    order=await db.cashfree_live_orders.find_one({"_id":key,"user_id":customer_id,"mode":"production","kind":"booking","status":"fulfilled"})
    if not order or not no_refund_or_dispute(order):
        return False
    paid_at=stamp(order.get("verified_paid_at"))
    original=order.get("booking") or {}
    return bool(paid_at and paid_at<=completed and str(order.get("reference"))==str(b["_id"])
                and order.get("amount_paise")==amount and original.get("customer_id")==customer_id
                and original.get("service_id")==b.get("service_id") and original.get("provider_id")==b.get("provider_id"))

async def completed_eligible(db, customer_id, period):
    query={"customer_id":customer_id,"status":"completed","completed_at":{"$ne":None}}
    records=await db.bookings.find(query).sort([("completed_at",1),("_id",1)]).to_list(MAX_BOOKINGS+1)
    if len(records)>MAX_BOOKINGS:
        raise HTTPException(409,"Reward history needs operator review before additional milestones can be checked")
    seen=set()
    available=[]
    for b in records:
        ident=str(b["_id"])
        if ident in seen:continue
        seen.add(ident)
        if await eligible_booking(db,b,customer_id,period):
            available.append((b["_id"],ident))
    return available

async def reward_valid(db, reward, customer_id):
    if len(reward.get("booking_ids",[]))!=BLOCK_SIZE or len(set(map(str,reward["booking_ids"])))!=BLOCK_SIZE:
        return False
    for booking_id in reward["booking_ids"]:
        booking=await db.bookings.find_one({"_id":booking_id,"customer_id":customer_id})
        if not booking or not await eligible_booking(db,booking,customer_id,reward["period"]):
            return False
    return True

async def fetch_ledger(db, customer_id):
    return await db[COLLECTION].find_one({"_id":customer_id})

def public_reward(award, eligible):
    return {"id":award["id"],"amount_paise":award["amount_paise"],
            "status":award["status"] if eligible else "on_hold",
            "issued_at":award["issued_at"],"revealed_at":award.get("revealed_at"),
            "payout_transferred":False}

def disabled():
    return {"enabled":False,"payout_enabled":False}

async def sync(db, customer_id):
    period=await elite_period(db,customer_id)
    if not period:return disabled()
    # Read-only discovery + per-customer CAS makes each block and booking
    # membership unique, even simultaneous refreshes; no ledger migration.
    for _ in range(5):
        old=await fetch_ledger(db,customer_id)
        awards=list(old.get("rewards",[])) if old else []
        used={str(i) for a in awards for i in a["booking_ids"]}
        candidates=[(raw,ident) for raw,ident in await completed_eligible(db,customer_id,period) if ident not in used]
        new=list(awards)
        for offset in range(0,len(candidates)-BLOCK_SIZE+1,BLOCK_SIZE):
            group=candidates[offset:offset+BLOCK_SIZE]
            new.append({"id":f"milestone-{len(new)+1}","booking_ids":[raw for raw,_ in group],
                        "period":period,"amount_paise":amount_setting(),"status":"issued",
                        "issued_at":now().isoformat()})
        if await elite_period(db,customer_id)!=period:
            return disabled()
        if len(new)!=len(awards):
            # No financial transfer ever; cross-collection changes are
            # rechecked on every view/reveal and block pending payout.
            if old:
                result=await db[COLLECTION].update_one({"_id":customer_id,"version":old["version"]},
                    {"$set":{"rewards":new},"$inc":{"version":1}})
                if not result.modified_count:continue
            else:
                try:
                    await db[COLLECTION].insert_one({"_id":customer_id,"version":1,"rewards":new})
                except DuplicateKeyError:continue
            awards=new
        cards=[public_reward(a,await reward_valid(db,a,customer_id)) for a in awards]
        return {"enabled":True,"block_size":BLOCK_SIZE,"progress":len(candidates)%BLOCK_SIZE,
                "reward_amount_paise":amount_setting(),"payout_enabled":False,"qa_only":True,"rewards":cards}
    raise HTTPException(409,"Reward history changed; refresh and retry")

async def reveal(db, customer_id, reward_id):
    period=await elite_period(db,customer_id)
    if not period:raise HTTPException(403,"An active eligible Elite entitlement is required")
    for _ in range(5):
        ledger=await fetch_ledger(db,customer_id)
        award=next((a for a in ledger["rewards"] if a["id"]==reward_id),None) if ledger else None
        if not award:raise HTTPException(404,"Reward not found")
        valid=await reward_valid(db,award,customer_id)
        if not valid:raise HTTPException(409,"Milestone is on hold for review")
        if award["status"]=="payout_pending":
            return public_reward(award,True)
        if award["status"]!="issued":raise HTTPException(409,"Milestone is on hold for review")
        if await elite_period(db,customer_id)!=period:raise HTTPException(403,"Active Elite entitlement required")
        updated=dict(award,status="payout_pending",revealed_at=now().isoformat())
        result=await db[COLLECTION].update_one({"_id":customer_id,"version":ledger["version"]},
            {"$set":{"rewards":[updated if a["id"]==reward_id else a for a in ledger["rewards"]]},"$inc":{"version":1}})
        if not result.modified_count:continue
        return public_reward(updated,await reward_valid(db,updated,customer_id))
    raise HTTPException(409,"Reward history changed; refresh and retry")

def create_router(db_get, get_user):
    router=APIRouter()
    def customer(user):
        if user.get("role")!="customer":raise HTTPException(403,"Customer access required")
        return user["sub"]
    @router.post("/loyalty/milestones/sync")
    async def sync_route(response:Response,user:dict=Depends(get_user)):
        response.headers["Cache-Control"]="no-store"
        return await sync(db_get(),customer(user))
    @router.post("/loyalty/milestones/{reward_id}/reveal")
    async def reveal_route(reward_id:str,response:Response,user:dict=Depends(get_user)):
        response.headers["Cache-Control"]="no-store"
        if not reward_id.startswith("milestone-") or len(reward_id)>30:
            raise HTTPException(404,"Reward not found")
        return await reveal(db_get(),customer(user),reward_id)
    return router
