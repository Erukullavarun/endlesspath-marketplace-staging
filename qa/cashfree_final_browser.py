"""Actual compiled app to loopback mock-provider backend. No external gateway/SDK or payment."""
from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
from datetime import datetime,timedelta
import sys
origin='http://127.0.0.1:'+sys.argv[1]
passed=[]
def mark(label):passed.append(label);print('PASS:',label,flush=True)
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 # No SDK network; simulate checkout promise rejected even when authoritative backend says paid.
 context.add_init_script("""window.Cashfree=({mode})=>({checkout:async options=>{
     if(mode!=='sandbox'||!options.paymentSessionId.startsWith('fictional-ep_'))throw Error('Unmapped test gateway');
     localStorage.setItem('qa_fictional_sdk_count',String(Number(localStorage.getItem('qa_fictional_sdk_count')||0)+1));
     throw Error('Synthetic SDK interrupted');
 }});""")
 external=[]
 faults={'history':False,'confirm':False}
 def route(r):
    if urlsplit(r.request.url).netloc!=urlsplit(origin).netloc:external.append(r.request.url);r.abort()
    elif faults['history'] and urlsplit(r.request.url).path=='/api/cashfree/checkouts':r.fulfill(status=502,content_type='application/json',body='{"detail":"Fictional status outage"}')
    elif faults['confirm'] and urlsplit(r.request.url).path.endswith('/confirm'):r.fulfill(status=502,content_type='application/json',body='{"detail":"Fictional confirmation outage"}')
    else:r.continue_()
 context.route('**/*',route)
 page=context.new_page();page.set_default_timeout(45000);expect.set_options(timeout=30000)
 def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
 def tid(name):return page.get_by_test_id(name)
 def login(role):
    page.evaluate('localStorage.removeItem("token")');go('/login');tid('login-email-input').fill(role+'@example.com')
    tid('login-password-input').fill('Fictional-Loopback-Only!');tid('login-submit-btn').click();page.wait_for_url('**/'+role+'/dashboard')
 def card(name):return page.locator('[data-testid^=service-card-]').filter(has_text=name).first
 def dialog(name):
    go('/services');c=card(name);expect(c).to_be_visible();c.locator('[data-testid^=book-service-btn-]').click();d=page.get_by_role('dialog');expect(d).to_be_visible();return d
 def prepare(d,input_price):
    expect(d.get_by_test_id('cashfree-booking-btn')).to_contain_text(input_price)
    d.get_by_test_id('booking-date-input').fill((datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'))
    d.get_by_test_id('booking-address-input').fill('Fictional address')
 def bookings():
    token=page.evaluate('localStorage.getItem("token")')
    return page.request.get(origin+'/api/bookings/customer/me',headers={'Authorization':'Bearer '+token}).json()
 go('/');login('customer')
 d=dialog('Fictional invalid price')
 expect(d.get_by_test_id('cashfree-booking-btn')).to_have_count(0);expect(d.get_by_test_id('digital-unavailable')).to_be_visible()
 mark('Configured fictional sandbox does not expose checkout for ineligible sub-₹1 service')
 families=d.get_by_test_id('online-payment-families')
 for label in ('UPI','Credit / debit card','Net banking','Wallets'):expect(families.get_by_text(label,exact=True)).to_be_visible()
 expect(d.get_by_test_id('online-payment-availability')).to_have_text('Not available');expect(d.get_by_test_id('online-payment-methods').locator('input')).to_have_count(0)
 mark('Supported online payment families are informational when ineligible; no card fields or payment action')
 d=dialog('Fictional ₹1 success');prepare(d,'₹1')
 expect(d.get_by_test_id('online-payment-availability')).to_have_text('Test only')
 families=d.get_by_test_id('online-payment-families')
 for label in ('UPI','Credit / debit card','Net banking','Wallets'):expect(families.get_by_text(label,exact=True)).to_be_visible()
 expect(d.get_by_test_id('online-payment-methods').locator('input')).to_have_count(0)
 assert d.evaluate('(dialog)=>dialog.scrollWidth<=dialog.clientWidth+1')
 mark('Eligible mobile sandbox presents all enabled-gateway method families through a single secure action without overflow')
 d.get_by_test_id('cashfree-booking-btn').click()
 page.wait_for_url('**/customer/bookings')
 expect(page.get_by_text('Fictional ₹1 success',exact=True).first).to_be_visible()
 rows=[b for b in bookings() if b['service_title']=='Fictional ₹1 success']
 assert len(rows)==1 and rows[0]['price']==1 and rows[0]['payment_mode']=='cashfree_sandbox' and rows[0]['payment_status']=='paid'
 mark('₹1 server-validated fixture checkout survives synthetic SDK interruption and confirms one sandbox booking')
 d=dialog('Fictional ₹1 pending');prepare(d,'₹1')
 d.get_by_test_id('cashfree-booking-btn').click();page.wait_for_url('**/customer/bookings')
 expect(page.get_by_text('Recent payment checkouts')).to_be_visible()
 expect(page.get_by_text('Fictional ₹1 pending',exact=False).first).to_be_visible()
 assert not any(b['service_title']=='Fictional ₹1 pending' for b in bookings())
 page.get_by_role('button',name='Check status',exact=True).first.click()
 expect(page.get_by_text('Fictional ₹1 pending',exact=False).first).to_be_visible()
 mark('Failed/pending simulated checkout stays unfulfilled and status can be checked')
 faults['history']=True;go('/customer/bookings')
 expect(tid('checkout-load-error')).to_be_visible();expect(page.get_by_text('Do not start another payment',exact=False)).to_be_visible();assert not any(b['service_title']=='Fictional ₹1 pending' for b in bookings())
 faults['history']=False;page.get_by_role('button',name='Retry payment status').click();expect(page.get_by_text('Fictional ₹1 pending',exact=False)).to_be_visible();expect(page.get_by_text('Payment not confirmed yet',exact=False)).to_be_visible()
 mark('Interrupted payment history shows warning, retry restores authoritative pending checkout')
 faults['confirm']=True;page.get_by_role('button',name='Check status',exact=True).first.click();expect(tid('checkout-load-error')).to_be_visible();expect(page.get_by_text('last loaded record',exact=False)).to_be_visible();expect(page.get_by_role('button',name='Resume checkout')).to_be_disabled()
 faults['confirm']=False;page.get_by_role('button',name='Retry payment status').click();expect(page.get_by_role('button',name='Resume checkout')).to_be_enabled()
 mark('Gateway confirmation interruption preserves existing record and blocks stale resume until retry')
 d=dialog('Fictional ₹1 review');prepare(d,'₹1')
 d.get_by_test_id('cashfree-booking-btn').click();page.wait_for_url('**/customer/bookings')
 expect(page.get_by_text('Support review required; do not pay again',exact=False)).to_be_visible()
 assert not any(b['service_title']=='Fictional ₹1 review' for b in bookings())
 review=page.get_by_text('Fictional ₹1 review',exact=False).first.locator('..')
 expect(review.get_by_role('button',name='Resume checkout')).to_have_count(0)
 mark('Mismatch enters visible support review, cannot resume, no booking created')
 assert int(page.evaluate('localStorage.getItem("qa_fictional_sdk_count")'))==3
 mark('Only three fictional checkout invocations; no real SDK or transaction')
 login('admin');go('/admin/dashboard')
 expect(tid('sandbox-revenue-notice')).to_contain_text('₹1')
 expect(page.get_by_text('Live revenue not available',exact=False)).to_be_visible()
 mark('Admin distinguishes ₹1 test amount from live revenue')
 browser.close()
 print(f'{len(passed)} fictional loopback browser checks passed; no external payment or credentials.')
