"""Compiled React -> real local FastAPI -> fictional mock database. No real payments."""
from playwright.sync_api import sync_playwright, expect
from service_journey_steps import prepare_checkout
from pathlib import Path
from datetime import datetime,timedelta,timezone
from urllib.parse import urlsplit
import os,sys
origin='http://127.0.0.1:'+sys.argv[1]
evidence=Path(__file__).parent/'admin_service_evidence';evidence.mkdir(exist_ok=True)
checks=[];external=[];reminder_requests=[]
def mark(label):checks.append(label);print('PASS',label,flush=True)
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,timezone_id='Asia/Kolkata')
 def route(r):
    if urlsplit(r.request.url).netloc!=urlsplit(origin).netloc:external.append(urlsplit(r.request.url).netloc);r.abort()
    else:
        if '/api/notifications/reminders/preferences' in r.request.url:reminder_requests.append(r.request.url)
        r.continue_()
 c.route('**/*',route);page=c.new_page();page.set_default_timeout(25000);expect.set_options(timeout=15000)
 def T(name):return page.get_by_test_id(name)
 def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
 def auth():return {'Authorization':'Bearer '+page.evaluate('localStorage.getItem("token")')}
 def get(path):return page.request.get(origin+path,headers=auth())
 def login(email,role):
    page.evaluate('localStorage.removeItem("token")')
    go('/login')
    T('login-email-input').fill(email+'@example.com')
    T('login-password-input').fill('Fictional-Loopback-Only!')
    T('login-submit-btn').click()
    page.wait_for_url('**/'+role+'/dashboard')
 def fit():assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
 go('/');login('admin','admin');T('manage-add-service-btn').click()
 form=T('admin-add-service');expect(form).to_be_visible();expect(T('admin-service-price')).to_have_value('1')
 expect(T('admin-service-submit')).to_be_disabled();expect(T('admin-service-publish')).not_to_be_checked()
 assert T('admin-service-provider').locator('option').all_text_contents()==['Select approved provider','Fictional alternate shop','Fictional selected shop']
 expect(T('admin-service-qa-price')).to_contain_text('₹1 test default');fit()
 mark('Admin Add Service UI uses explicit approved shop, QA-only ₹1, draft default and invalid form disabled')
 T('admin-service-provider').select_option(label='Fictional selected shop')
 T('admin-service-category').select_option(label='Fictional QA cleaning')
 T('admin-service-title').fill('Fictional ₹1 admin cleaning')
 T('admin-service-description').fill('Fictional private QA service only')
 T('admin-service-location').fill('Fictional locality')
 T('admin-service-price').fill('0');expect(T('admin-service-submit')).to_be_disabled()
 T('admin-service-price').fill('1')
 T('admin-service-publish').check();expect(T('admin-service-submit')).to_be_enabled()
 page.evaluate("document.getElementById('admin-add-service').scrollIntoView({block:'start'})")
 page.screenshot(path=str(evidence/'admin-add-service-mobile.png'))
 T('admin-service-submit').scroll_into_view_if_needed()
 page.screenshot(path=str(evidence/'admin-service-submit-mobile.png'))
 T('admin-service-submit').click()
 expect(T('admin-service-result')).to_contain_text('Service created and published')
 expect(T('admin-service-result')).to_contain_text('₹1.00')
 T('admin-service-result').scroll_into_view_if_needed()
 page.screenshot(path=str(evidence/'admin-created-service-mobile.png'))
 mark('Actual authenticated admin creation publishes exactly one fictional ₹1 service')
 login('customer','customer');go('/services')
 card=page.locator('[data-testid^=service-card-]').filter(has_text='Fictional ₹1 admin cleaning')
 expect(card).to_have_count(1);expect(card).to_contain_text('Fictional selected shop');expect(card).to_contain_text('₹1')
 card.screenshot(path=str(evidence/'customer-created-service-mobile.png'));fit()
 assert get('/api/admin/services/options').status==403
 mark('Customer sees actual created ₹1 service for selected shop; admin service API denied')
 card.locator('[data-testid^=book-service-btn-]').click();dialog=page.get_by_role('dialog')
 local=datetime.now(timezone(timedelta(hours=5,minutes=30)))+timedelta(days=2)
 chosen=local.replace(hour=15,minute=30,second=0,microsecond=0)
 slot=chosen.strftime('%Y-%m-%dT%H:%M');address='Fictional Flat 3, Test Street'
 prepare_checkout(dialog,slot=slot,address=address,notes='Fictional QA booking')
 assert dialog.get_by_test_id('cashfree-booking-btn').count()==0
 dialog.get_by_test_id('booking-method-cash').check()
 dialog.get_by_test_id('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings')
 expect(dialog).to_have_count(0)
 rows=get('/api/bookings/customer/me').json();booking=next(x for x in rows if x['service_title']=='Fictional ₹1 admin cleaning')
 expect(T('booking-card-'+booking['id'])).to_be_visible()
 assert booking['price']==1 and booking['payment_status']=='cash_due' and booking['cash_expected_amount_paise']==100 and booking['service_address']==address
 assert datetime.fromisoformat(booking['scheduled_date'].replace('Z','+00:00'))==chosen
 expect(T('booking-notifications').get_by_role('button',name='Notifications, 1 unread')).to_be_visible(timeout=5000)
 T('booking-notifications').get_by_role('button',name='Notifications, 1 unread').click()
 expect(page.get_by_text('Booking request received',exact=True)).to_be_visible()
 expect(T('open-reminder-preferences')).to_have_count(0)
 assert get('/api/notifications').json()['capabilities']['reminders_available'] is False
 mark('Customer books exact chosen IST slot/address, fictional ₹1 cash due, immediate in-app confirmation')
 bid=booking['id']
 login('provider','provider');go('/provider/bookings')
 job=page.get_by_text('Fictional ₹1 admin cleaning',exact=True).first
 expect(job).to_be_visible();expect(T('accept-'+bid)).to_be_visible()
 expect(T('booking-notifications').get_by_role('button',name='Notifications, 1 unread')).to_be_visible()
 T('booking-notifications').get_by_role('button',name='Notifications, 1 unread').click()
 expect(T('booking-notification-row').filter(has_text='New order assigned to you')).to_be_visible()
 page.get_by_role('region',name='Booking notifications').get_by_role('button',name='Close',exact=True).click();fit()
 T('accept-'+bid).scroll_into_view_if_needed()
 page.screenshot(path=str(evidence/'partner-assigned-job-mobile.png'))
 T('accept-'+bid).click();expect(T('advance-'+bid)).to_contain_text('Begin travel')
 mark('Selected partner gets new assigned job and can accept it')
 T('advance-'+bid).click();expect(T('advance-'+bid)).to_contain_text('Arrived / Start service')
 T('advance-'+bid).click();expect(T('finish-track-'+bid)).to_be_visible()
 T('advance-'+bid).click();expect(T('finish-confirm-'+bid)).to_be_visible()
 T('finish-confirm-'+bid).click()
 expect(T('cash-choose-report-'+bid)).to_be_visible();T('cash-choose-report-'+bid).click();T('cash-submit-'+bid).click()
 expect(T('cash-record-'+bid)).to_contain_text('Partner reported cash')
 mark('Partner finishes service and records fictional ₹1 cash statement')
 login('alternate','provider');go('/provider/bookings')
 expect(page.get_by_text('Fictional ₹1 admin cleaning',exact=True)).to_have_count(0)
 assert all(x['id']!=bid for x in get('/api/bookings/provider/me').json())
 mark('Other approved shop cannot see or accept this booking')
 login('customer','customer');go('/customer/bookings')
 expect(T('cash-choose-confirm-'+bid)).to_be_visible();T('cash-choose-confirm-'+bid).click();T('cash-submit-'+bid).click()
 expect(T('cash-record-'+bid)).to_contain_text('Customer acknowledged report')
 mark('Customer acknowledges the fictional cash statement; no actual payment')
 login('admin','admin');go('/admin/bookings')
 record=T('admin-booking-record').filter(has_text='Fictional ₹1 admin cleaning')
 expect(record).to_have_count(1)
 expect(record.get_by_test_id('admin-booking-address')).to_contain_text(address)
 expect(record.get_by_test_id('admin-booking-slot')).to_contain_text('3:30')
 expect(record.get_by_test_id('admin-booking-slot')).to_contain_text('IST')
 expect(record).to_contain_text('₹1');expect(record).to_contain_text('Fictional selected shop');fit()
 raw=next(x for x in get('/api/admin/bookings').json() if x['id']==bid)
 assert raw['scheduled_date']==booking['scheduled_date'] and raw['service_address']==address and raw['status']=='completed' and raw['payment_status']=='cash_acknowledged'
 expect(T('cash-choose-reconcile-'+bid)).to_be_visible();T('cash-choose-reconcile-'+bid).click();T('cash-submit-'+bid).click()
 expect(T('cash-record-'+bid)).to_contain_text('Cash statements reconciled')
 final=next(x for x in get('/api/admin/bookings').json() if x['id']==bid)
 assert final['payment_status']=='cash_reconciled_record' and final['scheduled_date']==booking['scheduled_date'] and final['service_address']==address
 record.screenshot(path=str(evidence/'admin-booking-detail-mobile.png'))
 mark('Admin sees exact same slot, address, selected partner, ₹1 and completed reconciled cash record (not payment verification)')
 assert all(host.startswith(('fonts.googleapis.com','fonts.gstatic.com')) for host in external),external
 assert not reminder_requests,reminder_requests
 mark('All outbound network operations blocked; no real payment, SMS or provider call')
 b.close()
print(len(checks),'compiled-browser fictional checks passed',flush=True)
