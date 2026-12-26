"""Private review gate for staging only; application role authentication is separate."""
import hashlib
import json
import re
import hmac
import os
import time
from datetime import datetime, timezone, timedelta
from pymongo.errors import DuplicateKeyError
from fastapi import HTTPException
from urllib.parse import parse_qs
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

COOKIE = "ep_review"
PAGE = """<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Endless Path private review</title><main style="max-width:30rem;margin:12vh auto;font:16px system-ui;padding:1rem"><h1>Private review</h1><p>Use the review code to access the test website.</p><form method="post" action="/__review"><label>Review code <input type="password" name="code" required autocomplete="off"></label> <button>Continue</button></form></main></html>"""

def install_staging_gate(app, *, login_only=False, authorize=None, direct_pilot_enabled=None):
    secret = os.environ.get("STAGING_ACCESS_PASSWORD", "")
    if len(secret) < 32:
        raise RuntimeError("Staging requires a separate strong review password.")
    if login_only:
        if authorize is None:
            raise RuntimeError("Login-only staging requires an active-account authorizer.")
        install_login_only_gate(app, authorize, direct_pilot_enabled)
        return
    def signature(expiry):
        return hmac.new(secret.encode(), f"review:{expiry}".encode(), hashlib.sha256).hexdigest()
    def valid_cookie(value):
        try:
            expiry, sig = value.split(".", 1)
            return int(expiry) > int(time.time()) and hmac.compare_digest(sig, signature(expiry))
        except (ValueError, AttributeError):
            return False
    @app.middleware("http")
    async def private_review(request: Request, call_next):
        path = request.url.path
        # The only provider callback must remain reachable; it authenticates itself
        # and reconciles against the sandbox API before any write.
        if path == "/healthz" or (path=="/api/cashfree/webhook" and request.method=="POST"):
            return await call_next(request)
        if request.method == "POST" and path == "/__review":
            try:
                raw = await request.body()
                given = parse_qs(raw.decode(), max_num_fields=3).get("code", [""])[0] if len(raw) <= 4096 else ""
            except (ValueError, UnicodeDecodeError):
                given = ""
            if not hmac.compare_digest(given.encode(), secret.encode()):
                return HTMLResponse(PAGE, status_code=401, headers={"Cache-Control":"no-store","X-Robots-Tag":"noindex,nofollow"})
            expiry = str(int(time.time()) + 8*3600)
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(COOKIE, expiry + "." + signature(expiry), secure=True, httponly=True, samesite="strict", max_age=8*3600)
            response.headers["Cache-Control"] = "no-store"
            return response
        if not valid_cookie(request.cookies.get(COOKIE, "")):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Private review access required"}, status_code=401, headers={"Cache-Control":"no-store"})
            return HTMLResponse(PAGE, headers={"Cache-Control":"no-store", "X-Robots-Tag":"noindex,nofollow"})
        response = await call_next(request)
        response.headers["X-Robots-Tag"] = "noindex,nofollow"
        response.headers["Cache-Control"] = "no-store"
        return response


async def consume_login_attempt(db, email, peer):
    """Fixed-window atomic limits for private QA sign-in, without storing email/IP."""
    secret=os.environ.get("STAGING_ACCESS_PASSWORD", "")
    if len(secret)<32:
        raise HTTPException(503,"Sign-in unavailable")
    now=datetime.now(timezone.utc)
    window=int(now.timestamp())//900
    # Account budget plus peer/global fallback. Never trust forwarded headers.
    limits=(("global","qa",240),("peer",str(peer or "unknown")[:200],80),("account",str(email).strip().lower(),10))
    for kind,value,maximum in limits:
        key=hmac.new(secret.encode(),f"qa-login:{window}:{kind}:{value}".encode(),hashlib.sha256).hexdigest()
        try:
            await db.staging_login_limits.update_one({"_id":key},{"$setOnInsert":{"count":0,"expires_at":now+timedelta(minutes=30)}},upsert=True)
        except DuplicateKeyError:
            pass
        changed=await db.staging_login_limits.update_one({"_id":key,"count":{"$lt":maximum}},{"$inc":{"count":1}})
        if not changed.modified_count:
            raise HTTPException(429,"Too many sign-in attempts. Try again later.")


