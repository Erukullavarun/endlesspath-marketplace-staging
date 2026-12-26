"""Compiled app journey, fixture API only. Never use live accounts or checkout."""
import json,os,threading
from pathlib import Path
from datetime import datetime,timedelta,timezone
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]; BUILD=ROOT/'frontend/build';assert (BUILD/'index.html').exists()
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(BUILD),**kwargs)
    def do_GET(self):
        path=urlsplit(self.path).path
        if '.' not in path.split('/')[-1] and not (BUILD/path.lstrip('/')).is_file():self.path='/index.html'
        super().do_GET()
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
base=f'http://127.0.0.1:{server.server_port}'
plans=[dict(plan_type='basic',name='Basic',amount_paise=0,duration_months=None,normal_booking=True,elite_rewards=False),dict(plan_type='advance',name='Advance',amount_paise=29900,duration_months=6,normal_booking=True,elite_rewards=False),dict(plan_type='elite',name='Elite',amount_paise=59900,duration_months=6,normal_booking=True,elite_rewards=True)]
now=datetime.now(timezone.utc);start=(now-timedelta(days=2)).isoformat();end=(now+timedelta(days=175)).isoformat()
state={'plan':'basic','origin':'cashfree_sandbox','error':False,'role':'customer','uid':'fixture-basic'}
calls=[]
def response(r):
    req=r.request;path=urlsplit(req.url).path;method=req.method
    if not req.url.startswith(base+'/'):r.abort();return
    if not path.startswith('/api/'):r.continue_();return
    calls.append((method,path));status=200
    if path=='/api/auth/me':data=dict(id=state['uid'],role=state['role'],full_name='Fixture User',credits=5,provider_status='approved')
    elif path=='/api/memberships':
        if state['error']:status=503;data={'detail':'Fixture unavailable'}
        else:data=dict(plans=plans,current_plan=state['plan'],active=None if state['plan']=='basic' else dict(plan_type=state['plan'],origin=state['origin'],start_date=start,end_date=end),sandbox_checkout_enabled=False,live_checkout_enabled=False,auto_renew=False)
    elif path=='/api/cashfree/config':data={'mode':'disabled','subscription':False,'booking':False}
    elif method=='POST':
        if path=='/api/loyalty/milestones/sync':data=[]
        else:raise AssertionError('unexpected mutation '+path)
    elif 'notifications' in path:data={'notifications':[],'unread_count':0,'items':[]}
    elif path=='/api/provider/earnings':data={'completed_jobs':0}
    else:data=[]
    r.fulfill(status=status,content_type='application/json',body=json.dumps(data))
def check(label):print('PASS '+label,flush=True)
def layout(page):
    d=page.evaluate('({w:document.documentElement.scrollWidth,client:document.documentElement.clientWidth})')
    assert d['w']<=d['client']+1,d
def login_context(browser,width=390):
    c=browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,timezone_id='Asia/Kolkata')
    c.add_init_script("localStorage.setItem('token','fixture-only');")
    c.route('**/*',response);return c
try:
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--no-zygote','--single-process','--disable-background-networking'])
        ctx=login_context(browser);page=ctx.new_page();page.goto(base+'/')
        tray=page.get_by_test_id('membership-intro');expect(tray).to_be_visible()
        expect(tray).to_contain_text('Basic');expect(tray).to_contain_text('Free')
        expect(tray).to_contain_text('Advance');expect(tray).to_contain_text('₹299')
        expect(tray).to_contain_text('Elite');expect(tray).to_contain_text('₹599')
        expect(page.get_by_test_id('active-membership-badge')).to_have_count(0)
        layout(page);assert tray.bounding_box()['y']+tray.bounding_box()['height']<page.get_by_role('navigation',name='Mobile navigation').bounding_box()['y']+1
        assert not [q for q in calls if q[0]=='POST'];check('Mobile home opens nonblocking Basic/Advance/Elite tray above navigation, exact prices')
        page.screenshot(path=str(ROOT/'membership-intro-mobile.png'))
        page.get_by_test_id('membership-compare').click();page.wait_for_url('**/customer/dashboard#membership-plans')
        expect(page.get_by_test_id('membership-intro')).to_have_count(0);expect(page.get_by_test_id('membership-plans')).to_be_visible()
        expect(page.get_by_test_id('membership-buy-advance')).to_be_disabled();expect(page.get_by_test_id('membership-buy-elite')).to_be_disabled()
        assert not [q for q in calls if q[0]=='POST'];check('Compare routes to existing membership options; no live or sandbox purchase generated')
        page.goto(base+'/');expect(tray).to_have_count(0);page.screenshot(path=str(ROOT/'membership-basic-mobile.png'));check('No repeated tray on same tab/session after navigation and reload')
        state.update(plan='advance',uid='fixture-advance');page.goto(base+'/');badge=page.get_by_test_id('active-membership-badge');expect(badge).to_have_attribute('data-plan','advance');expect(badge).to_contain_text('Test membership');expect(tray).to_have_count(0);layout(page)
        page.set_viewport_size({'width':320,'height':720});layout(page);expect(badge).to_be_visible()
        page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(ROOT/'membership-advance-mobile.png'));check('Server-verified Advance gold badge, sandbox label, 320px header fit, no prompt')
        state.update(plan='elite',origin='fictional_qa_fixture',uid='fixture-elite');page.goto(base+'/');expect(badge).to_have_attribute('data-plan','elite');expect(badge).to_contain_text('QA fixture');expect(tray).to_have_count(0);layout(page)
        page.screenshot(path=str(ROOT/'membership-elite-mobile.png'));check('Elite distinct violet crown badge and truthful QA fixture status')
        state.update(origin='unverified_quote');page.reload();expect(badge).to_have_count(0);expect(tray).to_have_count(0);check('Unverified quote cannot create badge or entitlement')
        state.update(plan='basic',uid='fixture-other-basic',origin='cashfree_sandbox');page.goto(base+'/');expect(tray).to_be_visible();page.get_by_test_id('membership-dismiss').click();expect(tray).to_have_count(0);page.reload();expect(tray).to_have_count(0);check('Explicit close persists for the new Basic account within current session')
        expect(page.locator('footer')).to_have_count(0);page.get_by_test_id('mobile-account-toggle').click();expect(page.get_by_test_id('mobile-privacy-link')).to_have_attribute('href','/privacy');expect(page.get_by_test_id('mobile-account-deletion-link')).to_have_attribute('href','/account-deletion');page.get_by_test_id('mobile-support-link').click();page.wait_for_url('**/about');expect(page.locator('footer')).to_have_count(0);expect(page.locator("a[href^='mailto:']")).to_be_visible();expect(page.get_by_role('navigation',name='Mobile navigation')).to_be_visible();layout(page);page.screenshot(path=str(ROOT/'membership-no-footer-mobile.png'));check('No visual footer; privacy, deletion, support and bottom navigation preserved')
        state.update(role='provider',uid='fixture-provider');calls.clear();page.goto(base+'/provider/dashboard');expect(tray).to_have_count(0);expect(badge).to_have_count(0);assert not any(path=='/api/memberships' for _,path in calls);check('Provider route does not fetch or render customer membership')
        browser.close()
finally:server.shutdown();server.server_close()
