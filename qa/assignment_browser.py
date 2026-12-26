"""Compiled local assignment UI smoke. All APIs and checkout SDK intercepted/mocked; no real actions."""
import json, os, threading
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
from service_journey_steps import prepare_checkout
expect.set_options(timeout=15000)
ROOT=Path(__file__).resolve().parents[1];BUILD=ROOT/'frontend/build'
assert (BUILD/'index.html').is_file(), 'Compile first'
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kw):super().__init__(*args,directory=str(BUILD),**kw)
    def do_GET(self):
        path=urlsplit(self.path).path
        if '.' not in path.split('/')[-1] and not (BUILD/path.lstrip('/')).is_file():self.path='/index.html'
        super().do_GET()
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();BASE='http://127.0.0.1:'+str(server.server_port)
future=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
service={'id':'svc1','category_id':'cat1','category_name':'Fictional category','title':'Fixture service','description':'Fictional equivalent service','price':599,'duration_minutes':60,'location':'Fixture area','provider_name':'Fictional Listed Provider','rating':0,'reviews_count':0}
base_booking={'id':'b1','service_id':'svc1','service_title':'Fixture service','customer_id':'customer','customer_name':'Fictional Customer','provider_id':'p1','provider_name':'Fictional Listed Provider','price':599,'payment_status':'unpaid','payment_mode':None,'status':'pending','scheduled_date':future,'created_at':future,'tracking_reference':'EP-FIXTURE','assignment_eligible':True,'allow_partner_reassignment':True,'assignment_version':0,'partner_assigned_by_admin':False,'timeline':[]}
choice={'target_service_id':'svc2','provider_id':'p2','provider_name':'Fictional Alternate Provider','service_title':'Fixture service'}
rows=[base_booking.copy(),dict(base_booking,id='paid',payment_status='paid',payment_mode='cashfree_sandbox'),dict(base_booking,id='no-consent',allow_partner_reassignment=False,assignment_eligible=False)]
unpaid_payloads=[];checkout_payloads=[];patches=[];reads=[];state={'conflict':True}

def checked(label):print('PASS '+label,flush=True)
def nooverflow(page):
    width=page.evaluate('({actual:document.documentElement.scrollWidth,visible:document.documentElement.clientWidth})');assert width['actual']<=width['visible']+1,width

def routing(role):
    def intercept(r):
        req=r.request;url=urlsplit(req.url);path=url.path;method=req.method
        if f'{url.scheme}://{url.netloc}'!=BASE:r.abort();return
        if not path.startswith('/api/'):r.continue_();return
        status=200;data={'detail':'Unmapped local fixture'}
        if path=='/api/auth/me':data={'id':'p2' if role=='provider' else role,'role':role,'full_name':'Fictional '+role,'provider_status':'approved'}
        elif path=='/api/categories':data=[{'id':'cat1','name':'Fictional category','description':'Fixture only','icon':'wrench'}]
        elif path=='/api/services':data=[service]
        elif path=='/api/bookings' and role=='customer' and method=='POST':
            body=req.post_data_json;assert type(body['allow_partner_reassignment']) is bool;unpaid_payloads.append(body);data={'id':'fixture-request'}
        elif path=='/api/cashfree/config':data={'mode':'sandbox','booking':True,'subscription':True}
        elif path=='/api/cashfree/eligibility/svc1':data={'allowed':True,'mode':'sandbox','amount_paise':59900}
        elif path=='/api/cashfree/checkout' and role=='customer' and method=='POST':
            body=req.post_data_json;assert 'allow_partner_reassignment' not in body and body['expected_amount_paise']==59900;checkout_payloads.append(body);data={'order_id':'ep_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','payment_session_id':'mock-session','mode':'sandbox'}
        elif path=='/api/cashfree/checkout/ep_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/confirm' and role=='customer':data={'status':'pending'}
        elif path=='/api/cashfree/checkouts':data=[]
        elif path=='/api/bookings/customer/me':data=[rows[0]]
        elif path=='/api/bookings/provider/me':data=[dict(rows[0],provider_work_allowed=True,provider_access_restricted=False,assigned_provider_available=True)] if rows[0]['partner_assigned_by_admin'] else []
        elif path=='/api/admin/bookings' and role=='admin':reads.append(path);data=rows
        elif path=='/api/admin/bookings/b1/assignment-options' and role=='admin':data={'booking_id':'b1','expected_provider_id':rows[0]['provider_id'],'expected_assignment_version':rows[0]['assignment_version'],'options':[choice] if rows[0]['provider_id']=='p1' else []}
        elif path=='/api/admin/bookings/b1/assignment' and role=='admin' and method=='PATCH':
            body=req.post_data_json;patches.append(body);assert body=={'target_service_id':'svc2','expected_provider_id':'p1','expected_assignment_version':0}
            if state['conflict']:status=409;data={'detail':'Synthetic assignment conflict'};state['conflict']=False
            else:
                data={'booking_id':'b1','provider_id':'p2','provider_name':choice['provider_name'],'assignment_version':1,'partner_assigned_by_admin':True};rows[0].update(data)
        else:status=404
        r.fulfill(status=status,content_type='application/json',body=json.dumps(data))
    return intercept

