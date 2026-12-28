"""Read-only, pending-request scoped inventory for operator review.
Not a deletion engine, legal retention schedule or permission to delete.
Never emits document contents, credentials, contact values, or payment/pin data.
"""
from bson import ObjectId
import re

MAX_REVIEW_BOOKINGS=1000
KNOWN_COLLECTIONS={
    "users","provider_profiles","categories","services","bookings","reviews",
    "subscriptions","payments","cashfree_orders","cashfree_live_orders",
    "account_deletion_requests","account_deletion_reauth_limits","otp_challenges",
    "otp_limits","booking_tracking_points","booking_job_pins","notification_reads",
    "payment_release_metadata","production_namespace_marker","public_mobile_signup_release","public_mobile_signup_challenges","public_mobile_signup_limits","public_mobile_signup_phone_blocks","loyalty_reward_ledgers","coupon_quotes","coupon_redemptions","staging_login_limits","service_reminder_preferences",
    "push_devices","push_revoked_sessions","push_outbox","push_rate_limits","native_push_codes","native_push_grants"
}

def equivalents(ident):
    return [str(ident),ObjectId(ident)] if isinstance(ident,str) and ObjectId.is_valid(ident) else [str(ident)]

async def inventory(db, account_id, role):
    refs=equivalents(account_id)
    scope=lambda field:{field:{"$in":refs}}
    customer_count=await db.bookings.count_documents(scope("customer_id"))
    customer_rows=await db.bookings.find(scope("customer_id"),{"_id":1}).sort("_id",1).to_list(MAX_REVIEW_BOOKINGS)
    customer_booking_refs=[]
    for row in customer_rows:
        ident=row["_id"]
        customer_booking_refs.extend([ident,str(ident)] if not isinstance(ident,str) else equivalents(ident))
    review_scope={"$or":[scope("customer_id"),scope("provider_id"),{"booking_id":{"$in":customer_booking_refs}}]}
    booking_scope={"$or":[scope(f) for f in (
        "customer_id","provider_id","assignment_audit.previous_provider_id",
        "assignment_audit.target_provider_id","cash_provider_report.actor_id","cash_customer_acknowledgement.actor_id"
    )]}
    related_count=await db.bookings.count_documents(booking_scope)
    related_rows=await db.bookings.find(booking_scope,{"_id":1}).sort("_id",1).to_list(MAX_REVIEW_BOOKINGS)
    related_refs=[]
    for row in related_rows:
        ident=row["_id"]
        related_refs.extend([ident,str(ident)] if not isinstance(ident,str) else equivalents(ident))
    temporary_scope={"$or":[scope("customer_id"),scope("provider_id"),{"booking_id":{"$in":related_refs}}]}
    checkout_scope={"$or":[scope(f) for f in ("user_id","booking.customer_id","booking.provider_id")]}
    direct={
        "account":("users",scope("_id")),
        "partner_profile":("provider_profiles",scope("user_id")),
        "service_listings":("services",scope("provider_id")),
        "booking_records":("bookings",booking_scope),
        "reviews":("reviews",review_scope),
        "subscriptions":("subscriptions",scope("user_id")),
        "legacy_payment_records":("payments",scope("user_id")),
        "sandbox_checkout_records":("cashfree_orders",checkout_scope),
        "production_checkout_records":("cashfree_live_orders",checkout_scope),
        "deletion_requests":("account_deletion_requests",scope("_id")),
        "coupon_definition_actor_records":("coupon_quotes",{"$or":[scope(field) for field in ("created_by","activated_by","deactivated_by")]}),
        "coupon_redemption_records":("coupon_redemptions",{"$or":[scope("customer_id"),{"booking_id":{"$in":related_refs}}]}),
        "loyalty_reward_ledger":("loyalty_reward_ledgers",scope("_id")),
        "deletion_reauth_limits":("account_deletion_reauth_limits",{"_id":{"$regex":"^"+re.escape(account_id)+":"}}),
        "otp_challenges":("otp_challenges",scope("_id")),
        "public_mobile_challenges":("public_mobile_signup_challenges",scope("account_id")),
        "notification_acknowledgements":("notification_reads",scope("user_id")),
        "push_device_registrations":("push_devices",scope("user_id")),
        "push_revoked_session_records":("push_revoked_sessions",scope("user_id")),
        "push_outbox_records":("push_outbox",scope("user_id")),
        "push_registration_rate_limits":("push_rate_limits",scope("user_id")),
        "native_push_handoff_codes":("native_push_codes",scope("user_id")),
        "native_push_grants":("native_push_grants",scope("user_id")),
        "repeat_service_reminder_preferences":("service_reminder_preferences",scope("user_id")),
        "temporary_tracking_points":("booking_tracking_points",temporary_scope),
        "temporary_job_pins":("booking_job_pins",temporary_scope),
    }
    counts={}
    for label,(name,query) in direct.items():
        counts[label]=await db[name].count_documents(query)
    known=set(await db.list_collection_names())
    return {
        "account_id":account_id,"role":role,"counts":counts,
        "customer_review_scope_truncated":customer_count>MAX_REVIEW_BOOKINGS,
        "related_booking_scope_truncated":related_count>MAX_REVIEW_BOOKINGS,
        "unclassified_collection_count":len(known-KNOWN_COLLECTIONS),
        "unattributed_rate_limits":True, # destination-digested OTP counters expire by TTL
        "includes_external_processor_records":False,
        "deletion_completed":False,"finalisation_available":False,
        "review_required":True,
    }
