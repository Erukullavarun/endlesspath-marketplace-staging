"""Two explicitly reserved, password-unusable staging fixtures; no provider/API calls."""
from datetime import datetime, timezone
import json
import logging
import os
import re
import secrets

from pymongo.errors import DuplicateKeyError
from auth import get_password_hash
from phone_pilot import normalize_phone

FLAG = "OTP_STAGING_PROVISION_CUSTOMER"
EMAIL = "ep-private-otp-customer@example.invalid"
MARKER = "dedicated-private-otp-qa-v1"
EMAIL_2 = "ep-private-otp-customer-2@example.invalid"
MARKER_2 = "dedicated-private-otp-qa-2-v1"
ALLOWED_IDENTITIES = {EMAIL: MARKER, EMAIL_2: MARKER_2}
MARKER_FIELD = "phone_pilot_fixture"
SUFFIX_FLAG = "OTP_STAGING_DIAGNOSTIC_EXPECTED_PHONE_SUFFIX"
LOG_PREFIX = "Closed phone pilot customer setup: "
# Python normalize_phone removes all Unicode whitespace and hyphens. Enumerate
# whitespace explicitly in Mongo regex rather than rely on database PCRE UCP
# support. The hyphen is last inside the character class.
SEP = "[\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000-]*"

def requested():
    return (os.getenv(FLAG) == "1"
            and os.getenv("STAGING_MODE") == "1"
            and os.getenv("ENDLESS_PATH_DEPLOYMENT") == "preview")

def config(login_only):
    phone_raw=os.getenv("OTP_STAGING_ALLOWED_PHONE","").strip()
    phone=normalize_phone(phone_raw)
    suffix=os.getenv(SUFFIX_FLAG,"")
    email=os.getenv("OTP_STAGING_PILOT_EMAIL","")
    flags={
        "private_login_gate": login_only is True,
        "review_secret_ready": len(os.getenv("STAGING_ACCESS_PASSWORD",""))>=32,
        "both_pilots_closed": os.getenv("OTP_PHONE_FIRST_PILOT")!="1" and os.getenv("OTP_DIRECT_PHONE_PILOT")!="1",
        "otp_mode_off": os.getenv("OTP_MODE","off").lower()=="off",
        "dedicated_email_matches": email in ALLOWED_IDENTITIES,
        "no_admin_email_collision": os.getenv("ADMIN_EMAIL","").strip().lower()!=email,
        "phone_canonical": bool(phone and phone==phone_raw),
        "suffix_valid": bool(re.fullmatch(r"[0-9]{4}",suffix)),
        "suffix_matches": bool(phone and re.fullmatch(r"[0-9]{4}",suffix) and phone.endswith(suffix)),
    }
    return phone,email,flags

def conflict_query(phone,email):
    # Exact normalized Indian number, with optional +91 and whitespace/hyphens
    # anywhere, including around + and prefix digits. Also match numeric legacy
    # local phone values. Matching then bounded projection returns no unrelated
    # contacts; broader numeric/array matches conservatively block creation.
    prefix=r"(?:\+"+SEP+"9"+SEP+"1"+SEP+r")?"
    digits=SEP.join(phone[3:])
    pattern="^"+SEP+prefix+digits+SEP+"$"
    email_pattern="^"+SEP+re.escape(email)+SEP+"$"
    return {"$or":[{"email":{"$regex":email_pattern,"$options":"i"}},
                    {"phone":{"$regex":pattern}},
                    {"phone":int(phone[3:])}]}

async def matching_rows(db,phone,email):
    projection={"_id":0,"email":1,"phone":1,"role":1,"is_active":1,MARKER_FIELD:1}
    return await db.users.find(conflict_query(phone,email),projection).limit(2).to_list(2)

def exact_existing(rows,phone,email):
    if len(rows)!=1:return False
    row=rows[0]
    return (row.get("email")==email and row.get("phone")==phone
            and row.get("role")=="customer" and row.get("is_active") is True
            and row.get(MARKER_FIELD)==ALLOWED_IDENTITIES[email])

async def first_fixture_exists(db):
    # The second slot is only available AFTER the first immutable marked
    # fixture exists. This prevents concurrent first/second creation for the
    # same phone with different email uniqueness keys, without a schema change.
    return bool(await db.users.find_one(
        {"email":EMAIL,"role":"customer","is_active":True,MARKER_FIELD:MARKER},
        {"_id":0,MARKER_FIELD:1},
    ))

async def run_on_startup(db,login_only):
    if not requested():return
    phone,email,flags=config(login_only)
    report={**flags,"conflict_check_completed":False,"conflict_found":False,
            "existing_dedicated_customer":False,"created":False,
            "first_fixture_required":email==EMAIL_2,"first_fixture_present":False}
    reason="CONFIGURATION_NOT_SAFE"
    if all(flags.values()):
        try:
            if email==EMAIL_2:
                report["first_fixture_present"]=await first_fixture_exists(db)
                if not report["first_fixture_present"]:
                    reason="FIRST_FIXTURE_REQUIRED"
                    logging.getLogger(__name__).info("%s%s",LOG_PREFIX,json.dumps({"reason":reason,**report},sort_keys=True))
                    return
            rows=await matching_rows(db,phone,email)
            report["conflict_check_completed"]=True
            existing=exact_existing(rows,phone,email)
            report["existing_dedicated_customer"]=existing
            if existing:
                reason="DEDICATED_CUSTOMER_ALREADY_EXISTS"
            elif rows:
                report["conflict_found"]=True
                reason="CUSTOMER_CONFLICT"
            else:
                # Re-check all opt-ins immediately before insert. Existing
                # startup established the unique email index. A fixed email
                # makes concurrent identical startup requests idempotent.
                next_phone,next_email,next_flags=config(login_only)
                if not requested() or next_phone!=phone or next_email!=email or not all(next_flags.values()):
                    reason="CONFIGURATION_CHANGED"
                else:
                    payload={"email":email,"phone":phone,"full_name":"Private OTP QA Customer",
                             "role":"customer","is_active":True,"credits":5,
                             "created_at":datetime.now(timezone.utc).isoformat(),
                             MARKER_FIELD:ALLOWED_IDENTITIES[email],
                             "password":get_password_hash(secrets.token_urlsafe(32))}
                    try:
                        await db.users.insert_one(payload)
                    except DuplicateKeyError:
                        # Never update/discard/reclaim any colliding record.
                        rows=await matching_rows(db,phone,email)
                        report["existing_dedicated_customer"]=exact_existing(rows,phone,email)
                        report["conflict_found"]=not report["existing_dedicated_customer"]
                        reason=("DEDICATED_CUSTOMER_ALREADY_EXISTS" if report["existing_dedicated_customer"]
                                else "CUSTOMER_CONFLICT")
                    else:
                        report["created"]=True
                        reason="DEDICATED_CUSTOMER_CREATED"
        except Exception:
            # Suppress exception text; may contain email/phone/index/secret.
            # On unknown write outcome do not retry in this invocation.
            reason="CUSTOMER_SETUP_INCOMPLETE_REVIEW"
    logging.getLogger(__name__).info("%s%s",LOG_PREFIX,json.dumps({"reason":reason,**report},sort_keys=True))
