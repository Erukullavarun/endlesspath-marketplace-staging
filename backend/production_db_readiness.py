"""Read-only production namespace readiness. Private QA cannot launch public production."""
from dataclasses import dataclass
import hashlib,hmac,re
from urllib.parse import parse_qsl,urlsplit
from fastapi.responses import JSONResponse

PRODUCTION_DB="endlesspath_production"
MARKER_COLLECTION="production_namespace_marker"
MARKER_ID="endless-path-production-readiness-v1"
REQUIRED_INDEXES={
 "users":[((("email",1),),{"unique":True})],
 "provider_profiles":[((("user_id",1),),{"unique":True})],
 "services":[((("admin_creation_key",1),),{"unique":True,"sparse":True})],
 "reviews":[((("booking_id",1),),{"unique":True})],
 "subscriptions":[((("payment_id",1),),{"unique":True,"sparse":True})],
 "cashfree_orders":[((("membership_open_owner",1),),{"unique":True,"sparse":True})],
 "account_deletion_requests":[((("status",1),("requested_at",1)),{})],
 "account_deletion_reauth_limits":[((("expires_at",1),),{"expireAfterSeconds":0})],
 "booking_tracking_points":[((("expires_at",1),),{"expireAfterSeconds":0})],
 "booking_job_pins":[((("expires_at",1),),{"expireAfterSeconds":0})],
 "notification_reads":[((("expires_at",1),),{"expireAfterSeconds":0})],
 "otp_challenges":[((("challenge_id",1),),{"unique":True}),((("expires_at",1),),{"expireAfterSeconds":0})],
 "otp_limits":[((("expires_at",1),),{"expireAfterSeconds":0})],
}
EMPTY_COLLECTIONS=frozenset(REQUIRED_INDEXES)|frozenset(("categories","bookings","payments","cashfree_live_orders","loyalty_reward_ledgers","coupon_quotes","coupon_redemptions","service_reminder_preferences"))
REQUIRED_COLLECTIONS=frozenset(REQUIRED_INDEXES)|{MARKER_COLLECTION}
FORBIDDEN_PREFIXES=("OTP_STAGING_","OTP_DIRECT_PHONE_","CASHFREE_LIVE_","CASHFREE_SANDBOX_","PUBLIC_MOBILE_SIGNUP_","ENDLESSPATH_PUSH_","NATIVE_PUSH_","BACKGROUND_PUSH_","FCM_","FIREBASE_")
FORBIDDEN_CONFIG=frozenset(("STAGING_ACCESS_PASSWORD","OTP_PHONE_FIRST_PILOT","FOREGROUND_GPS_ENABLED","MATCHED_DISPATCH_QA","ENDLESSPATH_ADMIN_SERVICE_FICTIONAL_QA","ENDLESSPATH_MEMBERSHIP_SANDBOX_ENABLED","ENDLESSPATH_MEMBERSHIP_QA_FIXTURES_ENABLED","ENDLESSPATH_LOYALTY_QA_ENABLED","ENDLESSPATH_LOYALTY_REWARD_PAISE","COUPON_QUOTE_QA_ENABLED","SERVICE_REMINDER_QA_ENABLED","ADMIN_EMAIL","ADMIN_PASSWORD","RAZORPAY_KEY_ID","RAZORPAY_KEY_SECRET","CASHFREE_APP_ID","CASHFREE_SECRET_KEY","MC_AUTH_TOKEN","TWOFACTOR_API_KEY","TWOFACTOR_OTP_TEMPLATE","RESEND_API_KEY","OTP_SIGNING_SECRET","OTP_EMAIL_FROM"))

class ReadinessError(RuntimeError):pass
def fail(reason):raise ReadinessError(reason) from None

def _atlas_uri(value):
    """Syntactic validation only; never DNS or network, never emit a URI."""
    try:
        u=urlsplit(value);host=u.hostname or ""
        if (u.scheme!="mongodb+srv" or not re.fullmatch(r"[a-zA-Z0-9.-]+\.mongodb\.net",host)
            or u.port is not None or not u.username or not u.password or u.path not in ("","/","/"+PRODUCTION_DB) or u.fragment):
            fail("PRODUCTION_ATLAS_URI_INVALID")
        pairs=parse_qsl(u.query,keep_blank_values=True);opts={k.lower():v.lower() for k,v in pairs}
        if len(opts)!=len(pairs):fail("PRODUCTION_ATLAS_URI_OPTIONS_INVALID")
        for name in ("tls","ssl"):
            if name in opts and opts[name]!="true":fail("PRODUCTION_ATLAS_TLS_REQUIRED")
        for name in ("tlsinsecure","tlsallowinvalidcertificates","tlsallowinvalidhostnames"):
            if name in opts and opts[name]!="false":fail("PRODUCTION_ATLAS_TLS_REQUIRED")
        if opts.get("directconnection","false")!="false" or opts.get("readpreference","primary")!="primary":
            fail("PRODUCTION_ATLAS_URI_OPTIONS_INVALID")
    except (ValueError,TypeError):fail("PRODUCTION_ATLAS_URI_INVALID")

@dataclass(frozen=True,repr=False)
class Preflight:
    binding_digest:str

