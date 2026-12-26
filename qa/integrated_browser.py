"""Local Chromium -> real compiled React -> local FastAPI, in-memory fixture DB."""
from playwright.sync_api import sync_playwright, expect
from service_journey_steps import prepare_checkout
from pathlib import Path
from datetime import datetime, timedelta
from urllib.parse import urlsplit
import sys,json
origin='http://127.0.0.1:'+sys.argv[1]
checks=[]
def mark(label): checks.append(label); print('PASS:',label,flush=True)
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 def block_external(route):
    if urlsplit(route.request.url).netloc != urlsplit(origin).netloc: route.abort()
    else: route.continue_()
 context.route('**/*',block_external)
 page=context.new_page()
 def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
 def testid(name): return page.get_by_test_id(name)
 def fit():assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
 def login(role):
    go('/login')
    testid('login-email-input').fill(role+'@example.com')
    testid('login-password-input').fill('Fictional-Loopback-Only!')
    testid('login-submit-btn').click()
    page.wait_for_url('**/'+role+'/dashboard')
    page.wait_for_load_state('networkidle')
 def logout():
    page.evaluate('localStorage.removeItem("token")')
    go('/')
 go('/')
 expect(page.get_by_role('heading',name='What can we help you with today?')).to_be_visible()
 expect(testid('logo-link').locator('img')).to_be_visible()
 assert testid('logo-link').locator('img').evaluate('(img)=>img.complete && img.naturalWidth>0')
 assert 'Powered by Brandova Solutions' in page.locator('body').inner_text();fit()
 mark('Mobile home, brand logo and credit')
 testid('home-service-search').fill('pipe');page.get_by_role('button',name='Search',exact=True).click()
 card=page.locator('[data-testid^=service-card-]').filter(has_text='Fictional provider').first;expect(card).to_be_visible()
 assert '₹599' in card.inner_text();assert 'q=pipe' in page.url;fit();mark('Real API-backed search and listed ₹599')
 login('customer');go('/services?q=pipe');card=page.locator('[data-testid^=service-card-]').filter(has_text='Fictional provider').first
 expect(card).to_be_visible();card.locator('[data-testid^=book-service-btn-]').click()
 dialog=page.get_by_role('dialog');expect(dialog).to_be_visible();prepare_checkout(dialog,address='Fictional address')
 assert dialog.get_by_test_id('cashfree-booking-btn').count()==0
 mark('Server disabled payment gate hides checkout when no merchant config')
 dialog.get_by_test_id('confirm-booking-btn').click()
 page.wait_for_url('**/customer/bookings')
 expect(page.get_by_text('Fictional pipe repair').first).to_be_visible();mark('Unpaid enquiry stored and visible in customer panel')
 go('/account-deletion');expect(testid('deletion-status')).to_contain_text('No request recorded')
 testid('deletion-password').fill('Fictional-Loopback-Only!');testid('deletion-confirm').check();testid('deletion-submit').click()
 expect(testid('deletion-status')).to_contain_text('Request recorded (not deleted)');expect(page.get_by_text('Open booking(s) still need resolution.')).to_be_visible()
 mark('Request-only deletion blocks on open booking, no false deletion')
 go('/admin/bookings');page.wait_for_url('**/');mark('Customer blocked from admin workspace')
 logout();login('provider');go('/provider/bookings')
 expect(page.get_by_text('Fictional pipe repair').first).to_be_visible()
 mark('Same unpaid enquiry visible in associated provider queue')
 logout();login('admin');go('/admin/bookings')
 expect(page.get_by_text('Fictional pipe repair').first).to_be_visible()
 expect(page.get_by_test_id('admin-booking-payment').first).to_contain_text('Unpaid enquiry')
 mark('Admin queue shows factual payment label')
 go('/admin/account-deletion');expect(page.get_by_test_id('deletion-admin-total')).to_contain_text('1 pending request(s)')
 mark('Admin queue shows pending account review only')
 browser.close()
 print(f'{len(checks)} checks passed, 0 failed',flush=True)
