"""QA-only compiled UI smoke. Synthetic capability/preferences/offers/booking responses and offline checkout SDK stub."""
import json,os,threading
from pathlib import Path
from datetime import datetime,timedelta,timezone
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];BUILD=ROOT/'frontend/build';assert (BUILD/'index.html').is_file()
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kw):super().__init__(*args,directory=str(BUILD),**kw)
    def do_GET(self):
        path=urlsplit(self.path).path
        if '.' not in path.split('/')[-1] and not (BUILD/path.lstrip('/')).is_file():self.path='/index.html'
        super().do_GET()
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();BASE='http://127.0.0.1:'+str(server.server_port)
IST=timezone(timedelta(hours=5,minutes=30));now=datetime.now(timezone.utc);scheduled=now+timedelta(hours=3);window_start=now+timedelta(hours=1);window_end=now+timedelta(hours=5)
service={'id':'svc1','category_id':'cat1','category_name':'Fixture category','title':'Fictional repair','description':'Published fixture listing','price':599,'duration_minutes':60,'location':'Published fixture zone','provider_name':'Fictional Listed Provider','rating':0,'reviews_count':0}
base_booking={'customer_id':'customer','customer_name':'Fictional Customer','service_id':'svc1','service_title':service['title'],'scheduled_date':scheduled.isoformat(),'status':'pending','payment_status':'unpaid','payment_mode':None,'price':599,'created_at':now.isoformat(),'notes':'WINNER_PRIVATE_NOTE','service_address':'WINNER_PRIVATE_ADDRESS','tracking_reference':'EP-FIXTURE-ONLY','timeline':[]}
state={'capability':{'enabled':False},'matched':None,'first_failure':True,'prefs':{'p1':{'accepting_requests':False,'availability':[]},'p2':{'accepting_requests':True,'availability':[{'start':window_start.isoformat(),'end':window_end.isoformat()}]}},'declined':False}
bookings=[];unpaid=[];paid=[];pref_updates=[];actions=[];route_calls=[];cash_order='ep_'+'a'*32

def check(label):print('PASS '+label,flush=True)
def nooverflow(page):
    sizes=page.evaluate('({visible:document.documentElement.clientWidth,width:document.documentElement.scrollWidth})');assert sizes['width']<=sizes['visible']+1,sizes

def offer_for(pid,offer_id,booking_id='matched-1'):
    return {'booking_id':booking_id,'offer_id':offer_id,'expected_version':0,'service_title':service['title'],'category':service['category_name'],'description':service['description'],'price':service['price'],'duration_minutes':60,'service_zone':service['location'],'scheduled_date':scheduled.isoformat(),'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat(),
        # Deliberately injected invalid extra fields: frontend must independently whitelist and never render them.
        'customer_name':'PREASSIGN_PRIVATE_CUSTOMER','service_address':'PREASSIGN_PRIVATE_ADDRESS','notes':'PREASSIGN_PRIVATE_NOTES','tracking_reference':'PREASSIGN_PRIVATE_TRACK','competitor_id':'PRIVATE_COMPETITOR'}

