"""Matched partner dispatch, isolated non-production QA candidate.

Offers are embedded in a single unpaid booking. A transaction protects the
provider slot and winner CAS; fail closed when transaction support is unavailable.
Real production activation is deliberately prohibited pending integration QA.
"""
from datetime import datetime, timezone, timedelta
from typing import Literal
from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from fastapi import HTTPException, Depends, Response
from pymongo.errors import PyMongoError, DuplicateKeyError
from pymongo import ReturnDocument
import hashlib, json, os, secrets, unicodedata, re
import booking_assignment
import commission
import cashfree_live

CAP = 5
OFFER_TTL = timedelta(minutes=10)
COMMITTED = ["accepted", "on_the_way", "in_progress"]
SCOPE_KEYS = ("title", "description", "category_id", "category_name", "price", "duration_minutes")
PAYMENT_KEYS = booking_assignment.PAYMENT_KEYS

class AvailabilityWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: str = Field(max_length=64)
    end: str = Field(max_length=64)

class DispatchPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepting_requests: StrictBool
    availability: list[AvailabilityWindow] = Field(default_factory=list, max_length=20)

class OfferAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: StrictInt = Field(ge=0, le=100)

def utcnow():
    return datetime.now(timezone.utc)

def oid(value):
    return ObjectId(value) if isinstance(value,str) and ObjectId.is_valid(value) else value

def enabled():
    return (os.environ.get("MATCHED_DISPATCH_QA") == "enabled" and os.environ.get("ENDLESS_PATH_DEPLOYMENT") == "preview" and not cashfree_live.production_context())

def require_enabled():
    if not enabled():
        raise HTTPException(503,"Matched dispatch is not enabled. Select a provider instead.")

def dt(value):
    if not isinstance(value,str):
        raise ValueError("date")
    d = datetime.fromisoformat(value.replace("Z","+00:00"))
    # Keep legacy naive booking times consistent with existing UTC treatment.
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)

def zone(value):
    if not isinstance(value,str) or not value.strip() or len(value)>150:
        return None
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())

def frozen(service):
    full = booking_assignment.snapshot(service)
    if not full or not zone(full["location"]):
        return None
    return {**{k:full[k] for k in SCOPE_KEYS},"zone":zone(full["location"]),"location":full["location"]}

def equivalent(service, scope):
    actual = frozen(service)
    return bool(actual and isinstance(scope,dict) and actual["zone"]==scope.get("zone")
                and all(actual[k]==scope.get(k) for k in SCOPE_KEYS))

def normalized_windows(values, now=None):
    now=now or utcnow()
    out=[]
    for value in values:
        try:
            a,b=dt(value["start"]),dt(value["end"])
        except (KeyError,TypeError,ValueError,OverflowError):
            raise HTTPException(422,"Use valid availability start and end times")
        if a>=b or b<=now or b-a>timedelta(days=31) or b>now+timedelta(days=90):
            raise HTTPException(422,"Availability windows must be future, ordered, and within the next 90 days")
        out.append({"start":a.isoformat(),"end":b.isoformat()})
    return sorted(out,key=lambda x:x["start"])

def covers(profile,start,end):
    if not profile or profile.get("accepting_requests") is not True:
        return False
    for window in profile.get("dispatch_availability",[]):
        try:
            if dt(window["start"])<=start and end<=dt(window["end"]):
                return True
        except (KeyError,TypeError,ValueError,OverflowError):
            continue
    return False

async def transaction(db, action):
    """No fallback to nontransactional writes. Production remains feature-gated."""
    try:
        async with await db.client.start_session() as session:
            return await session.with_transaction(action)
    except HTTPException:
        raise
    except (PyMongoError,NotImplementedError,AttributeError) as e:
        raise HTTPException(503,"Transactional dispatch unavailable; check booking status before retrying with the same request key") from e

async def find_one(coll, query, session=None, projection=None):
    opts={} if session is None else {"session":session}
    return await coll.find_one(query, projection, **opts)

