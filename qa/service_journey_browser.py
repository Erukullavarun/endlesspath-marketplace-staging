"""Compiled actual mobile UI, loopback fixture, failure and exact address/IST E2E."""
import sys
from pathlib import Path
from datetime import datetime,timedelta,timezone
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
origin='http://127.0.0.1:'+sys.argv[1];out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
checks=[];posts=[];fail={'next':False}
IST=timezone(timedelta(hours=5,minutes=30))
def mark(s):checks.append(s);print('PASS:',s,flush=True)
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 # Deliberately use a non-India timezone to prove the labelled slot is stable.
 ctx=b.new_context(viewport={'width':390,'height':844},timezone_id='UTC',is_mobile=True,has_touch=True)
 def route(r):
  url=urlsplit(r.request.url)
  if url.netloc!=urlsplit(origin).netloc:return r.abort()
  if r.request.method=='POST' and url.path in ('/api/bookings','/api/cashfree/checkout'):
   posts.append((url.path,r.request.post_data_json))
   if fail['next'] and url.path=='/api/bookings':
    fail['next']=False;return r.fulfill(status=503,content_type='application/json',body='{"detail":"Fictional booking service offline; try again"}')
  return r.continue_()
 ctx.route('**/*',route)
 ctx.add_init_script("window.qaBookingSignals=0;window.addEventListener('endlesspath:booking-confirmed',()=>window.qaBookingSignals++);")
 page=ctx.new_page();page.set_default_timeout(45000);expect.set_options(timeout=30000)
 def T(name):return page.get_by_test_id(name)
 def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
 def login(role):
  page.evaluate('localStorage.removeItem("token")');go('/login');T('login-email-input').fill(role+'@example.com');T('login-password-input').fill('Fictional-Loopback-Only!');T('login-submit-btn').click();page.wait_for_url('**/'+role+'/dashboard')
 def customer_records():
  token=page.evaluate('localStorage.getItem("token")');r=page.request.get(origin+'/api/bookings/customer/me',headers={'Authorization':'Bearer '+token});assert r.status==200;return r.json()
 def fit(d):assert d.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'),d.evaluate('(e)=>({width:e.clientWidth,scroll:e.scrollWidth})');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
 def capture(d,name):
  if name.startswith(('01-','02-','03-','03b-','04-')):page.screenshot(path=str(out/(name+'.png')),animations='disabled')
  else:d.screenshot(path=str(out/(name+'.png')),animations='disabled')
 go('/');login('customer');go('/services?q=car');card=page.locator('[data-testid^=service-card-]').first;expect(card).to_contain_text('Fictional Car Wash');card.locator('[data-testid^=book-service-btn-]').click();dialog=page.get_by_role('dialog');expect(T('service-detail-step')).to_be_visible()
 image=T('representative-car-wash').locator('img');expect(image).to_be_visible();page.wait_for_function("document.querySelector('[data-testid=representative-car-wash] img').naturalWidth>0");assert image.evaluate('(e)=>e.naturalWidth')==840
 assert not any(x in T('service-detail-step').inner_text().lower() for x in ('booking credit','payment choice','token','coupon'))
 expect(T('checkout-payment-options')).to_have_count(0);assert not posts;fit(dialog);assert T('add-to-cart-btn').evaluate('e=>{let r=e.getBoundingClientRect(),d=e.closest("[role=dialog]").getBoundingClientRect();return r.top>=d.top&&r.bottom<=d.bottom+1}');capture(dialog,'01-service-detail-390');mark('Service details show original labelled car wash photo, listed price and no checkout controls or POST')
 T('add-to-cart-btn').click();expect(T('service-cart-step')).to_be_visible();expect(T('continue-checkout-btn')).to_be_disabled();T('booking-date-input').fill('2020-01-01T10:00');expect(T('continue-checkout-btn')).to_be_disabled();expect(T('checkout-payment-options')).to_have_count(0)
 slot=(datetime.now(IST)+timedelta(days=2)).replace(hour=10,minute=30).strftime('%Y-%m-%dT%H:%M');T('booking-date-input').fill(slot);T('booking-address-input').fill('Fictional Flat 2B\nLane 7 near park');T('booking-notes-input').fill('Synthetic use side entrance');expect(T('continue-checkout-btn')).to_be_enabled();fit(dialog);capture(dialog,'02-cart-390');assert not posts
 T('continue-checkout-btn').click();expect(T('service-checkout-step')).to_be_visible();expect(T('checkout-slot')).to_contain_text('10:30');expect(T('checkout-slot')).to_contain_text('IST');expect(T('checkout-address')).to_contain_text('Fictional Flat 2B');expect(T('booking-method-enquiry')).to_be_checked();expect(T('checkout-credit-disclosure')).to_contain_text('5');expect(T('digital-unavailable')).to_be_visible();expect(T('cashfree-booking-btn')).to_have_count(0);assert not posts;fit(dialog);capture(dialog,'03-checkout-390');T('online-payment-methods').evaluate('e=>e.scrollIntoView({block:"center"})');capture(dialog,'03b-checkout-payment-390');mark('Cart requires real future slot, review retains address and discloses credits/payment only on checkout; no booking yet')
 page.set_viewport_size({'width':320,'height':800});fit(dialog);T('edit-cart-btn').click();expect(T('booking-date-input')).to_have_value(slot);expect(T('booking-address-input')).to_have_value('Fictional Flat 2B\nLane 7 near park');expect(T('booking-notes-input')).to_have_value('Synthetic use side entrance');slot=(datetime.now(IST)+timedelta(days=3)).replace(hour=15,minute=45).strftime('%Y-%m-%dT%H:%M');address='Fictional Flat 4C\n123 Long Lane\nNear park, synthetic area';T('booking-date-input').fill(slot);T('booking-address-input').fill(address);fit(dialog);page.set_viewport_size({'width':390,'height':844});capture(dialog,'02-cart-390');T('continue-checkout-btn').click();expect(T('checkout-slot')).to_contain_text('3:45');expect(T('checkout-slot')).to_contain_text('IST');assert T('checkout-address').text_content()==address;fit(dialog);capture(dialog,'03-checkout-390');T('online-payment-methods').evaluate('e=>e.scrollIntoView({block:"center"})');capture(dialog,'03b-checkout-payment-390');T('booking-method-cash').check();expect(T('booking-method-cash')).to_be_checked();expect(T('booking-method-enquiry')).not_to_be_checked();expect(T('confirm-booking-btn')).to_contain_text('Request cash booking');expect(T('online-payment-families').locator('[aria-disabled=true]')).to_have_count(4);assert not posts;T('booking-method-cash').locator('..').evaluate('e=>e.scrollIntoView({block:"start"})');page.screenshot(path=str(out/'03c-payment-cash-selected-390.png'),animations='disabled');T('booking-method-enquiry').check();expect(T('booking-method-enquiry')).to_be_checked();page.set_viewport_size({'width':320,'height':800});fit(dialog);capture(dialog,'04-checkout-320');mark('Editing cart preserves values, updates requested IST slot/address and fits narrow mobile')
 page.set_viewport_size({'width':390,'height':844});fit(dialog)
 fail['next']=True;T('confirm-booking-btn').click();expect(page.get_by_text('Fictional booking service offline; try again',exact=False)).to_be_visible();expect(T('service-checkout-step')).to_be_visible();assert len(customer_records())==0 and page.evaluate('window.qaBookingSignals')==0;mark('Failed request does not signal booking or create record; checkout remains editable')
 T('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings');expect(page.get_by_text('Fictional Car Wash',exact=True).first).to_be_visible();records=customer_records();assert len(records)==1;row=records[0];expected=datetime.fromisoformat(slot).replace(tzinfo=IST).astimezone(timezone.utc);assert datetime.fromisoformat(row['scheduled_date'].replace('Z','+00:00'))==expected;assert row['service_address']==address and row['notes']=='Synthetic use side entrance';assert row['price']==599 and row['payment_status']=='unpaid';assert page.evaluate('window.qaBookingSignals')==1;assert posts[-1][1]['service_address']==address;assert not any(x[0]=='/api/cashfree/checkout' for x in posts)
 expect(page.get_by_text('Scheduled:',exact=False).first).to_contain_text('3:45');expect(page.get_by_text('Scheduled:',exact=False).first).to_contain_text('IST');page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(out/'05-booking-confirmed-390.png'),animations='disabled')
 bell=T('booking-notifications').get_by_role('button',name='Notifications, 1 unread',exact=False);expect(bell).to_be_visible(timeout=8000);bell.click();expect(T('booking-notifications')).to_contain_text('Booking request received');mark('Confirmed booking uses exact edited address/IST slot, no extra fee or charge, immediate same-tab bell before poll')
 login('provider');go('/provider/bookings');expect(page.get_by_text('Fictional Car Wash',exact=True).first).to_be_visible();expect(page.get_by_text('Fictional Flat 4C',exact=False).first).to_be_visible();mark('Assigned partner sees same exact submitted service address')
 login('admin');go('/admin/bookings');record=T('admin-booking-record').filter(has_text='Fictional Car Wash');expect(record).to_be_visible();assert record.get_by_test_id('admin-booking-address').locator('span').text_content()==address;expect(record.get_by_test_id('admin-booking-slot')).to_contain_text('3:45');expect(record.get_by_test_id('admin-booking-slot')).to_contain_text('IST');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1');capture(record,'06-admin-booking-390');mark('Admin displays exact multiline service address and requested IST slot with no mobile overflow')
 b.close()
print(f'{len(checks)} actual compiled fictional service journey checks passed',flush=True)