def configure(env):
    """Validate before constructing any database client; preview remains unchanged."""
    mode=env.get("ENDLESS_PATH_DEPLOYMENT","preview");db_name=env.get("DB_NAME","")
    if mode in ("","preview","development","test"):
        if db_name.casefold()==PRODUCTION_DB.casefold():fail("RESERVED_NAMESPACE_REQUIRES_PRODUCTION_PREFLIGHT")
        if env.get("ENDLESS_PATH_PRODUCTION_DB_PREFLIGHT") not in (None,"","0") or env.get("ENDLESS_PATH_DB_BINDING"):fail("PRODUCTION_CONFIGURATION_IN_NONPRODUCTION")
        return None
    if mode!="production":fail("UNKNOWN_DEPLOYMENT_MODE")
    if db_name!=PRODUCTION_DB:fail("PRODUCTION_NAMESPACE_REQUIRED")
    if env.get("ENDLESS_PATH_PRODUCTION_DB_PREFLIGHT")!="1":fail("PRODUCTION_PREFLIGHT_REQUIRED_PUBLIC_RELEASE_NOT_IMPLEMENTED")
    if env.get("STAGING_MODE","0")!="0" or env.get("OTP_MODE","off")!="off" or env.get("CASHFREE_MODE")!="off":fail("PRODUCTION_PREFLIGHT_EXTERNAL_FEATURES_MUST_BE_OFF")
    for key,value in env.items():
        if (key in FORBIDDEN_CONFIG or key.startswith(FORBIDDEN_PREFIXES)) and value not in ("","0","off"):fail("PRODUCTION_PREFLIGHT_INHERITED_CONFIG")
    token=env.get("ENDLESS_PATH_DB_BINDING","")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}",token):fail("PRODUCTION_NAMESPACE_BINDING_REQUIRED")
    _atlas_uri(env.get("MONGO_URL",""))
    return Preflight(hashlib.sha256(token.encode("ascii")).hexdigest())

def _valid_index(actual,keys,options):
    if tuple(tuple(pair) for pair in actual.get("key",()))!=keys:return False
    if any(k in actual for k in ("partialFilterExpression","collation","wildcardProjection","hidden")):return False
    for key in ("unique","sparse"):
        if bool(actual.get(key,False)) is not bool(options.get(key,False)):return False
    return actual.get("expireAfterSeconds")==options.get("expireAfterSeconds")

async def verify(db,config):
    """Read-only marker, bounded existence probes and index metadata, never users."""
    if db.name!=PRODUCTION_DB:fail("PRODUCTION_NAMESPACE_MISMATCH")
    try:
        result=await db.command("ping")
        if not result.get("ok"):fail("PRODUCTION_DATABASE_UNAVAILABLE")
        present=set(await db.list_collection_names())
        if not REQUIRED_COLLECTIONS.issubset(present):fail("PRODUCTION_PREFLIGHT_REQUIRED_COLLECTIONS_MISSING")
        if present-(EMPTY_COLLECTIONS|{MARKER_COLLECTION}):fail("PRODUCTION_PREFLIGHT_UNCLASSIFIED_COLLECTION")
        marker=await db[MARKER_COLLECTION].find_one({"_id":MARKER_ID},{"_id":0,"namespace":1,"purpose":1,"binding_sha256":1})
        if (not marker or marker.get("namespace")!=PRODUCTION_DB or marker.get("purpose")!="empty-production-preflight-v1"
            or not isinstance(marker.get("binding_sha256"),str)
            or not hmac.compare_digest(marker["binding_sha256"],config.binding_digest)
            or await db[MARKER_COLLECTION].count_documents({})!=1):fail("PRODUCTION_NAMESPACE_BINDING_MISMATCH")
        for name in sorted(present-{MARKER_COLLECTION}):
            if await db[name].count_documents({},limit=1)!=0:fail("PRODUCTION_NAMESPACE_NOT_EMPTY")
        for name,required in REQUIRED_INDEXES.items():
            actual=await db[name].index_information()
            for keys,options in required:
                if not any(_valid_index(item,keys,options) for item in actual.values()):fail("PRODUCTION_PREFLIGHT_REQUIRED_INDEX_MISSING_OR_WRONG")
    except ReadinessError:raise
    except Exception:fail("PRODUCTION_DATABASE_PREFLIGHT_FAILED")

def install_health_only(app,config,db_getter):
    """Production preflight cannot open any app, static, authentication or webhook route."""
    app.state.production_preflight_ready=False
    @app.middleware("http")
    async def preflight_gate(request,call_next):
        headers={"Cache-Control":"no-store"}
        if request.method not in ("GET","HEAD") or request.url.path!="/healthz":
            return JSONResponse({"status":"maintenance"},status_code=503,headers=headers)
        if not app.state.production_preflight_ready:
            return JSONResponse({"status":"unavailable"},status_code=503,headers=headers)
        try:await verify(db_getter(),config)
        except ReadinessError:return JSONResponse({"status":"unavailable"},status_code=503,headers=headers)
        return JSONResponse({"status":"ok","database":"connected","mode":"production-preflight","public_release":False},headers=headers)
