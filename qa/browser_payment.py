"""Browser integration tests using a fictional gateway and mock JS SDK; no payment provider contacted."""
import json,os,sys,secrets,subprocess,time,urllib.request
from datetime import datetime,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from browser_journey import BASE,ROOT,login,context
results=[]
def passed(text):results.append(text);print("PASS",text,flush=True)
def run(mode):
    env={**os.environ,"QA_FAKE_CASHFREE":mode}
    log=open(ROOT.parent/("ep-browser-payment-server-"+mode+".log"),"w")
    creds_path=ROOT/"qa-local-credentials.json"
    proc=subprocess.Popen([str(ROOT/".qa-venv/bin/python"),str(ROOT/"qa/serve_local_preview.py")],cwd=ROOT,env=env,stdout=log,stderr=log)
    try:
        for _ in range(25):
            try:
                if urllib.request.urlopen(BASE+'/api/',timeout=1).status==200:break
            except Exception:time.sleep(1)
        else:raise RuntimeError("Local preview unreachable")
        creds=json.loads(creds_path.read_text())
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=os.getenv("QA_CHROMIUM","/usr/bin/chromium"),headless=True,args=["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking"])
            cc=context(b)
            cc.route("https://sdk.cashfree.com/js/v3/cashfree.js",lambda route:route.fulfill(content_type="application/javascript",body="window.Cashfree=()=>({checkout:async()=>({})});"))
            c=cc.new_page();c.goto(BASE+"/register")
            customer={"email":"sandbox-customer@example.com","password":"Fictional-"+secrets.token_hex(8)}
            c.get_by_test_id("register-name-input").fill("Sandbox customer")
            c.get_by_test_id("register-phone-input").fill("0000000000")
            c.get_by_test_id("register-email-input").fill(customer["email"])
            c.get_by_test_id("register-password-input").fill(customer["password"])
            c.get_by_test_id("role-customer-btn").click();c.get_by_test_id("register-submit-btn").click()
            c.wait_for_url("**/login");login(c,customer,"customer")
            c.goto(BASE+"/services");expect(c.get_by_text("Fictional Car Wash",exact=True)).to_be_visible()
            c.get_by_role("button",name="Book Now").click()
            c.get_by_test_id("booking-date-input").fill((datetime.now()+timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"))
            c.get_by_test_id("cashfree-booking-btn").click();c.wait_for_url("**/customer/bookings",timeout=15000)
            pp=context(b);v=pp.new_page();login(v,creds["provider"],"provider");v.goto(BASE+"/provider/bookings")
            aa=context(b);a=aa.new_page();login(a,creds["admin"],"admin");a.goto(BASE+"/admin/bookings")
            if mode=="paid":
                expect(c.get_by_test_id("booking-tracking")).to_contain_text("Sandbox paid (no real money)")
                expect(v.get_by_test_id("booking-tracking")).to_contain_text("Sandbox paid (no real money)")
                expect(a.get_by_test_id("admin-booking-record")).to_contain_text("sandbox paid (no real money)")
                expect(a.get_by_test_id("admin-booking-record")).to_contain_text("599")
                passed("Fictional ₹599 checkout appears paid in all three panels")
                c.goto(BASE+"/customer/dashboard")
                c.get_by_test_id("subscribe-monthly-btn").click()
                expect(c.get_by_text("Active",exact=True)).to_be_visible(timeout=15000)
                passed("Fictional monthly checkout activates subscription")
            else:
                expect(c.get_by_text("Pending sandbox checkouts",exact=False)).to_be_visible()
                expect(v.get_by_text("No booking requests yet",exact=False)).to_be_visible()
                expect(a.get_by_text("No bookings yet.",exact=True)).to_be_visible()
                passed("Pending fictional checkout creates no paid provider/admin booking")
            b.close()
    finally:
        proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill()
        log.close()
        if creds_path.exists():creds_path.unlink()
if __name__=="__main__":
    try:
        run("paid");run("pending")
    finally:
        (ROOT.parent/"ep-browser-payment-results.json").write_text(json.dumps(results))
