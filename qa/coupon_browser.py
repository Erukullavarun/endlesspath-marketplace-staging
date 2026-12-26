"""Compiled React, actual loopback API/mocked DB, external requests intercepted."""
from playwright.sync_api import sync_playwright,expect
from service_journey_steps import prepare_checkout
from urllib.parse import urlsplit
from datetime import datetime,timedelta
import sys
origin='http://127.0.0.1:'+sys.argv[1]
checks=[];calls=[]
def mark(s):checks.append(s);print('PASS:',s,flush=True)
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
    ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    external=[]
    def route(r):
        if urlsplit(r.request.url).netloc!=urlsplit(origin).netloc:
            external.append(r.request.url);r.abort()
        else:r.continue_()
    ctx.route('**/*',route)
    page=ctx.new_page();page.set_default_timeout(30000)
    page.on('request',lambda r:calls.append((r.method,urlsplit(r.url).path)))
    def t(id):return page.get_by_test_id(id)
    def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
    def login(email,role):
        go('/');page.evaluate('localStorage.removeItem("token")')
        go('/login');t('login-email-input').fill(email+'@example.com')
        t('login-password-input').fill('Fictional-Loopback-Only!');t('login-submit-btn').click()
        page.wait_for_url('**/'+role+'/dashboard')
    def dialog():
        go('/services');card=page.locator('[data-testid^=service-card-]').first
        expect(card).to_be_visible();card.locator('[data-testid^=book-service-btn-]').click()
        expect(page.get_by_role('dialog')).to_be_visible();prepare_checkout(page.get_by_role('dialog'))
    login('admin','admin')
    expect(t('coupon-admin')).to_be_visible()
    t('admin-coupon-code').fill('QA5OFF')
    t('admin-coupon-value').fill('5')
    t('admin-coupon-expiry').fill((datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'))
    t('admin-coupon-uses').fill('3')
    t('admin-coupon-create').click()
    expect(t('admin-coupon-toggle-QA5OFF')).to_have_text('Activate quote only')
    mark('Admin makes inactive code deliberately')
    t('admin-coupon-toggle-QA5OFF').click()
    expect(t('admin-coupon-toggle-QA5OFF')).to_have_text('Deactivate quote')
    mark('Admin explicitly activates quote only')
    login('basic','customer');dialog()
    expect(t('coupon-ineligible')).to_be_visible();assert t('coupon-code').count()==0
    mark('Basic customer denied coupon access')
    login('customer','customer');dialog()
    expect(t('coupon-code')).to_be_visible()
    t('coupon-code').fill('INVALID')
    t('coupon-apply').click();expect(t('coupon-error')).to_be_visible()
    expect(t('confirm-booking-btn')).to_be_disabled()
    mark('Invalid code cannot create booking/payment by mistake')
    t('coupon-code').fill('qa5off');t('coupon-apply').click()
    expect(t('coupon-quote')).to_be_visible()
    expect(t('coupon-quote')).to_contain_text('₹599.00')
    expect(t('coupon-quote')).to_contain_text('₹29.95')
    expect(t('coupon-quote')).to_contain_text('₹569.05')
    expect(t('confirm-booking-btn')).to_be_disabled()
    assert not any(m=='POST' and path in ('/api/bookings','/api/cashfree/checkout') for m,path in calls)
    mark('Eligible Advance user receives authoritative projection; no booking or payment created')
    expect(t('coupon-quote-only')).to_contain_text('not booked, reserved or payable')
    t('coupon-remove').click();expect(t('confirm-booking-btn')).to_be_enabled()
    expect(t('coupon-code')).to_have_value('')
    mark('Explicit removal restores undiscounted booking option')
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
    mark('Mobile code controls fit viewport')
    assert not any(m=='POST' and path in ('/api/bookings','/api/cashfree/checkout') for m,path in calls)
    browser.close()
    print(f'{len(checks)} passed, 0 failed; {len(external)} external requests blocked; no booking/checkout calls')