def intercept(role,uid):
    def route(r):
        req=r.request;url=urlsplit(req.url);path=url.path;method=req.method
        if f'{url.scheme}://{url.netloc}'!=BASE:r.abort();return
        if not path.startswith('/api/'):r.continue_();return
        route_calls.append((uid,method,path));status=200;data={'detail':'Unmapped fixture'}
        if path=='/api/auth/me':data={'id':uid,'role':role,'full_name':'Fictional '+uid,'provider_status':'approved','credits':5}
        elif path=='/api/dispatch/capability':data=state['capability']
        elif path=='/api/categories':data=[{'id':'cat1','name':'Fixture category','description':'Fixture','icon':'wrench'}]
        elif path=='/api/services':data=[service]
        elif path=='/api/cashfree/config':data={'mode':'sandbox','booking':True,'subscription':False}
        elif path=='/api/bookings' and method=='POST' and role=='customer':
            body=req.post_data_json;unpaid.append(body)
            if body.get('dispatch_preference')=='matched_partners':
                assert body['allow_partner_reassignment'] is False and len(body['dispatch_request_key'])>=16
                if state['first_failure']:
                    # Simulate uncertain transport after the key was recorded. Manual retry reuses it.
                    state['first_failure']=False;state['matched']=dict(base_booking,id='matched-1',dispatch_preference='matched_partners',dispatch_state='awaiting_partner',provider_id=None,provider_name=None,assignment_version=0,allow_partner_reassignment=False,assignment_eligible=False,dispatch_request_key=body['dispatch_request_key']);status=502;data={'detail':'Synthetic request confirmation unavailable'}
                else:
                    assert body['dispatch_request_key']==state['matched']['dispatch_request_key'];data=state['matched']
            else:
                assert 'dispatch_request_key' not in body and 'dispatch_preference' not in body
                normal=dict(base_booking,id='normal-1',provider_id='p-listed',provider_name='Fictional Listed Provider',dispatch_preference='selected_provider',assignment_eligible=False,allow_partner_reassignment=body.get('allow_partner_reassignment',False));bookings.append(normal);data=normal
        elif path=='/api/cashfree/checkout' and method=='POST':
            body=req.post_data_json;assert 'dispatch_preference' not in body and 'dispatch_request_key' not in body and 'allow_partner_reassignment' not in body;paid.append(body);data={'mode':'sandbox','order_id':cash_order,'payment_session_id':'fake-sandbox-session'}
        elif path==f'/api/cashfree/checkout/{cash_order}/confirm':data={'status':'pending'}
        elif path=='/api/cashfree/checkouts':data=[]
        elif path=='/api/bookings/customer/me':data=[*bookings,*([state['matched']] if state['matched'] else [])]
        elif path=='/api/admin/bookings':data=[*bookings,*([state['matched']] if state['matched'] else [])]
        elif path=='/api/dispatch/provider/preferences' and role=='provider':
            if method=='GET':data=state['prefs'][uid]
            elif method=='PUT':
                body=req.post_data_json;assert set(body)=={'accepting_requests','availability'} and type(body['accepting_requests']) is bool;assert all(set(w)=={'start','end'} and w['start'].endswith('Z') and w['end'].endswith('Z') for w in body['availability']);pref_updates.append(body);state['prefs'][uid]=body;data=body
        elif path=='/api/dispatch/provider/offers' and role=='provider':
            data=[]
            if state['prefs'][uid]['accepting_requests']:
                if state['matched'] and state['matched']['dispatch_state']=='awaiting_partner':data.append(offer_for(uid,'offer-'+uid))
                if uid=='p1' and not state['declined']:data.append(offer_for(uid,'offer-decline','other-booking'))
        elif path.startswith('/api/dispatch/bookings/') and method=='POST' and role=='provider':
            body=req.post_data_json;assert body=={'expected_version':0};actions.append((uid,path,body))
            if path.endswith('/offer-decline/decline') and uid=='p1':state['declined']=True;data={'status':'declined'}
            elif path.endswith('/accept') and state['matched'] and state['matched']['dispatch_state']=='awaiting_partner' and uid=='p1':
                state['matched'].update(provider_id='p1',provider_name='Fictional Winning Partner',dispatch_state='assigned',status='accepted',assignment_version=1);data={'status':'accepted','booking_id':'matched-1'}
            else:status=409;data={'detail':'Fixture offer already claimed'}
        elif path=='/api/bookings/provider/me':
            # Deliberately inject a wrong-owner matched record after assignment in losing user's fixture.
            # UI must defensively suppress private-looking data even if a mock erroneously returns it.
            data=[state['matched']] if state['matched'] and state['matched']['dispatch_state']=='assigned' else []
        else:status=404
        r.fulfill(status=status,content_type='application/json',body=json.dumps(data))
    return route

def context(browser,role,uid,width=390):
    c=browser.new_context(viewport={'width':width,'height':844},timezone_id='Asia/Kolkata',is_mobile=True,has_touch=True);c.add_init_script("localStorage.setItem('token','synthetic-fixture-token');window.Cashfree=({mode})=>({checkout:async opts=>{if(mode!=='sandbox'||opts.paymentSessionId!=='fake-sandbox-session')throw Error('Unmapped mock checkout');}});");c.route('**/*',intercept(role,uid));return c

def dialog(page):
    page.goto(BASE+'/services');page.get_by_test_id('book-service-btn-svc1').click();d=page.get_by_role('dialog');expect(d).to_be_visible();return d

def fill(d):
    d.get_by_test_id('booking-date-input').fill(scheduled.astimezone(IST).strftime('%Y-%m-%dT%H:%M'));d.get_by_test_id('booking-address-input').fill('WINNER_PRIVATE_ADDRESS');d.get_by_test_id('booking-notes-input').fill('WINNER_PRIVATE_NOTE')

