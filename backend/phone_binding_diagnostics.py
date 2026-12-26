"""Startup-only, explicit closed-pilot configuration diagnosis.

No provider traffic, authentication changes, OTP/rate-limit operations, or raw
identifiers. Operator logs only; no API. Remove flag after one startup check.
"""
import json
import logging
import os
import re

from phone_pilot import normalize_phone

FLAG = "OTP_STAGING_BINDING_DIAGNOSTIC"
SUFFIX = "OTP_STAGING_DIAGNOSTIC_EXPECTED_PHONE_SUFFIX"
LOG_PREFIX = "Closed phone pilot configuration check: "

def enabled():
    return (os.getenv(FLAG) == "1"
            and os.getenv("STAGING_MODE") == "1"
            and os.getenv("ENDLESS_PATH_DEPLOYMENT") == "preview")

async def run_on_startup(db):
    if not enabled():
        return
    # Reuse the exact pilot canonicalization and exact active-customer query;
    # deliberately do not invoke enable/config(), OTP recipient or send methods.
    # Neither the configured destination nor the database row is logged.
    email = os.getenv("OTP_STAGING_PILOT_EMAIL", "").strip().lower()
    raw_phone = os.getenv("OTP_STAGING_ALLOWED_PHONE", "").strip()
    phone = normalize_phone(raw_phone)
    suffix = os.getenv(SUFFIX, "")
    suffix_valid = bool(re.fullmatch(r"[0-9]{4}", suffix))
    report = {
        "pilot_closed": os.getenv("OTP_PHONE_FIRST_PILOT") != "1" and os.getenv("OTP_DIRECT_PHONE_PILOT") != "1",
        "email_configured": bool(email and "@" in email),
        "phone_canonical": bool(phone and phone == raw_phone),
        "suffix_supplied": bool(suffix),
        "suffix_valid": suffix_valid,
        "suffix_matches": bool(suffix_valid and phone and phone.endswith(suffix)),
        "binding_read_completed": False,
        "active_customer_found": False,
        "customer_phone_matches": False,
        "sms_mode": os.getenv("OTP_MODE", "off").lower() == "sms",
        "messagecentral_selected": os.getenv("OTP_SMS_PROVIDER", "2factor") == "messagecentral",
        "messagecentral_token_present": bool(os.getenv("MC_AUTH_TOKEN", "").strip()),
        "signing_secret_ready": len(os.getenv("OTP_SIGNING_SECRET", "")) >= 32,
        "review_gate_ready": len(os.getenv("STAGING_ACCESS_PASSWORD", "")) >= 32,
    }
    if not report["pilot_closed"]:
        reason = "PILOT_NOT_CLOSED"
    elif not report["email_configured"] or not report["phone_canonical"]:
        reason = "BINDING_CONFIGURATION_INVALID"
    else:
        try:
            # Only the phone field is needed for equality. Exclude _id and all
            # other fields, including email/password/token/OTP identifiers.
            user = await db.users.find_one(
                {"email": email, "role": "customer", "is_active": True},
                {"_id": 0, "phone": 1},
            )
            report["binding_read_completed"] = True
            report["active_customer_found"] = user is not None
            report["customer_phone_matches"] = bool(
                isinstance(user, dict) and normalize_phone(user.get("phone")) == phone
            )
        except Exception:
            # Never interpolate database exception text, which may expose query
            # values, connection information or identifiers.
            reason = "BINDING_READ_FAILED"
        else:
            if report["suffix_supplied"] and not suffix_valid:
                reason = "EXPECTED_SUFFIX_INVALID"
            elif report["suffix_supplied"] and not report["suffix_matches"]:
                reason = "PERMITTED_PHONE_SUFFIX_MISMATCH"
            elif not report["active_customer_found"]:
                reason = "ACTIVE_CUSTOMER_NOT_FOUND"
            elif not report["customer_phone_matches"]:
                reason = "CUSTOMER_PHONE_MISMATCH"
            elif not report["sms_mode"]:
                reason = "SMS_MODE_NOT_SELECTED"
            elif not report["messagecentral_selected"] or not report["messagecentral_token_present"]:
                reason = "MESSAGECENTRAL_CONFIGURATION_INCOMPLETE"
            elif not report["signing_secret_ready"] or not report["review_gate_ready"]:
                reason = "SIGNING_OR_REVIEW_CONFIGURATION_INCOMPLETE"
            else:
                reason = "CONFIGURATION_MATCHES_NOT_DELIVERY_VERIFIED"
    # Static keys, booleans and enumerated reason codes only. No stacktrace,
    # lengths, raw value, account ID, phone suffix, timestamp or challenge ID.
    logging.getLogger(__name__).info(
        "%s%s", LOG_PREFIX, json.dumps({"reason": reason, **report}, sort_keys=True)
    )
