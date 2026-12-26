"""Operational partner authorization distinct from authenticated account ownership."""
from bson import ObjectId
from fastapi import HTTPException

ACTIVE_JOB_STATES=("pending","accepted","on_the_way","in_progress")

def document_id(value):
    return ObjectId(value) if isinstance(value,str) and ObjectId.is_valid(value) else value

async def active_approved(db,provider_id):
    if not isinstance(provider_id,str) or not provider_id:return False
    user=await db.users.find_one({"_id":document_id(provider_id),"role":"provider","is_active":True},{"_id":1})
    profile=await db.provider_profiles.find_one({"user_id":provider_id,"status":"approved"},{"_id":1})
    return bool(user and profile)

async def require_active_approved(db,provider_id,*,customer_context=False):
    if not await active_approved(db,provider_id):
        raise HTTPException(409 if customer_context else 403,
            "Service provider is unavailable; contact support" if customer_context else "Active approved partner required; contact support about existing work")

async def eligible_ids(db,identifiers):
    ids=list(dict.fromkeys(value for value in identifiers if isinstance(value,str) and value))
    if not ids:return []
    user_ids=await db.users.distinct("_id",{"_id":{"$in":[document_id(value) for value in ids]},"role":"provider","is_active":True})
    approved=set(await db.provider_profiles.distinct("user_id",{"user_id":{"$in":ids},"status":"approved"}))
    active={str(value) for value in user_ids}
    return [value for value in ids if value in approved and value in active]

async def fence_existing_work(db,provider_id):
    # A booking mutation that read its prior epoch cannot commit after this
    # revocation update. Profile + booking operation are separate documents;
    # a fully serialized real production transition still needs transaction QA.
    await db.bookings.update_many({"provider_id":provider_id,"status":{"$in":list(ACTIVE_JOB_STATES)}},
                                  {"$inc":{"provider_work_epoch":1}})
