"""Local browser -> real backend assignment E2E using fictional users only."""
from playwright.sync_api import sync_playwright, expect
from service_journey_steps import prepare_checkout
from datetime import datetime, timedelta
from urllib.parse import urlsplit
import sys
origin='http://127.0.0.1:'+sys.argv[1]
passed=[]
def mark(label): passed.append(label); print('PASS:',label,flush=True)
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 context.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
 page=context.new_page()
 def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
 def testid(name):return page.get_by_test_id(name)
 def login(alias,role=None):
    page.evaluate('localStorage.removeItem("token")')
    go('/login');testid('login-email-input').fill(alias+'@example.com');testid('login-password-input').fill('Fictional-Loopback-Only!');testid('login-submit-btn').click();page.wait_for_url('**/'+(role or alias)+'/dashboard')
 def fit():assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
 go('/')
 login('customer');go('/services?q=pipe')
 card=page.locator('[data-testid^=service-card-]').filter(has_text='Fictional provider').first;expect(card).to_be_visible()
 card.locator('[data-testid^=book-service-btn-]').click();dialog=page.get_by_role('dialog');expect(dialog).to_be_visible();prepare_checkout(dialog,address='Fictional address')
 consent=testid('allow-partner-reassignment');expect(consent).not_to_be_checked()
 consent.check();dialog.get_by_role('button',name='Close').click()
 card.locator('[data-testid^=book-service-btn-]').click();prepare_checkout(dialog,address='Fictional address');expect(consent).not_to_be_checked();mark('Optional consent defaults false and resets when dialogue closes')
 consent.check()
 dialog.get_by_test_id('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings')
 expect(page.get_by_text('Fictional pipe repair').first).to_be_visible();mark('Consented unpaid enquiry created by customer')
 login('admin');go('/admin/bookings')
 row=page.get_by_test_id('admin-booking-record').first;expect(row).to_contain_text('Fictional provider')
 button=row.locator('[data-testid^=assignment-open-]');expect(button).to_be_visible();booking_id=button.get_attribute('data-testid').removeprefix('assignment-open-')
 button.click();select=testid('assignment-option-'+booking_id);expect(select).to_be_visible()
 select.select_option(label='Fictional alternate provider · Fictional pipe repair');expect(testid('assignment-submit-'+booking_id)).to_be_disabled()
 testid('assignment-confirm-'+booking_id).check();testid('assignment-submit-'+booking_id).click()
 expect(row).to_contain_text('Fictional alternate provider');expect(row).to_contain_text('₹599');expect(row).to_contain_text('Unpaid enquiry');fit()
 mark('Admin assigns approved equivalent provider with unchanged price and unpaid status')
 login('provider');go('/provider/bookings')
 expect(page.get_by_test_id('booking-'+booking_id)).to_have_count(0)
 token=page.evaluate('localStorage.getItem("token")')
 r=page.request.patch(origin+'/api/bookings/'+booking_id+'/status',headers={'Authorization':'Bearer '+token},data={'status':'accepted'})
 assert r.status==403
 mark('Old provider loses queue visibility and direct status permission')
 login('partner','provider');go('/provider/bookings')
 row=testid('booking-'+booking_id);expect(row).to_be_visible();expect(row.get_by_test_id('assigned-by-endless-path')).to_be_visible()
 testid('accept-'+booking_id).click();expect(testid('advance-'+booking_id)).to_be_visible()
 mark('New provider accepts via real backend and status advances')
 login('customer');go('/customer/bookings');expect(testid('assigned-by-endless-path')).to_be_visible()
 expect(page.get_by_text('Fictional alternate provider',exact=False).first).to_be_visible()
 expect(page.get_by_text('Accepted',exact=True).first).to_be_visible();mark('Customer sees new partner and accepted status')
 browser.close()
 print(f'{len(passed)} checks passed, 0 failed')