def opts(session):
    return {} if session is None else {"session":session}

async def paused(db, uid, session=None):
    return bool(await find_one(db.account_deletion_requests,{"_id":uid,"status":"requested"},session,{"_id":1}))

async def payment_linked(db,booking,session=None):
    refs=[booking["_id"],str(booking["_id"])]
    query={"$or":[{field:{"$in":refs}} for field in ("booking_id","reference_id","reference","booking.id","booking._id")]}
    return any([bool(await find_one(db[name],query,session,{"_id":1})) for name in ("payments","cashfree_orders","cashfree_live_orders")])

def basic_open(booking,now=None):
    now=now or utcnow()
    try:
        return (booking.get("dispatch_preference")=="matched_partners"
          and booking.get("dispatch_state")=="awaiting_partner" and booking.get("status")=="pending"
          and booking.get("provider_id") is None and booking.get("payment_status")=="unpaid"
          and booking.get("dispatch_credit_state")=="not_charged" and booking.get("payment_mode") is None
          and all(booking.get(k) is None for k in PAYMENT_KEYS)
          and type(booking.get("assignment_version")) is int and 0<=booking["assignment_version"]<100
          and dt(booking["scheduled_date"])>now and dt(booking["dispatch_expires_at"])>now)
    except (KeyError,TypeError,ValueError,OverflowError):
        return False

async def partner(db,service,scope,start,end,session=None):
    if not service or service.get("is_active") is not True or not equivalent(service,scope):
        return None
    pid=service.get("provider_id")
    if not isinstance(pid,str) or not pid:
        return None
    profile=await find_one(db.provider_profiles,{"user_id":pid,"status":"approved"},session)
    user=await find_one(db.users,{"_id":oid(pid),"role":"provider","is_active":True},session,{"full_name":1})
    if not user or not user.get("full_name") or not covers(profile,start,end) or await paused(db,pid,session):
        return None
    if await overlap(db,pid,start,end,None,session):
        return None
    return user

async def overlap(db,pid,start,end,excluded,session=None):
    # Scan committed appointments only. Reject malformed timestamps and
    # conservatively bound a legacy booking's unknown duration to 24 hours.
    query={"provider_id":pid,"status":{"$in":COMMITTED}}
    if excluded is not None: query["_id"]={"$ne":excluded}
    rows=await db.bookings.find(query,{"scheduled_date":1,"dispatch_slot_start":1,"dispatch_slot_end":1,
                                      "assignment_service_snapshot":1},**opts(session)).to_list(1001)
    if len(rows)>1000: return True
    for row in rows:
        try:
            a=dt(row.get("dispatch_slot_start") or row["scheduled_date"])
            if row.get("dispatch_slot_end"):
                b=dt(row["dispatch_slot_end"])
                if b<=a:return True
            else:
                duration=(row.get("assignment_service_snapshot") or {}).get("duration_minutes")
                if type(duration) is not int or not 1<=duration<=1440: duration=1440
                b=a+timedelta(minutes=duration)
            if start<b and a<end:return True
        except (KeyError,TypeError,ValueError,OverflowError):
            return True
    return False

async def lock_slot(db,pid,start,end,booking_id,session,*,matched):
    # All acceptance paths in this enabled candidate write the same provider
    # profile document in the transaction, serializing overlapping claims.
    query={"user_id":pid,"status":"approved"}
    if matched:query["accepting_requests"]=True
    changed=await db.provider_profiles.update_one(query,{"$inc":{"dispatch_slot_guard":1}},**opts(session))
    if not changed.modified_count:raise HTTPException(409,"Provider unavailable")
    if await overlap(db,pid,start,end,booking_id,session):raise HTTPException(409,"Partner has an overlapping commitment")

