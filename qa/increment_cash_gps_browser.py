"""Cash UI -> actual isolated backend + fake Mongo, mobile browser; no external calls."""
from playwright.sync_api import sync_playwright, expect
from datetime import datetime,timedelta
from urllib.parse import urlsplit
import sys
origin='http://127.0.0.1:'+sys.argv[1]
passed=[]
def mark(label):passed.append(label);print('PASS:',label,flush=True)
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
    ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,geolocation={'latitude':0.123456,'longitude':0.654321,'accuracy':10},permissions=['geolocation'])
    # Deterministic fresh synthetic geolocation in the local browser fixture.
    # This intentionally does not certify Chromium/Android OS geolocation.
    ctx.add_init_script("""const gpsFixture={__fixture:true,getCurrentPosition:ok=>setTimeout(()=>ok({coords:{latitude:0.123456,longitude:0.654321,accuracy:10},timestamp:Date.now()}),0)};Object.defineProperty(navigator,'geolocation',{configurable:true,value:gpsFixture});""")
    ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
    page=ctx.new_page();page.set_default_timeout(45000);expect.set_options(timeout=30000)
    page.on("response",lambda resp:print("GPS fixture HTTP",resp.status,resp.request.method,flush=True) if any(x in resp.url for x in ("/job-pin","/live-location","/status")) else None)
    def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
    def tid(name):return page.get_by_test_id(name)
    def login(role):
        page.evaluate('localStorage.removeItem("token")')
        go('/login');tid('login-email-input').fill(role+'@example.com');tid('login-password-input').fill('Fictional-Loopback-Only!');tid('login-submit-btn').click();page.wait_for_url('**/'+role+'/dashboard')
    def fit():assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
    go('/');assert page.url.endswith('/login');assert page.evaluate('navigator.geolocation.__fixture===true');expect(tid('login-submit-btn')).to_be_visible();expect(tid('register-link')).to_have_count(0);assert page.request.get(origin+'/api/services').status==401;mark('Direct login without review code, registration hidden and unauthenticated catalog blocked');login('customer');go('/services?q=pipe')
    card=page.locator('[data-testid^=service-card-]').filter(has_text='Fictional provider').first;expect(card).to_be_visible();card.locator('[data-testid^=book-service-btn-]').click()
    dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
    expect(tid('booking-method-enquiry')).to_be_checked();expect(tid('digital-unavailable')).to_be_visible();expect(tid('cashfree-booking-btn')).to_have_count(0)
    mark('Standard enquiry default; unconfigured card/UPI checkout remains disabled')
    tid('allow-partner-reassignment').check();tid('booking-method-cash').check()
    expect(tid('allow-partner-reassignment')).to_have_count(0);expect(tid('cash-booking-explanation')).to_contain_text('No upfront payment');expect(tid('cash-booking-explanation')).to_contain_text('no admin reassignment');fit()
    mark('Cash explicitly selects listed partner; no upfront payment and reassignment disabled')
    tid('booking-date-input').fill((datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'))
    tid('booking-address-input').fill('Fictional address');tid('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings')
    cash=page.locator('[data-testid^=cash-record-]').filter(has_text='Cash at service').first;expect(cash).to_be_visible()
    bid=cash.get_attribute('data-testid').removeprefix('cash-record-')
    expect(cash).to_contain_text('Cash due after service (not paid)');expect(cash).to_contain_text('₹599.00')
    mark('Customer cash booking persisted at server-owned ₹599, status cash due')
    customer_token=page.evaluate('localStorage.getItem("token")')
    pin=page.get_by_test_id('customer-job-pin').first
    expect(pin).to_be_visible()
    expect(pin.get_by_role('button',name='Save current GPS as job pin')).to_be_disabled()
    pin.locator('input[type=checkbox]').check()
    pin.get_by_role('button',name='Save current GPS as job pin').click()
    expect(page.get_by_text('Consented job pin:',exact=False).first).to_be_visible()
    mark('Customer explicitly opts in and saves a simulated fixed GPS pin via actual local API')
    login('provider');go('/provider/bookings')
    cash=tid('cash-record-'+bid);expect(cash).to_be_visible();expect(tid('cash-choose-report-'+bid)).to_have_count(0)
    tid('accept-'+bid).click()
    expect(tid('advance-'+bid)).to_contain_text('Begin travel')
    expect(page.get_by_text('Consented job pin:',exact=False).first).to_be_visible()
    tid('advance-'+bid).click()
    expect(tid('advance-'+bid)).to_contain_text('Arrived / Start service')
    live=page.get_by_test_id('provider-live-tracking').first
    expect(live).to_be_visible()
    expect(live.get_by_role('button',name='Start live GPS sharing')).to_be_disabled()
    live.locator('input[type=checkbox]').check()
    live.get_by_role('button',name='Start live GPS sharing').click()
    # Read the actual customer API via the customer token in this isolated fixture.
    def customer_booking():
        response=page.request.get(origin+'/api/bookings/customer/me',headers={'Authorization':'Bearer '+customer_token})
        return next(row for row in response.json() if row['id']==bid)
    for _ in range(20):
        if customer_booking().get('provider_live_location'):break
        page.wait_for_timeout(500)
    fresh=customer_booking().get('provider_live_location')
    assert fresh and fresh['latitude']==0.123456, live.inner_text()
    mark('Partner consent creates fresh simulated point visible only on assigned customer API')
    tid('advance-'+bid).click()
    expect(tid('finish-track-'+bid)).to_be_visible()
    # Keyboard/click review alternative; the separate browser suite exercises actual touch swipe.
    tid('advance-'+bid).click()
    expect(tid('finish-confirm-'+bid)).to_be_visible()
    tid('finish-confirm-'+bid).click()
    expect(tid('cash-choose-report-'+bid)).to_be_visible()
    closed=customer_booking()
    assert closed["status"]=="completed" and closed.get("provider_live_location") is None and closed.get("customer_job_pin") is None and closed.get("provider_location") is None
    mark('Confirmed service completion revokes simulated tracking and clears job pin')
    expect(tid('cash-choose-report-'+bid)).to_be_visible();expect(cash).to_contain_text('Cash due after service (not paid)')
    mark('Provider completes job; cash stays due until separate report')
    tid('cash-choose-report-'+bid).click();expect(tid('cash-submit-'+bid)).to_be_visible();expect(cash).to_contain_text('I received this exact cash amount')
    tid('cash-submit-'+bid).click();expect(cash).to_contain_text('Partner reported cash');fit()
    mark('Assigned provider explicitly reports exact cash amount; no paid claim')
    login('customer');go('/customer/bookings')
    cash=tid('cash-record-'+bid);expect(tid('cash-choose-confirm-'+bid)).to_be_visible();expect(tid('cash-choose-dispute-'+bid)).to_be_visible()
    tid('cash-choose-confirm-'+bid).click();expect(cash).to_contain_text('I confirm that I paid this exact amount');tid('cash-submit-'+bid).click();expect(cash).to_contain_text('Customer acknowledged report')
    mark('Customer chooses confirmation; manual statement persists, dispute action separate')
    login('admin');go('/admin/bookings')
    cash=tid('cash-record-'+bid);expect(tid('cash-choose-reconcile-'+bid)).to_be_visible();tid('cash-choose-reconcile-'+bid).click();expect(cash).to_contain_text('not a verified payment');tid('cash-submit-'+bid).click()
    expect(cash).to_contain_text('Cash statements reconciled (not independently verified)');expect(cash).to_contain_text('not a payment receipt');expect(tid('cash-choose-reconcile-'+bid)).to_have_count(0);fit()
    mark('Admin records matching statements, no verified receipt or payout claim')
    go('/admin/dashboard');expect(page.get_by_text('Live revenue not available',exact=False).first).to_be_visible(timeout=10000)
    mark('Admin dashboard still available after cash record')
    browser.close()
print(f'{len(passed)} local browser checks passed; no real payments or messages.',flush=True)