def make_context(browser,role,width=390):
    ctx=browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True)
    # Local fictional token and SDK stub; SDK script cannot be fetched externally.
    ctx.add_init_script("localStorage.setItem('token','synthetic-local-token');window.Cashfree=({mode})=>({checkout:async opts=>{if(mode!=='sandbox'||opts.paymentSessionId!=='mock-session') throw Error('Unmapped fictional checkout');window.__fixtureCheckout=true;}});")
    ctx.route('**/*',routing(role));return ctx

def booking_dialog(page):
    page.goto(BASE+'/services');page.get_by_test_id('book-service-btn-svc1').click();dialog=page.get_by_role('dialog');expect(dialog).to_be_visible();return prepare_checkout(dialog,slot='2035-01-05T10:00')


try:
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--disable-gpu'])
        customer=make_context(browser,'customer');page=customer.new_page();dialog=booking_dialog(page)
        checkbox=dialog.get_by_test_id('allow-partner-reassignment');expect(checkbox).not_to_be_checked();nooverflow(page);checkbox.check();dialog.get_by_role('button',name='Close').click();page.get_by_test_id('book-service-btn-svc1').click();dialog=prepare_checkout(page.get_by_role('dialog'),slot='2035-01-05T10:00');expect(dialog.get_by_test_id('allow-partner-reassignment')).not_to_be_checked();checked('Customer mobile enquiry opt-in is explicit unchecked and resets on dialog reopen')
        dialog.get_by_test_id('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings');assert len(unpaid_payloads)==1 and unpaid_payloads[0]['allow_partner_reassignment'] is False;checked('Unpaid default keeps the selected provider via strict false boolean')
        dialog=booking_dialog(page);dialog.get_by_test_id('allow-partner-reassignment').check();dialog.get_by_test_id('confirm-booking-btn').click();page.wait_for_url('**/customer/bookings');assert unpaid_payloads[-1]['allow_partner_reassignment'] is True;checked('Explicit unpaid customer opt-in sends strict true boolean only to booking POST')
        dialog=booking_dialog(page);dialog.get_by_test_id('allow-partner-reassignment').check();dialog.get_by_test_id('cashfree-booking-btn').click();page.wait_for_url('**/customer/bookings');assert len(checkout_payloads)==1 and 'allow_partner_reassignment' not in checkout_payloads[0];checked('Mock sandbox checkout from a checked dialog does not receive reassignment field; no real SDK/payment')
        admin=make_context(browser,'admin');ap=admin.new_page();ap.goto(BASE+'/admin/bookings');expect(ap.get_by_test_id('assignment-open-b1')).to_be_visible();expect(ap.get_by_test_id('assignment-open-paid')).to_have_count(0);expect(ap.get_by_test_id('assignment-open-no-consent')).to_have_count(0);nooverflow(ap);checked('Only eligible consented unpaid admin record exposes assignment action')
        ap.get_by_test_id('assignment-open-b1').click();expect(ap.get_by_test_id('assignment-submit-b1')).to_be_disabled();ap.get_by_test_id('assignment-option-b1').select_option('svc2');expect(ap.get_by_test_id('assignment-submit-b1')).to_be_disabled();expect(ap.get_by_text('I confirm assigning Fictional Alternate Provider',exact=False)).to_be_visible();nooverflow(ap);assert not patches;checked('Admin selects actual backend option and requires specific same-price confirmation')
        before_reads=len(reads);ap.get_by_test_id('assignment-confirm-b1').check();ap.get_by_test_id('assignment-submit-b1').click();expect(ap.get_by_test_id('assignment-error-b1')).to_contain_text('changed or is no longer eligible');expect(ap.get_by_test_id('assignment-submit-b1')).to_have_count(0);ap.wait_for_timeout(150);assert len(reads)>before_reads and len(patches)==1;checked('Synthetic PATCH 409 refreshes list, clears stale options and does not auto-retry')
        ap.get_by_test_id('assignment-retry-b1').click();ap.get_by_test_id('assignment-option-b1').select_option('svc2');expect(ap.get_by_test_id('assignment-confirm-b1')).not_to_be_checked();ap.get_by_test_id('assignment-confirm-b1').check();ap.get_by_test_id('assignment-submit-b1').click();expect(ap.get_by_text('Assigned by Endless Path',exact=True)).to_be_visible();expect(ap.get_by_test_id('assignment-open-b1')).to_contain_text('Reassign partner');assert len(patches)==2;checked('Rechecked explicit assignment sends exact versioned mock PATCH and refreshes server provider/flag')
        page.goto(BASE+'/customer/bookings');expect(page.get_by_test_id('assigned-by-endless-path')).to_be_visible();expect(page.get_by_test_id('booking-card-b1')).to_contain_text('Fictional Alternate Provider');checked('Customer tracking sees safe assignment label and new recorded provider')
        partner=make_context(browser,'provider',width=360);pp=partner.new_page();pp.goto(BASE+'/provider/bookings');expect(pp.get_by_test_id('assigned-by-endless-path')).to_be_visible();expect(pp.get_by_test_id('accept-b1')).to_be_visible();nooverflow(pp);checked('Partner sees safe assignment label and existing accept action; no private audit')
        partner.close();admin.close();customer.close();browser.close()
finally:
    server.shutdown();server.server_close()
