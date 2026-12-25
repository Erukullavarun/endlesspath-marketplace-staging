"""Read back fictional booking after a controlled staging redeploy, using actual browser."""
import os,json,urllib.parse
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
BASE="https://endlesspath-marketplace-staging.onrender.com"
STATE=json.loads(Path(os.environ["EP_QA_STATE"]).read_text())
results=[]
def passed(msg):
    results.append(msg);print("PASS",msg,flush=True)
def enter(page):
    page.goto(BASE,wait_until="domcontentloaded",timeout=90000)
    page.get_by_role("textbox",name="Review code").fill(os.environ["EP_REVIEW_CODE"])
    page.get_by_role("button",name="Continue").click()
    page.wait_for_url(BASE+"/")
def login(page,credentials,role):
    page.goto(BASE+"/login")
    page.get_by_test_id("login-email-input").fill(credentials["email"])
    page.get_by_test_id("login-password-input").fill(credentials["password"])
    page.get_by_test_id("login-submit-btn").click()
    page.wait_for_url(f"**/{role}/dashboard",timeout=30000)
def context(browser,viewport,is_mobile=False):
    c=browser.new_context(viewport=viewport,is_mobile=is_mobile,has_touch=is_mobile)
    c.route("**/*",lambda r:r.continue_() if r.request.url.startswith(BASE+"/") else r.abort())
    return c
try:
    proxy=os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=os.environ["QA_CHROMIUM"],headless=True,args=["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking"],**({"proxy":{"server":proxy}} if proxy else {}))
        c=context(b,{"width":390,"height":844},True).new_page()
        enter(c)
        expect(c.get_by_text("Private review",exact=True)).to_have_count(0)
        passed("Mobile hosted frontend private review gate works")
        login(c,STATE["customer"],"customer")
        expect(c.get_by_text("Credits",exact=True)).to_be_visible()
        passed("Mobile browser customer signs in after redeploy")
        c.goto(BASE+"/customer/bookings")
        expect(c.get_by_test_id("booking-tracking")).to_contain_text("Completed")
        expect(c.get_by_test_id("booking-tracking")).to_contain_text("Unpaid enquiry")
        passed("Completed booking survives backend redeploy in actual Atlas database")
        expect(c.get_by_text("Provider shared approximate location",exact=False)).to_have_count(0)
        passed("Completed booking does not retain provider location in customer view")
        if c.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2"):
            passed("Mobile bookings view fits viewport")
        else:raise RuntimeError("Horizontal overflow in mobile bookings view")
        a=context(b,{"width":1280,"height":800}).new_page()
        enter(a)
        login(a,{"email":"staging-admin@example.com","password":os.environ["EP_ADMIN_PASSWORD"]},"admin")
        a.get_by_test_id("manage-bookings-btn").click()
        expect(a.get_by_test_id("admin-booking-record").filter(has_text="Fictional Car Wash")).to_contain_text("completed")
        passed("Hosted admin dashboard retains completed unpaid booking after redeploy")
        b.close()
except Exception as e:
    print("FAILED",type(e).__name__,str(e)[:500],flush=True);raise
finally:
    Path(os.environ["EP_BROWSER_RESULTS"]).write_text(json.dumps(results))