async def preferences(db,pid,data):
    require_enabled()
    windows=normalized_windows([x.model_dump() for x in data.availability])
    if data.accepting_requests and not windows:raise HTTPException(422,"Provide an availability window before accepting requests")
    if await paused(db,pid):raise HTTPException(409,"Provider unavailable")
    result=await db.provider_profiles.update_one({"user_id":pid,"status":"approved"},
               {"$set":{"accepting_requests":data.accepting_requests,"dispatch_availability":windows},"$inc":{"dispatch_slot_guard":1}})
    if not result.modified_count:raise HTTPException(403,"Approved provider access required")
    return {"accepting_requests":data.accepting_requests,"availability":windows}

async def matched_create(db, data, customer):
    require_enabled()
    if getattr(data,"payment_method",None) is not None or data.allow_partner_reassignment:
        raise HTTPException(422,"Matched dispatch is for unpaid enquiries only")
    if not data.dispatch_request_key:
        raise HTTPException(422,"A unique dispatch request key is required")
    try:
        start=dt(data.scheduled_date)
    except (TypeError,ValueError,OverflowError):
        raise HTTPException(422,"Select a future booking time")
    if start<=utcnow():raise HTTPException(422,"Select a future booking time")
    uid=customer["sub"]
    payload={"service_id":data.service_id,"scheduled_date":start.isoformat(),"notes":data.notes,"service_address":data.service_address}
    fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    booking_id="dispatch_"+hashlib.sha256((uid+"\0"+data.dispatch_request_key).encode()).hexdigest()
    async def work(session):
        existing=await find_one(db.bookings,{"_id":booking_id,"customer_id":uid},session)
        if existing:
            if existing.get("dispatch_request_fingerprint")!=fingerprint:raise HTTPException(409,"Dispatch request key already used for different details")
            return existing
        user=await find_one(db.users,{"_id":oid(uid),"role":"customer","is_active":True},session)
        if not user or await paused(db,uid,session):raise HTTPException(409,"Customer unavailable")
        # No credits are debited until one partner accepts.
        subscription=await find_one(db.subscriptions,{"user_id":uid,"plan_type":{"$in":["monthly","yearly"]},"is_active":True,"end_date":{"$gte":utcnow().isoformat()}},session)
        if not subscription and user.get("credits",0)<1:raise HTTPException(400,"Insufficient credits")
        anchor=await find_one(db.services,{"_id":oid(data.service_id),"is_active":True},session)
        scope=frozen(anchor)
        if not scope:raise HTTPException(409,"Selected service is unavailable or incomplete")
        end=start+timedelta(minutes=scope["duration_minutes"])
        expiry=min(start,utcnow()+OFFER_TTL)
        query={**{k:scope[k] for k in SCOPE_KEYS},"is_active":True}
        candidates=await db.services.find(query,**opts(session)).sort("_id",1).to_list(201)
        # A bounded scan may under-match; never broaden exact scope.
        offers=[];seen=set()
        for candidate in candidates[:200]:
            pid=candidate.get("provider_id")
            if pid in seen:continue
            if await partner(db,candidate,scope,start,end,session):
                offers.append({"offer_id":secrets.token_urlsafe(16),"provider_id":pid,"service_id":str(candidate["_id"]),
                               "state":"offered","expires_at":expiry.isoformat()})
                seen.add(pid)
                if len(offers)>=CAP:break
        stamp=utcnow().isoformat()
        booking={"_id":booking_id,"customer_id":uid,"customer_name":user["full_name"],"service_id":data.service_id,
                 "service_title":scope["title"],"provider_id":None,"provider_name":None,
                 "status":"pending","payment_status":"unpaid","scheduled_date":start.isoformat(),
                 "notes":data.notes,"service_address":data.service_address,**commission.snapshot_fields(scope["price"]),"price":scope["price"],"created_at":stamp,"completed_at":None,
                 "tracking_reference":"EP-"+secrets.token_hex(6).upper(),"timeline":[{"status":"pending","at":stamp}],
                 "allow_partner_reassignment":False,"partner_assigned_by_admin":False,"assignment_version":0,
                 "dispatch_preference":"matched_partners","dispatch_state":"awaiting_partner" if offers else "no_available_partner",
                 "dispatch_scope":scope,"dispatch_offers":offers,"dispatch_expires_at":expiry.isoformat(),
                 "dispatch_credit_state":"not_charged","dispatch_request_fingerprint":fingerprint}
        await db.bookings.insert_one(booking,**opts(session))
        return booking
    return await transaction(db,work)

