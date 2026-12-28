"""Turnstile Siteverify adapter. Real transport, no production test bypass.

Configuration/readiness is explicit and read-only. Tokens are consumed before
provider contact; no raw tokens, IPs or phone values retained by this adapter.
"""
from datetime import datetime,timedelta,timezone
import hashlib,hmac,json,os,re
import httpx
from pymongo.errors import DuplicateKeyError
from phone_pilot import normalize_phone

SITEVERIFY_URL="https://challenges.cloudflare.com/turnstile/v0/siteverify"
ACTIONS=frozenset(("signup-begin","signup-verify","signin-begin","signin-verify","deletion-request-begin","deletion-request-verify","deletion-withdraw-begin","deletion-withdraw-verify"))
RISK_RELEASE="turnstile-siteverify-v1"
RECOVERY_MODE="reviewed-manual-support-v1"
LIMITS="public_mobile_signup_limits"
MARKERS="public_mobile_signup_release"
RELEASE="approved-public-mobile-signup-v1"
TOKEN_MAX=2048
BODY_MAX=4096
MAX_RESPONSE=16384
DAILY_CAPS={"phone":16,"peer":36,"global":200}

def utcnow():return datetime.now(timezone.utc)

def config_key(value):
    # Reject published Turnstile dummy-key families and anything malformed.
    return isinstance(value,str) and bool(re.fullmatch(r"0x[A-Za-z0-9_-]{16,126}",value)) and not re.fullmatch(r"[123]x0+[A-Z]{2}",value)

def valid_hostname(value):
    if not isinstance(value,str) or len(value)>253 or value!=value.lower():return False
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?",value):return False
    return not any(part in {"localhost","staging","preview","test"} for part in value.replace("-",".").split("."))

def binding_digest(action,data):
    if action not in ACTIONS or not isinstance(data,dict):return None
    nonce=data.get("client_nonce")
    phone=data.get("phone")
    if not isinstance(nonce,str) or not re.fullmatch(r"[a-f0-9]{64}",nonce):return None
    if not isinstance(phone,str) or len(phone)>40:return None
    canonical=normalize_phone(phone)
    if not canonical or phone!=canonical:return None
    challenge=data.get("challenge_id","")
    if action.endswith("-begin"):
        if challenge or data.get("consent") is not True or data.get("consent_version")!="mobile-signup-sms-v1":return None
    elif not isinstance(challenge,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",challenge):return None
    # cData exposes only a 256-bit digest of a high-entropy browser nonce and
    # request binding, never the phone, challenge, code or identity itself.
    serialized=json.dumps([action,nonce,canonical,challenge],separators=(",",":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

def valid_response(data,action,hostname,binding,stamp):
    if not isinstance(data,dict) or data.get("success") is not True:return False
    if data.get("hostname")!=hostname or data.get("action")!=action or data.get("cdata")!=binding:return False
    if data.get("error-codes",[])!=[]:return False
    try:
        ts=data.get("challenge_ts")
        if not isinstance(ts,str) or len(ts)>64:return False
        challenge=datetime.fromisoformat(ts.replace("Z","+00:00"))
        if challenge.tzinfo is None:return False
        age=(stamp-challenge).total_seconds()
        return -30<=age<=300
    except (ValueError,TypeError,OverflowError):return False

async def siteverify(secret,token):
    # Fixed URL, HTTPS verification, no redirects, no proxy inherited from
    # environment, bounded body and time, no retry after uncertain outcome.
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0,connect=2.0),follow_redirects=False,trust_env=False) as client:
            async with client.stream("POST",SITEVERIFY_URL,data={"secret":secret,"response":token},
                    headers={"Accept":"application/json"}) as response:
                if response.status_code!=200 or response.headers.get("content-type","").split(";")[0].lower()!="application/json":return None
                body=bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body)>MAX_RESPONSE:return None
                return json.loads(body)
    except (httpx.HTTPError,ValueError,UnicodeDecodeError,TypeError):return None