def install_login_only_gate(app, authorize, direct_pilot_enabled=None):
    """No review-code page: only signed-in existing authorized QA users access APIs.

    The publicly reachable login shell has no actual service/customer data.
    Registration, SMS pilot/OTP routes, and all non-login APIs fail closed
    without the appropriate app authentication. Existing role guards still run.
    """
    app.state.staging_login_only=True
    def current_direct_activation():
        try:
            value=direct_pilot_enabled() if direct_pilot_enabled else None
            return value if isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) else None
        except Exception:return None
    headers={"Cache-Control":"no-store, private","X-Robots-Tag":"noindex,nofollow"}
    def deny(status=401,detail="Sign in to the private QA app"):
        return JSONResponse({"detail":detail},status_code=status,headers=headers)
    @app.middleware("http")
    async def protected_login_only(request:Request,call_next):
        path=request.url.path
        method=request.method
        if path=="/healthz" and method=="GET":
            return await call_next(request)
        if path=="/api/auth/phone-pilot/capability" and method=="GET":
            activation=current_direct_activation()
            return JSONResponse({"enabled":bool(activation),"login_only":True,**({"activation_id":activation} if activation else {})},headers=headers)
        if path=="/api/auth/login" and method=="POST":
            try:
                length=int(request.headers.get("content-length","0"))
            except ValueError:return deny(400,"Invalid sign-in request")
            if length>8192 or length<0:return deny(413,"Invalid sign-in request")
            response=await call_next(request)
        elif path in ("/api/auth/phone-pilot/begin","/api/auth/phone-pilot/verify") and method=="POST" and current_direct_activation():
            # Reject chunked/oversized bodies; the HTTP server must enforce framing. Validate the
            # actual body too, and never echo malformed fields (phone/code) in error responses.
            try:
                if request.headers.get("transfer-encoding") or request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json":
                    return deny(400,"Invalid sign-in request")
                length=int(request.headers.get("content-length","0"))
                if not 0<length<=2048:return deny(413,"Invalid sign-in request")
                raw=await request.body()
                if len(raw)!=length:return deny(400,"Invalid sign-in request")
                obj=json.loads(raw)
                if not isinstance(obj,dict):return deny(400,"Invalid sign-in request")
                id_fields={"activation_id","client_request_id"}
                valid_ids=all(isinstance(obj.get(k),str) and re.fullmatch(r"[0-9a-f]{64}",obj[k]) for k in id_fields)
                if path.endswith("/begin"):
                    valid=valid_ids and set(obj)=={"phone","consent"}|id_fields and isinstance(obj["phone"],str) and 1<=len(obj["phone"])<=40 and obj["consent"] is True
                else:
                    valid=valid_ids and set(obj)=={"challenge_id","code"}|id_fields and isinstance(obj["challenge_id"],str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{32,100}",obj["challenge_id"])) and isinstance(obj["code"],str) and bool(re.fullmatch(r"[0-9]{6}",obj["code"]))
                if not valid:return deny(400,"Invalid sign-in request")
            except (ValueError,UnicodeDecodeError,TypeError):
                return deny(400,"Invalid sign-in request")
            response=await call_next(request)
        elif path in ("/api/auth/register","/api/auth/otp/verify","/api/auth/phone-pilot/begin","/api/auth/phone-pilot/verify"):
            return deny(403,"Private QA uses existing approved accounts; this action is disabled")
        elif path=="/api/cashfree/webhook" and method=="POST":
            # Preserve exact pre-existing signed sandbox webhook handler only.
            response=await call_next(request)
        elif path=="/api" or path.startswith("/api/"):
            auth=request.headers.get("authorization","")
            if not auth.startswith("Bearer ") or len(auth)>16384:return deny()
            try:
                identity=await authorize(auth[7:])
                if not identity or identity.get("role") not in ("customer","provider","admin"):return deny()
            except HTTPException:
                return deny()
            except Exception:
                return deny(503,"Sign-in unavailable")
            response=await call_next(request)
        elif method not in ("GET","HEAD") or path in ("/__review","/docs","/redoc","/openapi.json","/docs/oauth2-redirect"):
            return deny(404,"Not found")
        elif path in ("/","/register"):
            return RedirectResponse("/login",status_code=303,headers=headers)
        else:
            response=await call_next(request)
        for k,v in headers.items():response.headers[k]=v
        return response
