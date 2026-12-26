"""Synthetic loopback-only viewport snapshots and geometry checks."""
from playwright.sync_api import sync_playwright, expect
from urllib.parse import urlsplit
import sys
origin='http://127.0.0.1:'+sys.argv[1]
matches=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
    ctx=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
    page=ctx.new_page();page.set_default_timeout(25000)
    def shot(name, selector):
        expect(page.locator(selector).first).to_be_visible()
        page.wait_for_timeout(300)
        width=page.evaluate('({scroll:document.documentElement.scrollWidth,width:window.innerWidth})')
        assert width['scroll']<=width['width']+1, (name,width)
        page.screenshot(path=f'polished-{name}.png',full_page=True,animations='disabled')
        print('PASS',name,width,flush=True)
    def login(role):
        page.goto(origin+'/login');page.evaluate('localStorage.removeItem("token")');page.reload()
        page.get_by_test_id('login-email-input').fill(role+'@example.com')
        page.get_by_test_id('login-password-input').fill('Fictional-Loopback-Only!')
        page.get_by_test_id('login-submit-btn').click()
        page.wait_for_url('**/'+role+'/dashboard')
    page.goto(origin+'/login');shot('mobile-login','[data-testid="login-submit-btn"]')
    login('customer');shot('mobile-customer','[data-testid="dashboard-total-bookings"]')
    page.get_by_test_id('mobile-nav-home').click()
    shot('mobile-home','.market-hero')
    page.get_by_test_id('mobile-nav-services').click()
    shot('mobile-services','.market-page')
    page.set_viewport_size({'width':1200,'height':900});page.get_by_test_id('logo-link').click()
    shot('desktop-home','.market-hero')
    login('provider');shot('desktop-provider','h1')
    login('admin');shot('desktop-admin','h1')
    b.close()