try:
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--disable-gpu'])
        customer=context(browser,'customer','customer');cp=customer.new_page();d=dialog(cp);expect(d.get_by_test_id('allow-matched-dispatch')).to_have_count(0);fill(d);d.get_by_test_id('confirm-booking-btn').click();cp.wait_for_url('**/customer/bookings');assert len(unpaid)==1 and 'dispatch_preference' not in unpaid[0] and unpaid[0]['allow_partner_reassignment'] is False;check('Default disabled capability hides matched controls and preserves selected-provider unpaid payload')
        state['capability']={'enabled':True,'environment':'production'};blocked=context(browser,'provider','p1');bp=blocked.new_page();bp.goto(BASE+'/provider/bookings');bp.get_by_test_id('ops-workspace-nav').wait_for();bp.wait_for_timeout(300);expect(bp.get_by_test_id('dispatch-panel')).to_have_count(0);assert not any(uid=='p1' and path.endswith('/preferences') for uid,_,path in route_calls);blocked.close();check('Non-QA/production-shaped capability cannot expose provider preference/offer controls')
        state['capability']={'enabled':True,'environment':'qa'};d=dialog(cp);opt=d.get_by_test_id('allow-matched-dispatch');expect(opt).to_be_visible();expect(opt).not_to_be_checked();d.get_by_test_id('allow-partner-reassignment').check();opt.check();expect(d.get_by_test_id('allow-partner-reassignment')).not_to_be_checked();expect(d.get_by_test_id('allow-partner-reassignment')).to_be_disabled();expect(d.get_by_test_id('cashfree-booking-btn')).to_be_disabled();nooverflow(cp);check('Strict QA gate, explicit matching opt-in, manual reassignment exclusion and paid button guard')
        fill(d);d.get_by_test_id('confirm-booking-btn').click();expect(d.get_by_test_id('dispatch-request-error')).to_be_visible();cp.wait_for_timeout(180);assert len(unpaid)==2;key=unpaid[-1]['dispatch_request_key'];d.get_by_test_id('confirm-booking-btn').click();cp.wait_for_url('**/customer/bookings');assert len(unpaid)==3 and unpaid[-1]['dispatch_request_key']==key;card=cp.get_by_test_id('booking-card-matched-1');expect(card).to_contain_text('Searching eligible partners');expect(card).to_contain_text('Not assigned yet');check('Uncertain matched request is not auto retried; explicit identical retry reuses key and history is searching')
        d=dialog(cp);expect(d.get_by_test_id('allow-matched-dispatch')).not_to_be_checked();fill(d);d.get_by_test_id('cashfree-booking-btn').click();cp.wait_for_url('**/customer/bookings');assert len(paid)==1 and not any(k in paid[0] for k in ('dispatch_request_key','dispatch_preference','allow_partner_reassignment'));check('Separate mocked sandbox checkout remains unchanged and never sends dispatch or manual consent')
        p1=context(browser,'provider','p1',360);v1=p1.new_page();v1.goto(BASE+'/provider/bookings');expect(v1.get_by_test_id('dispatch-saved-state')).to_contain_text('Not receiving');v1.get_by_test_id('dispatch-accepting').check();v1.get_by_test_id('dispatch-add-window').click();v1.get_by_test_id('dispatch-window-start-0').fill(window_start.astimezone(IST).strftime('%Y-%m-%dT%H:%M'));v1.get_by_test_id('dispatch-window-end-0').fill(window_end.astimezone(IST).strftime('%Y-%m-%dT%H:%M'));v1.get_by_test_id('dispatch-save-preferences').click();expect(v1.get_by_test_id('dispatch-offer-offer-p1')).to_be_visible();assert len(pref_updates)==1 and pref_updates[0]['accepting_requests'] is True;nooverflow(v1);assert 'PREASSIGN_PRIVATE' not in v1.locator('body').inner_text();check('Provider explicitly saves availability in UTC (entered IST) and sees redacted published-zone offers only')
        p2=context(browser,'provider','p2',390);v2=p2.new_page();v2.goto(BASE+'/provider/bookings');expect(v2.get_by_test_id('dispatch-offer-offer-p2')).to_be_visible();assert 'PREASSIGN_PRIVATE' not in v2.locator('body').inner_text();v2.get_by_test_id('dispatch-accept-offer-p2').click();expect(v2.get_by_test_id('dispatch-confirm-offer-p2')).to_be_visible();assert not actions
        v1.get_by_test_id('dispatch-accept-offer-p1').click();expect(v1.get_by_test_id('dispatch-confirm-offer-p1')).to_be_visible();assert not actions;v1.get_by_test_id('dispatch-confirm-offer-p1').click();expect(v1.get_by_test_id('booking-matched-1')).to_contain_text('WINNER_PRIVATE_ADDRESS');assert state['matched']['provider_id']=='p1' and len(actions)==1;expect(v1.get_by_test_id('booking-matched-1')).to_contain_text('Accepted');check('Explicit first acceptance receives server assignment; exact address appears only in winner assigned booking, not offer')
        v2.get_by_test_id('dispatch-confirm-offer-p2').click();expect(v2.get_by_test_id('dispatch-message')).to_contain_text('no assignment claimed');expect(v2.get_by_test_id('dispatch-empty')).to_be_visible();expect(v2.get_by_test_id('booking-matched-1')).to_have_count(0);assert 'WINNER_PRIVATE_ADDRESS' not in v2.locator('body').inner_text() and len(actions)==2;check('Losing stale acceptance gets 409, reloads and never displays winner private details even under injected wrong-owner feed')
        cp.reload();card=cp.get_by_test_id('booking-card-matched-1');expect(card).to_contain_text('Fictional Winning Partner');expect(card.get_by_test_id('dispatch-assigned-history')).to_be_visible();expect(card.get_by_text('Accepted',exact=True)).to_be_visible();check('Customer history moves from searching to assigned/accepted based on server record')
        v1.get_by_test_id('dispatch-decline-offer-decline').click();expect(v1.get_by_test_id('dispatch-confirm-offer-decline')).to_be_visible();assert len(actions)==2;v1.get_by_test_id('dispatch-confirm-offer-decline').click();expect(v1.get_by_test_id('dispatch-message')).to_contain_text('recorded your decline');assert len(actions)==3 and actions[-1][1].endswith('/decline');check('Explicit decline updates only own redacted offer, no customer cancellation')
        browser.close()
finally:server.shutdown();server.server_close()
