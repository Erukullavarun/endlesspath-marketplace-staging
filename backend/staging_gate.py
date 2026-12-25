"""Private review gate for staging only; application role authentication is separate."""
import hashlib
import hmac
import os
import time
from urllib.parse import parse_qs
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

COOKIE = "ep_review"
PAGE = """<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Endless Path private review</title><main style="max-width:30rem;margin:12vh auto;font:16px system-ui;padding:1rem"><h1>Private review</h1><p>Use the review code to access the test website.</p><form method="post" action="/__review"><label>Review code <input type="password" name="code" required autocomplete="off"></label> <button>Continue</button></form></main></html>"""

def install_staging_gate(app):
    secret = os.environ.get("STAGING_ACCESS_PASSWORD", "")
    if len(secret) < 32:
        raise RuntimeError("Staging requires a separate strong review password.")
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