async def offer_list(db,pid):
    require_enabled()
    p=await db.provider_profiles.find_one({"user_id":pid,"status":"approved","accepting_requests":True})
    u=await db.users.find_one({"_id":oid(pid),"role":"provider","is_active":True},{"_id":1})
    if not p or not u or await paused(db,pid):return []
    now=utcnow()
    rows=await db.bookings.find({"dispatch_preference":"matched_partners","status":"pending","provider_id":None,
            "dispatch_state":"awaiting_partner","dispatch_expires_at":{"$gt":now.isoformat()},
            "dispatch_offers":{"$elemMatch":{"provider_id":pid,"state":"offered","expires_at":{"$gt":now.isoformat()}}}},
          {"dispatch_scope":1,"dispatch_offers":1,"scheduled_date":1,"assignment_version":1,"dispatch_expires_at":1,
           "dispatch_state":1,"dispatch_preference":1,"provider_id":1,"payment_status":1,"status":1,
           "dispatch_credit_state":1,"payment_mode":1,**{k:1 for k in PAYMENT_KEYS}}).to_list(100)
    result=[]
    for b in rows:
        if not basic_open(b,now):continue
        offer=next((o for o in b.get("dispatch_offers",[]) if o["provider_id"]==pid and o["state"]=="offered"),None)
        scope=b.get("dispatch_scope") or {}
        if not offer or any(k not in scope for k in SCOPE_KEYS):continue
        try:
            start=dt(b["scheduled_date"]); end=start+timedelta(minutes=scope["duration_minutes"])
            if await payment_linked(db,b):continue
            service=await db.services.find_one({"_id":oid(offer["service_id"]),"provider_id":pid})
            if not await partner(db,service,scope,start,end):continue
        except (KeyError,TypeError,ValueError,OverflowError):continue
        # Whitelist only; absolutely no address, notes, customer identifiers,
        # customer name, private tracking ID or competing provider identities.
        result.append({"booking_id":str(b["_id"]),"offer_id":offer["offer_id"],"expected_version":b["assignment_version"],
                       "service_title":scope["title"],"category":scope["category_name"],"description":scope["description"],
                       "price":scope["price"],"duration_minutes":scope["duration_minutes"],"service_zone":scope["location"],
                       "scheduled_date":b["scheduled_date"],"expires_at":offer["expires_at"]})
    if not await db.provider_profiles.find_one({"user_id":pid,"status":"approved","accepting_requests":True}) or not await db.users.find_one({"_id":oid(pid),"role":"provider","is_active":True}) or await paused(db,pid):return []
    return result

def owned_offer(b,pid,offer_id,version,now):
    match=next((o for o in b.get("dispatch_offers",[]) if o.get("provider_id")==pid and o.get("offer_id")==offer_id),None)
    if not match:raise HTTPException(404,"Offer not found")
    if not basic_open(b,now) or b["assignment_version"]!=version:
        raise HTTPException(409,"Offer changed or expired")
    if match.get("state")!="offered" or dt(match["expires_at"])<=now:raise HTTPException(409,"Offer changed or expired")
    return match

