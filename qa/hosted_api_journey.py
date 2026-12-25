"""Owner-authorized private staging acceptance journey using only fictional records."""
import json, os, secrets, sys
from contextlib import closing
from pathlib import Path
from datetime import datetime, timedelta, timezone
import httpx
BASE=os.environ.get("EP_STAGING_URL","https://endlesspath-marketplace-staging.onrender.com").rstrip("/")
PASS=os.environ["EP_REVIEW_CODE"]; ADMIN=os.environ["EP_ADMIN_PASSWORD"]
results=[]
def passed(label):
    results.append(label);print("PASS",label,flush=True)
def req(c,method,path,expected=200,**kwargs):
    r=c.request(method,BASE+path,timeout=55,**kwargs)
    if r.status_code!=expected:
        raise RuntimeError(f"{method} {path}: expected {expected}, got {r.status_code}")
    return r.json() if r.headers.get("content-type","").startswith("application/json") else r
def client():
    c=httpx.Client(follow_redirects=True)
    assert "Private review" in req(c,"GET","/").text
    req(c,"POST","/__review",data={"code":PASS})
    assert "ep_review" in c.cookies
    return c
def login(c,cred):
    r=req(c,"POST","/api/auth/login",json=cred)
    c.headers["Authorization"]="Bearer "+r["access_token"]
    return r["user"]
idtag=secrets.token_hex(4)
provider={"email":f"fictional-provider-{idtag}@example.com","password":secrets.token_urlsafe(24)}
customer={"email":f"fictional-customer-{idtag}@example.com","password":secrets.token_urlsafe(24)}
try:
    with httpx.Client(follow_redirects=True) as hc:
        h=req(hc,"GET","/healthz");assert h["database"]=="connected"
        passed("Public HTTPS health endpoint confirms actual Atlas connection")
        req(hc,"GET","/api/categories",expected=401)
        passed("Private review gate keeps service data restricted")
    with closing(client()) as a,closing(client()) as p,closing(client()) as c:
        assert login(a,{"email":"staging-admin@example.com","password":ADMIN})["role"]=="admin"
        passed("Hosted administrator login")
        cat=req(a,"GET","/api/categories");assert len(cat)>=12
        passed("Permanent Atlas catalogue contains 12 seeded categories")
        u=req(p,"POST","/api/auth/register",json={**provider,"full_name":"Fictional QA Car Wash Provider","phone":"0000000000","role":"provider","service_category":"Fictional Car Wash","experience_years":2})
        pi=u["id"];assert login(p,provider)["provider_status"]=="pending"
        passed("Provider signup and pending approval")
        assert any(x["user_id"]==pi and x["status"]=="pending" for x in req(a,"GET","/api/admin/providers"))
        req(a,"PATCH",f"/api/admin/providers/{pi}/status",params={"status":"approved"})
        assert login(p,provider)["provider_status"]=="approved"
        passed("Admin approves provider and provider sees approval")
        s=req(p,"POST","/api/services",json={"title":"Fictional Car Wash "+idtag,"description":"Isolated QA; no real service.","category_id":cat[0]["id"],"price":599,"duration_minutes":60,"location":"Fictional test city"})
        si=s["id"];assert s["price"]==599
        passed("Provider creates fixed-price ₹599 listing")
        cu=req(c,"POST","/api/auth/register",json={**customer,"full_name":"Fictional QA Customer","phone":"0000000000","role":"customer"});assert login(c,customer)["role"]=="customer"
        passed("Customer registers and logs in")
        assert any(x["id"]==si and x["price"]==599 for x in req(c,"GET","/api/services"))
        passed("Customer sees published ₹599 service")
        b=req(c,"POST","/api/bookings",json={"service_id":si,"scheduled_date":(datetime.now(timezone.utc)+timedelta(days=2)).isoformat(),"service_address":"Fictional Test Street","notes":"Fictional QA only; no real payment"})
        bid=b["id"]; ref=b["tracking_reference"]; assert b["payment_status"]=="unpaid" and b["status"]=="pending" and ref
        passed("Unpaid enquiry created and tracking reference returned")
        for actor,path in [(c,"/api/bookings/customer/me"),(p,"/api/bookings/provider/me"),(a,"/api/admin/bookings")]:
            match=next(x for x in req(actor,"GET",path) if x["id"]==bid);assert match["tracking_reference"]==ref and match["payment_status"]=="unpaid"
        passed("Same hosted booking in customer, provider and admin records")
        for status in ("accepted","on_the_way"):
            req(p,"PATCH",f"/api/bookings/{bid}/status",json={"status":status})
            assert next(x for x in req(c,"GET","/api/bookings/customer/me") if x["id"]==bid)["status"]==status
        passed("Provider accepts and begins journey; customer tracking updates")
        req(p,"PUT",f"/api/bookings/{bid}/location",json={"latitude":0.123456,"longitude":0.654321,"consent":True})
        loc=next(x for x in req(c,"GET","/api/bookings/customer/me") if x["id"]==bid)["provider_location"];assert loc["latitude"]==0.123 and loc["longitude"]==0.654
        passed("Opt-in fictional approximate provider location shared")
        for status in ("in_progress","completed"):
            req(p,"PATCH",f"/api/bookings/{bid}/status",json={"status":status})
        completed=next(x for x in req(c,"GET","/api/bookings/customer/me") if x["id"]==bid)
        assert completed["status"]=="completed" and completed["provider_location"] is None and len(completed["timeline"])==5
        passed("Completed service, full timeline and location removal")
        req(c,"POST","/api/reviews",json={"booking_id":bid,"rating":5,"comment":"Fictional hosted test feedback"})
        assert req(p,"GET","/api/provider/earnings")["completed_jobs"]>=1
        passed("Review saved and provider completion counter updated")
        assert next(x for x in req(a,"GET","/api/admin/bookings") if x["id"]==bid)["status"]=="completed"
        passed("Admin sees completed unpaid record")
    with closing(client()) as fresh:
        login(fresh,customer)
        saved=next(x for x in req(fresh,"GET","/api/bookings/customer/me") if x["id"]==bid)
        assert saved["status"]=="completed" and saved["tracking_reference"]==ref
        passed("New browser/API session retrieves persisted booking")
    # Credentials are not included in report; use role-scoped fictional records to verify subsequent restart.
    Path(os.environ["EP_QA_STATE"]).write_text(json.dumps({"customer":customer,"booking_id":bid,"tracking_reference":ref}))
    os.chmod(os.environ["EP_QA_STATE"],0o600)
except Exception as e:
    print("FAILED",type(e).__name__,str(e)[:500],flush=True)
    raise
finally:
    Path(os.environ["EP_QA_RESULTS"]).write_text(json.dumps(results))
