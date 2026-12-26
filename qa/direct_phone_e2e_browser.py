"""Actual compiled frontend -> loopback FastAPI -> mocked DB/Message Central.
Never a real SMS, payment, or location proof. Only fictional seeded accounts."""
from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
from datetime import datetime,timedelta
import sys,os
base='http://127.0.0.1:'+sys.argv[1]
checks=[]
def mark(x): checks.append(x); print('PASS',x,flush=True)
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.getenv("QA_CHROMIUM","/tmp/chromium"),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 external=[]
 def intercept(r):
  if urlsplit(r.request.url).netloc!=urlsplit(base).netloc:external.append(urlsplit(r.request.url).netloc);return r.abort()
  return r.continue_()
 c.route('**/*',intercept);page=c.new_page();page.set_default_timeout(25000)
 def T(n):return page.get_by_test_id(n)
 def get(path,token=None):
  return page.request.get(base+path,headers=({'Authorization':'Bearer '+token} if token else {}))
 def fit():assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
 def wait_login():
  page.goto(base+'/login');expect(T('phone-pilot-mobile')).to_be_visible()
 page.goto(base);expect(T('phone-pilot-mobile')).to_be_visible();fit()
 assert page.url.endswith('/login') and T('login-email-input').count()==0
 assert get('/api/services').status==401
 mark('Private staging opens at mobile-first login; no review code, no unauthorized catalogue')
 T('phone-pilot-mobile').fill('9000000000');expect(T('login-submit-btn')).to_be_disabled()
 mark('Explicit consent required before requesting fictional SMS')
 T('phone-pilot-consent').check()
 with page.expect_response(lambda r:r.url.endswith('/api/auth/phone-pilot/begin')) as first:
  T('login-submit-btn').click()
 expect(T('login-otp-input')).to_be_visible()
 first_challenge=first.value.json()['challenge_id']
 assert page.evaluate("localStorage.getItem('token')") is None
 mark('Explicit send generates challenge, no authenticated session before verification')
 # Actual reload simulates restart; original response state is gone but opaque browser seed persists.
 page.reload();expect(T('phone-pilot-mobile')).to_be_visible()
 T('phone-pilot-mobile').fill('+9190000-00000');T('phone-pilot-consent').check()
 with page.expect_response(lambda r:r.url.endswith('/api/auth/phone-pilot/begin')) as retry:
  T('login-submit-btn').click()
 expect(T('login-otp-input')).to_be_visible()
 assert retry.value.json()['challenge_id']==first_challenge
 mark('Reload + explicit consent with same normalized mobile recovers the original challenge')
 page.get_by_text('Return to mobile number (no resend)',exact=True).click()
 expect(T('phone-pilot-mobile')).to_be_visible();expect(T('login-submit-btn')).to_be_disabled()
 T('phone-pilot-mobile').fill('9000000000');T('phone-pilot-consent').check()
 with page.expect_response(lambda r:r.url.endswith('/api/auth/phone-pilot/begin')) as retry2:
  T('login-submit-btn').click()
 expect(T('login-otp-input')).to_be_visible();assert retry2.value.json()['challenge_id']==first_challenge
 mark('Returning to mobile input and trying again preserves the same challenge')

 T('login-otp-input').fill('000000');T('login-submit-btn').click()
 expect(page.get_by_text('Invalid or expired code. Use the original SMS.',exact=False).first).to_be_visible(timeout=25000)
 assert page.evaluate("localStorage.getItem('token')") is None
 mark('Wrong fictional OTP rejected without session')
 T('login-otp-input').fill('123456');T('login-submit-btn').click();page.wait_for_url('**/customer/dashboard')
 token=page.evaluate("localStorage.getItem('token')"); assert token
 me=get('/api/auth/me',token);assert me.status==200 and me.json()['role']=='customer'
 assert get('/api/admin/bookings',token).status==403
 mark('Correct fictional OTP creates actual customer-only session; admin API forbidden')
 page.goto(base+'/services?q=cleaning')
 card=page.locator('[data-testid^=service-card-]').filter(has_text='Fictional service partner').first
 expect(card).to_be_visible();card.locator('[data-testid^=book-service-btn-]').click()
 expect(T('booking-method-enquiry')).to_be_checked();expect(T('digital-unavailable')).to_be_visible()
 T('booking-date-input').fill((datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'));T('booking-address-input').fill('Fictional service address');T('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings')
 bookings=get('/api/bookings/customer/me',token).json();assert len(bookings)==1
 bid=bookings[0]['id']
 mark('OTP-authenticated customer creates actual unpaid fictional booking through service UI')
 page.evaluate("localStorage.clear()");wait_login();T('password-tab').click();T('login-email-input').fill('provider@example.com');T('login-password-input').fill('Fictional-Loopback-Only!');T('login-submit-btn').click()
 page.wait_for_url('**/provider/dashboard');page.goto(base+'/provider/bookings');T('accept-'+bid).click()
 expect(T('advance-'+bid)).to_contain_text('Begin travel');T('advance-'+bid).click()
 expect(T('advance-'+bid)).to_contain_text('Arrived / Start service')
 status=next(x for x in get('/api/bookings/customer/me',token).json() if x['id']==bid)['status'];assert status=='on_the_way'
 mark('Partner password fallback is separate; partner accepts and starts travel; same booking visible to customer')
 notification=get('/api/notifications',token).json()
 assert any('accepted' in x['message'].lower() for x in notification['items'])
 mark('Customer receives actual in-app accepted notification from booking event')
 page.evaluate("localStorage.clear()");wait_login();T('password-tab').click();T('login-email-input').fill('admin@example.com');T('login-password-input').fill('Fictional-Loopback-Only!');T('login-submit-btn').click();page.wait_for_url('**/admin/dashboard');page.goto(base+'/admin/bookings')
 expect(page.get_by_text('Fictional cleaning service',exact=True).first).to_be_visible()
 mark('Admin sees same booking; role-specific account flow works')
 assert all(host.startswith(('fonts.googleapis.com','fonts.gstatic.com')) for host in external),external
 mark('All other outbound network requests blocked; no external provider action')
 b.close()
print('Verified',len(checks),'direct-phone integrated fictional browser checks')