async def accept(db,pid,booking_id,offer_id,data):
    require_enabled()
    async def work(session):
        now=utcnow()
        b=await find_one(db.bookings,{"_id":oid(booking_id)},session)
        if not b:raise HTTPException(404,"Offer not found")
        offer=owned_offer(b,pid,offer_id,data.expected_version,now)
        if await payment_linked(db,b,session) or await paused(db,b["customer_id"],session):raise HTTPException(409,"Booking unavailable")
        scope=b["dispatch_scope"];start=dt(b["scheduled_date"]);end=start+timedelta(minutes=scope["duration_minutes"])
        service=await find_one(db.services,{"_id":oid(offer["service_id"]),"provider_id":pid},session)
        user=await partner(db,service,scope,start,end,session)
        if not user or await paused(db,pid,session):raise HTTPException(409,"Partner, service or slot unavailable")
        await lock_slot(db,pid,start,end,b["_id"],session,matched=True)
        # Guard service/user writes against concurrent edits or account blocking.
        lock=await db.services.update_one({"_id":service["_id"],"provider_id":pid,"is_active":True,
               **{k:service[k] for k in (*SCOPE_KEYS,"location")}},{"$inc":{"dispatch_claim_guard":1}},**opts(session))
        active=await db.users.update_one({"_id":oid(pid),"role":"provider","is_active":True},{"$inc":{"dispatch_claim_guard":1}},**opts(session))
        if not lock.modified_count or not active.modified_count:raise HTTPException(409,"Partner or service unavailable")
        customer=await find_one(db.users,{"_id":oid(b["customer_id"]),"role":"customer","is_active":True},session)
        if not customer:raise HTTPException(409,"Customer unavailable")
        sub=await find_one(db.subscriptions,{"user_id":b["customer_id"],"plan_type":{"$in":["monthly","yearly"]},"is_active":True,"end_date":{"$gte":now.isoformat()}},session)
        if sub:
            locked=await db.users.update_one({"_id":customer["_id"],"is_active":True},{"$inc":{"dispatch_claim_guard":1}},**opts(session))
            credit_state="subscription"
        else:
            locked=await db.users.update_one({"_id":customer["_id"],"is_active":True,"credits":{"$gte":1}},{"$inc":{"credits":-1}},**opts(session))
            credit_state="charged"
        if not locked.modified_count:raise HTTPException(409,"Customer has insufficient credits or is unavailable")
        selector={"_id":b["_id"],"status":"pending","payment_status":"unpaid","provider_id":None,
                  "dispatch_preference":"matched_partners","dispatch_state":"awaiting_partner","dispatch_credit_state":"not_charged",
                  "assignment_version":data.expected_version,"provider_work_epoch":b.get("provider_work_epoch",{"$exists":False}),"payment_mode":None,"dispatch_expires_at":{"$gt":now.isoformat()},
                  "dispatch_offers":{"$elemMatch":{"offer_id":offer_id,"provider_id":pid,"state":"offered","expires_at":{"$gt":now.isoformat()}}},
                  **{k:None for k in PAYMENT_KEYS}}
        offers=[{**o,"state":("accepted" if o["offer_id"]==offer_id else "superseded" if o["state"]=="offered" else o["state"])} for o in b["dispatch_offers"]]
        result=await db.bookings.update_one(selector,{"$set":{"provider_id":pid,"provider_name":user["full_name"],"service_id":offer["service_id"],
                 "status":"accepted","dispatch_state":"assigned","dispatch_offers":offers,"dispatch_credit_state":credit_state,
                 "dispatch_slot_start":start.isoformat(),"dispatch_slot_end":end.isoformat()},
                 "$inc":{"assignment_version":1},"$push":{"timeline":{"status":"accepted","at":now.isoformat()}}},**opts(session))
        if not result.modified_count:raise HTTPException(409,"Offer changed or expired")
        return {"status":"accepted","booking_id":str(b["_id"])}
    return await transaction(db,work)

async def decline(db,pid,booking_id,offer_id,data):
    require_enabled()
    now=utcnow();b=await db.bookings.find_one({"_id":oid(booking_id)})
    if not b:raise HTTPException(404,"Offer not found")
    owned_offer(b,pid,offer_id,data.expected_version,now)
    if await payment_linked(db,b):raise HTTPException(409,"Booking unavailable")
    # Atomic full-array CAS; a simultaneous claim or another decline must retry.
    offers=[{**o,"state":"declined"} if o["offer_id"]==offer_id else o for o in b["dispatch_offers"]]
    state="awaiting_partner" if any(o["state"]=="offered" for o in offers) else "no_available_partner"
    result=await db.bookings.update_one({"_id":b["_id"],"status":"pending","provider_id":None,"payment_status":"unpaid",
      "dispatch_state":"awaiting_partner","dispatch_preference":"matched_partners","assignment_version":data.expected_version,
      "dispatch_expires_at":{"$gt":now.isoformat()},"dispatch_offers":b["dispatch_offers"],"payment_mode":None,**{k:None for k in PAYMENT_KEYS}},
      {"$set":{"dispatch_offers":offers,"dispatch_state":state}})
    if not result.modified_count:raise HTTPException(409,"Offer changed; reload")
    return {"status":"declined"}

