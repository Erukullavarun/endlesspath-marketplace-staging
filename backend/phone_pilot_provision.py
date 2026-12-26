"""One dedicated, password-unusable staging customer; no provider/API calls."""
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
    flags={
        "private_login_gate": login_only is True,
        "review_secret_ready": len(os.getenv("STAGING_ACCESS_PASSWORD",""))>=32,
        "both_pilots_closed": os.getenv("OTP_PHONE_FIRST_PILOT")!="1" and os.getenv("OTP_DIRECT_PHONE_PILOT")!="1",
        "otp_mode_off": os.getenv("OTP_MODE","off").lower()=="off",
        "dedicated_email_matches": os.getenv("OTP_STAGING_PILOT_EMAIL","")==EMAIL,
        "no_admin_email_collision": os.getenv("ADMIN_EMAIL","").strip().lower()!=EMAIL,
        "phone_canonical": bool(phone and phone==phone_raw),
        "suffix_valid": bool(re.fullmatch(r"[0-9]{4}",suffix)),
        "suffix_matches": bool(phone and re.fullmatch(r"[0-9]{4}",suffix) and phone.endswith(suffix)),
    }
    return phone,flags

def conflict_query(phone):
    # Exact normalized Indian number, with optional +91 and whitespace/hyphens
    # anywhere, including around + and prefix digits. Also match numeric legacy
    # local phone values. Matching then bounded projection returns no unrelated
    # contacts; broader numeric/array matches conservatively block creation.
    prefix=r"(?:\+"+SEP+"9"+SEP+"1"+SEP+r")?"
    digits=SEP.join(phone[3:])
    pattern="^"+SEP+prefix+digits+SEP+"$"
    email="^"+SEP+re.escape(EMAIL)+SEP+"$"
    return {"$or":[{"email":{"$regex":email,"$options":"i"}},
                    {"phone":{"$regex":pattern}},
                    {"phone":int(phone[3:])}]}

async def matching_rows(db,phone):
    projection={"_id":0,"email":1,"phone":1,"role":1,"is_active":1,MARKER_FIELD:1}
    return await db.users.find(conflict_query(phone),projection).limit(2).to_list(2)

def exact_existing(rows,phone):
    if len(rows)!=1:return False
    row=rows[0]
    return (row.get("email")==EMAIL and row.get("phone")==phone
            and row.get("role")=="customer" and row.get("is_active") is True
            and row.get(MARKER_FIELD)==MARKER)

async def run_on_startup(db,login_only):
    if not requested():return
    phone,flags=config(login_only)
    report={**flags,"conflict_check_completed":False,"conflict_found":False,
            "existing_dedicated_customer":False,"created":False}
    reason="CONFIGURATION_NOT_SAFE"
    if all(flags.values()):
        try:
            rows=await matching_rows(db,phone)
            report["conflict_check_completed"]=True
            existing=exact_existing(rows,phone)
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
                next_phone,next_flags=config(login_only)
                if not requested() or next_phone!=phone or not all(next_flags.values()):
                    reason="CONFIGURATION_CHANGED"
                else:
                    payload={"email":EMAIL,"phone":phone,"full_name":"Private OTP QA Customer",
                             "role":"customer","is_active":True,"credits":5,
                             "created_at":datetime.now(timezone.utc).isoformat(),
                             MARKER_FIELD:MARKER,
                             "password":get_password_hash(secrets.token_urlsafe(32))}
                    try:
                        await db.users.insert_one(payload)
                    except DuplicateKeyError:
                        # Never update/discard/reclaim any colliding record.
                        rows=await matching_rows(db,phone)
                        report["existing_dedicated_customer"]=exact_existing(rows,phone)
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