class TurnstileRiskAdapter:
    def __init__(self,site_key,secret,hostname):
        self.site_key=site_key;self.secret=secret;self.hostname=hostname
        self.db=None;self.key=None
    def ready(self):
        return config_key(self.site_key) and config_key(self.secret) and self.site_key!=self.secret and valid_hostname(self.hostname)
    async def bind(self,db,key,epoch):
        """Require explicit reviewed DB marker: no migration/writes on startup."""
        if not self.ready():return False
        marker=await db[MARKERS].find_one({"_id":RELEASE})
        required={"risk_provider":"cloudflare-turnstile","risk_release":RISK_RELEASE,"risk_hostname":self.hostname,
                  "risk_site_key_fingerprint":hashlib.sha256(self.site_key.encode()).hexdigest(),
                  "risk_secret_fingerprint":hashlib.sha256(self.secret.encode()).hexdigest(),
                  "risk_recovery_mode":RECOVERY_MODE,"risk_recovery_operator_approved":True,
                  "risk_edge_trust_reviewed":True,"risk_budget_recovery_reviewed":True,"session_release_epoch":epoch}
        if not marker or any(marker.get(k)!=v for k,v in required.items()):return False
        self.db=db;self.key=key
        return True
    def public_config(self):
        return {"provider":"turnstile","site_key":self.site_key,"hostname":self.hostname}
    def digest(self,*parts):
        return hmac.new(self.key,json.dumps(parts,separators=(",",":")).encode(),hashlib.sha256).hexdigest()
    async def tick(self,key,cap,expiry):
        try:
            await self.db[LIMITS].update_one({"_id":key},{"$setOnInsert":{"count":0,"expires_at":expiry}},upsert=True)
        except DuplicateKeyError:pass
        result=await self.db[LIMITS].update_one({"_id":key,"count":{"$lt":cap}},{"$inc":{"count":1}})
        return result.modified_count==1
    async def check(self,request,token,action):
        if self.db is None or self.key is None or action not in ACTIONS:return False
        if not isinstance(token,str) or not 1<=len(token)<=TOKEN_MAX or not token.isascii():return False
        # Do not trust spoofable forwarding headers. Require exact configured
        # origin and host; same-origin browser POST on HTTPS supplies Origin.
        if request.headers.get("origin")!="https://"+self.hostname or request.url.hostname!=self.hostname:return False
        try:
            raw=await request.body()
            if not 0<len(raw)<=BODY_MAX:return False
            data=json.loads(raw)
            digest=binding_digest(action,data)
            if not digest or data.get("risk_token")!=token:return False
            stamp=utcnow();day=stamp.strftime("%Y-%m-%d")
            expires=(stamp+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
            peer=request.client.host if request.client else "unknown"
            # Bound siteverify traffic even if provider rejects every proof.
            for dimension,value in (("global","global"),("peer",peer),("phone",data["phone"])):
                if not await self.tick(self.digest("turnstile-risk-rate-v1",day,dimension,value),DAILY_CAPS[dimension],expires):return False
            # Durable replay fence across concurrent workers, across purposes,
            # and across restart. A lost response still consumes the token.
            if not await self.tick(self.digest("turnstile-token-v1",token),1,stamp+timedelta(minutes=10)):return False
            result=await siteverify(self.secret,token)
            return valid_response(result,action,self.hostname,digest,utcnow())
        except Exception:return False

def from_env():
    if os.getenv("PUBLIC_MOBILE_SIGNUP_TURNSTILE_ENABLED")!="1" or os.getenv("PUBLIC_MOBILE_SIGNUP_RISK_RELEASE")!=RISK_RELEASE:return None
    if os.getenv("PUBLIC_MOBILE_SIGNUP_RECOVERY_MODE")!=RECOVERY_MODE:return None
    adapter=TurnstileRiskAdapter(os.getenv("PUBLIC_MOBILE_SIGNUP_TURNSTILE_SITE_KEY",""),
             os.getenv("PUBLIC_MOBILE_SIGNUP_TURNSTILE_SECRET_KEY",""),os.getenv("PUBLIC_MOBILE_SIGNUP_TURNSTILE_HOSTNAME",""))
    return adapter if adapter.ready() else None