async def expire(db,booking_id,user):
    require_enabled()
    b=await db.bookings.find_one({"_id":oid(booking_id)})
    if not b or not (user["role"]=="admin" or (user["role"]=="customer" and b.get("customer_id")==user["sub"])):
        raise HTTPException(404,"Booking not found")
    now=utcnow()
    if b.get("dispatch_preference")!="matched_partners" or b.get("provider_id") or b.get("status")!="pending" or b.get("payment_status")!="unpaid" or b.get("payment_mode") is not None or any(b.get(k) is not None for k in PAYMENT_KEYS) or await payment_linked(db,b) or dt(b["dispatch_expires_at"])>now:
        raise HTTPException(409,"Booking is not eligible for expiry")
    offers=[{**o,"state":"expired"} if o["state"]=="offered" else o for o in b["dispatch_offers"]]
    result=await db.bookings.update_one({"_id":b["_id"],"status":"pending","provider_id":None,
       "dispatch_preference":"matched_partners","payment_status":"unpaid","payment_mode":None,**{k:None for k in PAYMENT_KEYS},"dispatch_offers":b["dispatch_offers"],"dispatch_expires_at":{"$lte":now.isoformat()}},
       {"$set":{"dispatch_state":"expired","dispatch_offers":offers}})
    if not result.modified_count:raise HTTPException(409,"Booking changed")
    return {"status":"expired"}

def display_state(b):
    if b.get("dispatch_preference")!="matched_partners":return None
    if b.get("status")=="cancelled":return "cancelled"
    if b.get("dispatch_state")=="awaiting_partner":
        try:
            if dt(b["dispatch_expires_at"])<=utcnow():return "expired"
        except (KeyError,TypeError,ValueError,OverflowError):return "expired"
    return b.get("dispatch_state")

