"""Actual local browser through OTP UI and backend, with mock delivery only."""
import os,sys,subprocess,tempfile,time,urllib.request,json,secrets
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];BASE="http://127.0.0.1:8766"
results=[]
def passed(t):results.append(t);print("PASS",t,flush=True)
proc=None
try:
 with tempfile.TemporaryDirectory() as tmp:
    capture=Path(tmp)/"delivery.json"
    env={**os.environ,"QA_OTP_CAPTURE":str(capture)}
    log=open(ROOT.parent/"ep-otp-browser-server.log","w")
    proc=subprocess.Popen([str(ROOT/".qa-venv/bin/python"),str(ROOT/"qa/serve_local_otp_preview.py")],env=env,cwd=ROOT,stdout=log,stderr=log)
    for _ in range(35):
        try:
            if urllib.request.urlopen(BASE+"/api/",timeout=1).status==200:break
        except Exception:time.sleep(.5)
    else:raise RuntimeError("Local OTP app not available")
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ["QA_CHROMIUM"],headless=True,args=["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking"])
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.route("**/*",lambda r:r.continue_() if r.request.url.startswith(BASE+"/") else r.abort())
        c=ctx.new_page();c.goto(BASE+"/register")
        email="fictional-otp@example.com";pw=secrets.token_urlsafe(24)
        for field,value in {"name":"Fictional OTP QA","phone":"9000000000","email":email,"password":pw}.items():c.get_by_test_id("register-"+field+"-input").fill(value)
        c.get_by_test_id("role-customer-btn").click();c.get_by_test_id("register-submit-btn").click()
        c.wait_for_url("**/login")
        passed("Fictional mobile signup")
        c.get_by_test_id("login-email-input").fill(email);c.get_by_test_id("login-password-input").fill(pw);c.get_by_test_id("login-submit-btn").click()
        expect(c.get_by_test_id("login-otp-input")).to_be_visible()
        assert c.evaluate("localStorage.getItem('token')") is None
        assert capture.exists()
        passed("Actual browser OTP challenge shown; no session before verification")
        code=json.loads(capture.read_text())["code"]
        c.get_by_test_id("login-otp-input").fill(code)
        c.get_by_test_id("login-submit-btn").click();c.wait_for_url("**/customer/dashboard",timeout=15000)
        expect(c.get_by_text("Credits",exact=True)).to_be_visible()
        assert bool(c.evaluate("localStorage.getItem('token')"))
        passed("Verified fictional OTP unlocks customer dashboard")
        browser.close()
    proc.terminate();proc.wait(timeout=5);proc=None;log.close()
finally:
 if proc and proc.poll() is None:proc.terminate();proc.wait(timeout=5)
 (ROOT.parent/"ep-otp-browser-results.json").write_text(json.dumps(results))
