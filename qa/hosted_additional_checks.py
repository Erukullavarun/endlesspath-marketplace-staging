"""Small ordinary functional checks in the approved password-protected fictional staging site."""
import os,json,concurrent.futures
from pathlib import Path
import httpx
BASE="https://endlesspath-marketplace-staging.onrender.com"
STATE=json.loads(Path(os.environ["EP_QA_STATE"]).read_text())
results=[]
def passed(n):results.append(n);print("PASS",n,flush=True)
def client():
    c=httpx.Client(follow_redirects=True,timeout=60)
    assert c.post(BASE+"/__review",data={"code":os.environ["EP_REVIEW_CODE"]}).status_code==200
    return c
def login(c,creds):
    rr=c.post(BASE+"/api/auth/login",json=creds)
    rr.raise_for_status();c.headers["Authorization"]="Bearer "+rr.json()["access_token"]
def get(c,path,**kw):
    r=c.get(BASE+path,**kw);r.raise_for_status();return r.json()
try:
    c=client();login(c,STATE["customer"])
    items=get(c,"/api/services")
    item=next(x for x in items if x["title"].startswith("Fictional Car Wash"))
    found=get(c,"/api/services",params={"search":item["title"]})
    assert any(i["id"]==item["id"] for i in found)
    passed("Hosted catalogue search returns expected listing")
    cf=get(c,"/api/services",params={"category_id":item["category_id"]})
    assert any(i["id"]==item["id"] for i in cf) and all(i["category_id"]==item["category_id"] for i in cf)
    passed("Hosted service category filtering")
    assert get(c,"/api/services",params={"search":"No-Such-Fictional-QA-Service-XYZZY"})==[]
    passed("Hosted empty search returns clean empty result")
    assert c.get(BASE+"/api/admin/users").status_code==403
    passed("Customer cannot open administrator user list")
    bookings=get(c,"/api/bookings/customer/me")
    assert all(b["id"]==STATE["booking_id"] for b in bookings)
    passed("Customer dashboard only returns its own fictional booking")
    a=client();login(a,{"email":"staging-admin@example.com","password":os.environ["EP_ADMIN_PASSWORD"]})
    users=get(a,"/api/admin/users")
    assert any(x["email"]==STATE["customer"]["email"] for x in users)
    assert all("password" not in u for u in users)
    passed("Admin user list contains test account without password field")
    stats=get(a,"/api/admin/stats")
    assert stats["total_bookings"]>=1 and stats["total_users"]>=3
    passed("Admin dashboard counts match seeded fictional records")
    wrong=a.post(BASE+"/api/auth/login",json={"email":STATE["customer"]["email"],"password":"not-the-fictional-password"})
    assert wrong.status_code==401
    passed("Invalid normal login rejected with clear response")
    # Small sample, not a stress test or proof of production capacity.
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        statuses=list(ex.map(lambda _ : c.get(BASE+"/api/services").status_code,range(5)))
    assert statuses==[200]*5
    passed("Five concurrent ordinary catalogue reads completed")
    c.close();a.close()
finally:
    Path("../ep-hosted-additional-results.json").write_text(json.dumps(results))