async def accept_selected(db,booking,pid):
    # Production selected-partner acceptance always uses the same transactional
    # provider lock as matched QA. No nontransactional production fallback.
    async def work(session):
        b=await find_one(db.bookings,{"_id":booking["_id"],"provider_id":pid,"status":"pending"},session)
        if not b or b.get("assignment_version")!=booking.get("assignment_version") or b.get("provider_work_epoch")!=booking.get("provider_work_epoch") or b.get("dispatch_preference")=="matched_partners":
            raise HTTPException(409,"Booking changed")
        try:
            start=dt(b["scheduled_date"])
            duration=(b.get("assignment_service_snapshot") or {}).get("duration_minutes")
            if type(duration) is not int or not 1<=duration<=1440:
                if cashfree_live.production_context(): raise ValueError("unknown duration")
                duration=1440
            if cashfree_live.production_context() and start<=utcnow(): raise ValueError("past slot")
            end=start+timedelta(minutes=duration)
        except (KeyError,TypeError,ValueError,OverflowError):
            raise HTTPException(409,"Booking slot unknown")
        if cashfree_live.production_context():
            # Production cash/enquiry launch accepts only authoritative service
            # snapshots and eligible customers. Online checkout remains held.
            scope=booking_assignment.snapshot(b.get("assignment_service_snapshot"))
            service=await find_one(db.services,{"_id":oid(b["service_id"]),"provider_id":pid},session)
            if not scope or not service or service.get("is_active") is not True or not booking_assignment.equivalent(service,b):
                raise HTTPException(409,"Booked service changed; ask support to review")
            if b.get("payment_mode")=="cash":
                if b.get("payment_status")!="cash_due" or await payment_linked(db,b,session):
                    raise HTTPException(409,"Cash booking requires payment review")
            elif b.get("payment_mode") is not None or b.get("payment_status")!="unpaid" or await payment_linked(db,b,session):
                raise HTTPException(409,"Booking payment requires review")
            customer=await find_one(db.users,{"_id":oid(b["customer_id"]),"role":"customer","is_active":True},session,{"_id":1})
            if not customer or await paused(db,b["customer_id"],session):
                raise HTTPException(409,"Customer unavailable")
        if await paused(db,pid,session):raise HTTPException(409,"Provider unavailable")
        active=await db.users.update_one({"_id":oid(pid),"role":"provider","is_active":True},{"$inc":{"dispatch_claim_guard":1}},**opts(session))
        if not active.modified_count:raise HTTPException(409,"Provider unavailable")
        await lock_slot(db,pid,start,end,b["_id"],session,matched=False)
        result=await db.bookings.update_one({"_id":b["_id"],"status":"pending","provider_id":pid,
                       "assignment_version":b.get("assignment_version",{"$exists":False}),"provider_work_epoch":b.get("provider_work_epoch",{"$exists":False}),
                       "payment_mode":b.get("payment_mode"),"payment_status":b.get("payment_status")},
            {"$set":{"status":"accepted","dispatch_slot_start":start.isoformat(),"dispatch_slot_end":end.isoformat()},
             "$push":{"timeline":{"status":"accepted","at":utcnow().isoformat()}}},**opts(session))
        if not result.modified_count:raise HTTPException(409,"Booking changed")
        return {"status":"updated"}
    return await transaction(db,work)

def install(router, db_getter, auth):
    def provider(user):
        if user.get("role")!="provider":raise HTTPException(403,"Provider access required")
        return user["sub"]
    @router.get("/dispatch/capability")
    async def capability(response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        role=user.get("role")
        if role not in ("customer","provider"):
            raise HTTPException(403,"Customer or approved provider access required")
        database=db_getter()
        if role=="provider" and not await database.provider_profiles.find_one({"user_id":user["sub"],"status":"approved"},{"_id":1}):
            raise HTTPException(403,"Customer or approved provider access required")
        if await paused(database,user["sub"]):
            raise HTTPException(403,"Account unavailable")
        return {"enabled":True,"environment":"qa"} if enabled() else {"enabled":False}
    @router.get("/dispatch/provider/preferences")
    async def read_preferences(response:Response,user:dict=Depends(auth)):
        require_enabled()
        row=await db_getter().provider_profiles.find_one({"user_id":provider(user),"status":"approved"},{"accepting_requests":1,"dispatch_availability":1})
        if not row:raise HTTPException(403,"Approved provider access required")
        response.headers["Cache-Control"]="no-store"
        return {"accepting_requests":row.get("accepting_requests") is True,"availability":row.get("dispatch_availability",[])}
    @router.put("/dispatch/provider/preferences")
    async def set_preferences(data:DispatchPreferences,response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await preferences(db_getter(),provider(user),data)
    @router.get("/dispatch/provider/offers")
    async def read_offers(response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store"
        return await offer_list(db_getter(),provider(user))
    @router.post("/dispatch/bookings/{booking_id}/offers/{offer_id}/accept")
    async def accept_offer(booking_id:str,offer_id:str,data:OfferAction,user:dict=Depends(auth)):
        return await accept(db_getter(),provider(user),booking_id,offer_id,data)
    @router.post("/dispatch/bookings/{booking_id}/offers/{offer_id}/decline")
    async def decline_offer(booking_id:str,offer_id:str,data:OfferAction,user:dict=Depends(auth)):
        return await decline(db_getter(),provider(user),booking_id,offer_id,data)
    @router.post("/dispatch/bookings/{booking_id}/expire")
    async def expire_booking(booking_id:str,user:dict=Depends(auth)):
        return await expire(db_getter(),booking_id,user)
