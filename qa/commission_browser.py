"""Actual compiled browser on loopback fictional Cashfree fixture. No real payments."""
import sys
from datetime import datetime,timedelta
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
from service_journey_steps import prepare_checkout
origin='http://127.0.0.1:'+sys.argv[1]
checks=[]
def mark(s):checks.append(s);print('PASS:',s,flush=True)
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 ctx=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
 ctx.add_init_script("""window.Cashfree=({mode})=>({checkout:async x=>{if(mode!=='sandbox'||!x.paymentSessionId.startsWith('fictional-ep_'))throw Error('Not a fixture');return {};}});""")
 page=ctx.new_page();page.set_default_timeout(45000);expect.set_options(timeout=30000)
 def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
 def T(name):return page.get_by_test_id(name)
 def login(role):
  page.evaluate('localStorage.removeItem("token")');go('/login');T('login-email-input').fill(role+'@example.com');T('login-password-input').fill('Fictional-Loopback-Only!');T('login-submit-btn').click();page.wait_for_url('**/'+role+'/dashboard')
 def dialog(title):
  go('/services');card=page.locator('[data-testid^=service-card-]').filter(has_text=title).first;card.locator('[data-testid^=book-service-btn-]').click();d=page.get_by_role('dialog');expect(d).to_be_visible();return prepare_checkout(d,address='Fictional address')
 def customer_booking(title):
  response=page.request.get(origin+'/api/bookings/customer/me',headers={'Authorization':'Bearer '+page.evaluate('localStorage.getItem("token")')});assert response.status==200;return next(x for x in response.json() if x['service_title']==title)
 go('/');login('customer');d=dialog('Fictional ₹1 success');d.get_by_test_id('cashfree-booking-btn').click();page.wait_for_url('**/customer/bookings');expect(page.get_by_role('dialog')).to_have_count(0);expect(page.get_by_text('Fictional ₹1 success',exact=True)).to_be_visible();data=customer_booking('Fictional ₹1 success');assert data['price']==1 and data['commission_breakdown'] is None;expect(T('commission-breakdown')).to_have_count(0)
 mark('Customer sandbox booking remains exactly ₹1, no extra fee or partner split exposed')
 d=dialog('Fictional ₹1 pending');d.get_by_test_id('booking-method-cash').check();d.get_by_test_id('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings');expect(page.get_by_role('dialog')).to_have_count(0);expect(page.get_by_text('Fictional ₹1 pending',exact=True)).to_be_visible();cash=customer_booking('Fictional ₹1 pending');assert cash['price']==1 and cash['cash_expected_amount_paise']==100 and cash['commission_breakdown'] is None;bid=cash['id']
 mark('Cash at service booking retains full ₹1 customer total')
 login('provider');go('/provider/dashboard');expect(T('commission-group-sandbox_projection')).to_contain_text('₹0.90');expect(T('commission-group-unconfirmed_projection')).to_contain_text('₹0.90');expect(T('provider-payout-unavailable')).to_be_visible();go('/provider/bookings')
 sandbox=page.locator('[data-testid^=provider-booking-]').filter(has_text='Fictional ₹1 success')
 # Use actual commission readout, without assuming surrounding card test IDs.
 expect(T('commission-breakdown').filter(has_text='Sandbox test only')).to_contain_text('₹0.10');expect(T('commission-breakdown').filter(has_text='Sandbox test only')).to_contain_text('₹0.90')
 expect(T('commission-breakdown').filter(has_text='Unconfirmed booking projection')).to_contain_text('₹0.90')
 assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
 mark('Partner sees own 10/90 projected split, separates sandbox and outstanding cash, no payout claim')
 T('accept-'+bid).click();expect(T('advance-'+bid)).to_contain_text('Begin travel');T('advance-'+bid).click();expect(T('advance-'+bid)).to_contain_text('Arrived / Start service');T('advance-'+bid).click();expect(T('finish-track-'+bid)).to_be_visible();T('advance-'+bid).click();expect(T('finish-confirm-'+bid)).to_be_visible();T('finish-confirm-'+bid).click();expect(T('cash-choose-report-'+bid)).to_be_visible();T('cash-choose-report-'+bid).click();T('cash-submit-'+bid).click();expect(T('cash-record-'+bid)).to_contain_text('Partner reported cash')
 login('customer');go('/customer/bookings');expect(T('cash-choose-confirm-'+bid)).to_be_visible();T('cash-choose-confirm-'+bid).click();T('cash-submit-'+bid).click();expect(T('cash-record-'+bid)).to_contain_text('Customer acknowledged report');expect(T('commission-breakdown')).to_have_count(0)
 login('admin');go('/admin/bookings');expect(T('cash-choose-reconcile-'+bid)).to_be_visible();T('cash-choose-reconcile-'+bid).click();T('cash-submit-'+bid).click();expect(T('cash-record-'+bid)).to_contain_text('Cash statements reconciled');expect(T('commission-breakdown').filter(has_text='Manual cash statements')).to_contain_text('₹0.90');go('/admin/dashboard')
 expect(T('commission-group-manual_cash_projection')).to_contain_text('₹0.10');expect(T('commission-group-manual_cash_projection')).to_contain_text('₹0.90');expect(T('commission-group-sandbox_projection')).to_contain_text('₹0.10');expect(page.get_by_text('Live revenue not available',exact=False)).to_be_visible();expect(T('commission-summary')).to_contain_text('No settlement has been verified')
 assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
 mark('Admin separate cash and sandbox projection totals persist after manual cash confirmations; live revenue and settlement remain unavailable')
 b.close()
print(len(checks),'fictional loopback commission scenarios passed.',flush=True)
