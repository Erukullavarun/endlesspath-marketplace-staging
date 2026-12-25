"""Browser acceptance test using a disposable simulated database; not a live DB test."""
import json,os,sys,secrets,subprocess,time,urllib.request,tempfile
from datetime import datetime,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:8765'
MONGO='mongodb://127.0.0.1:27097'
results=[]
def passed(name):
    results.append(name);print("PASS",name,flush=True)
def login(p,cred,role):
    p.goto(BASE+'/login')
    p.get_by_test_id('login-email-input').fill(cred['email'])
    p.get_by_test_id('login-password-input').fill(cred['password'])
    p.get_by_test_id('login-submit-btn').click()
    p.wait_for_url(f'**/{role}/dashboard',timeout=20000)
def context(b,**kw):
    c=b.new_context(**kw)
    c.route('**/*',lambda route:route.continue_() if route.request.url.startswith(BASE+'/') else route.abort())
    return c
def register(page,role,credentials,name):
    page.goto(BASE+'/register')
    page.get_by_test_id('register-name-input').fill(name)
    page.get_by_test_id('register-phone-input').fill('0000000000')
    page.get_by_test_id('register-email-input').fill(credentials['email'])
    page.get_by_test_id('register-password-input').fill(credentials['password'])
    page.get_by_test_id('role-'+role+'-btn').click()
    if role=='provider':
        page.get_by_test_id('register-category-select').select_option(index=1)
        page.get_by_test_id('register-experience-input').fill('2')
        page.get_by_test_id('register-description-input').fill('Fictional QA car wash')
    page.get_by_test_id('register-submit-btn').click()
    page.wait_for_url('**/login',timeout=15000)
def wait_http(proc):
    for _ in range(40):
        if proc.poll() is not None:raise RuntimeError('API server exited')
        try:
            if urllib.request.urlopen(BASE+'/api/',timeout=1).status==200:return
        except Exception:time.sleep(.5)
    raise RuntimeError('API not ready')
def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try:p.wait(timeout=10)
        except subprocess.TimeoutExpired:p.kill();p.wait()
if __name__=='__main__':
    creds={k:{'email':k+'@example.com','password':'Fictional-'+secrets.token_hex(8)} for k in ['admin','provider','customer']}
    env={k:v for k,v in os.environ.items() if not any(x in k for x in ('CASHFREE','RAZORPAY','MONGO_URL','ADMIN_','JWT_SECRET','DB_NAME'))}
    env.update(MONGO_URL=MONGO,DB_NAME='endlesspath_qa',JWT_SECRET_KEY=secrets.token_hex(32),FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'),CORS_ORIGINS=BASE,ADMIN_EMAIL=creds['admin']['email'],ADMIN_PASSWORD=creds['admin']['password'])
    py=str(ROOT/'.qa-venv/bin/python')
    log=open(ROOT.parent/'ep-provider-ui-api.log','w')
    mlog=open(ROOT.parent/'ep-provider-ui-db.log','w')
    proc=mongo=None
    def start_mongo():
        p=subprocess.Popen([os.environ['QA_MONGOD'],'--bind_ip','127.0.0.1','--port','27097','--dbpath',dbpath,'--quiet'],stdin=subprocess.DEVNULL,stdout=mlog,stderr=mlog)
        for _ in range(40):
            if p.poll() is not None:raise RuntimeError('MongoDB exited')
            import socket
            try:
                with socket.create_connection(('127.0.0.1',27097),timeout=.5):return p
            except OSError:time.sleep(.5)
        stop(p);raise RuntimeError('MongoDB not ready')
    def start_api():
        p=subprocess.Popen([py,'-c','from mongomock_motor import AsyncMongoMockClient; import server,uvicorn; server.db=AsyncMongoMockClient().fictional; uvicorn.run(server.app,host="127.0.0.1",port=8765,log_level="warning")'],cwd=ROOT/'backend',env=env,stdout=log,stderr=log)
        wait_http(p);return p
    try:
        with tempfile.TemporaryDirectory(prefix='endless-qa-db-') as dbpath:
            proc=start_api();passed('Application startup with simulated database')
            with sync_playwright() as playwright:
                b=playwright.chromium.launch(executable_path=os.environ['QA_CHROMIUM'],headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking'])
                customer=context(b,viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
                provider=context(b,viewport={'width':1280,'height':800},geolocation={'latitude':0.123456,'longitude':0.654321},permissions=['geolocation'])
                admin=context(b,viewport={'width':1280,'height':800})
                c=customer.new_page();v=provider.new_page();a=admin.new_page()
                register(v,'provider',creds['provider'],'Fictional Provider')
                login(v,creds['provider'],'provider')
                expect(v.get_by_text('Pending Approval',exact=True)).to_be_visible()
                passed('Provider registration and pending approval')
                login(a,creds['admin'],'admin')
                a.get_by_test_id('manage-providers-btn').click()
                expect(a.get_by_text('Fictional Provider')).to_be_visible()
                a.get_by_role('button',name='Approve',exact=True).click()
                expect(a.get_by_role('button',name='Block Provider')).to_be_visible()
                passed('Admin approves newly registered provider')
                v.reload()
                expect(v.get_by_role('heading',name='Provider Dashboard')).to_be_visible()
                v.get_by_test_id('manage-services-btn').click()
                v.get_by_test_id('add-service-btn').click()
                v.get_by_test_id('service-title-input').fill('Fictional Car Wash')
                v.get_by_test_id('service-description-input').fill('QA service only')
                v.get_by_test_id('service-category-select').select_option(index=1)
                v.get_by_test_id('service-price-input').fill('599')
                v.get_by_test_id('service-duration-input').fill('60')
                v.get_by_test_id('service-location-input').fill('Fictional Test City')
                v.get_by_test_id('create-service-btn').click()
                expect(v.get_by_text('Fictional Car Wash',exact=True)).to_be_visible()
                passed('Provider creates fixed-price ₹599 listing through UI')
                v.get_by_role('button',name='Edit',exact=True).click()
                v.get_by_test_id('service-price-input').fill('649')
                v.get_by_test_id('create-service-btn').click()
                expect(v.get_by_text('₹649',exact=True)).to_be_visible()
                v.get_by_role('button',name='Edit',exact=True).click()
                v.get_by_test_id('service-price-input').fill('599')
                v.get_by_test_id('create-service-btn').click()
                expect(v.get_by_text('₹599',exact=True)).to_be_visible()
                passed('Provider edits listing price through browser')
                v.get_by_role('button',name='Pause',exact=True).click()
                expect(v.get_by_text('Paused',exact=True)).to_be_visible()
                c.goto(BASE+'/services')
                expect(c.get_by_text('Fictional Car Wash',exact=True)).to_have_count(0)
                v.get_by_role('button',name='Publish',exact=True).click()
                expect(v.get_by_text('Published',exact=True)).to_be_visible()
                passed('Provider pauses and republishes service; hidden when paused')

                register(c,'customer',creds['customer'],'Fictional Customer')
                login(c,creds['customer'],'customer')
                expect(c.get_by_text('Credits',exact=True)).to_be_visible()
                passed('Mobile customer registration, login and dashboard')
                c.goto(BASE+'/services')
                expect(c.get_by_text('Fictional Car Wash',exact=True)).to_be_visible()
                expect(c.get_by_text('599',exact=True)).to_be_visible()
                passed('Customer sees published service and correct price')
                c.get_by_role('button',name='Book Now').click()
                c.get_by_test_id('booking-date-input').fill((datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'))
                c.get_by_test_id('booking-address-input').fill('Fictional Test Street')
                c.get_by_test_id('booking-notes-input').fill('QA only')
                c.get_by_test_id('confirm-booking-btn').click()
                c.wait_for_url('**/customer/bookings')
                expect(c.get_by_test_id('booking-tracking')).to_contain_text('Unpaid enquiry')
                expect(c.get_by_test_id('booking-tracking')).to_contain_text('Requested')
                passed('Mobile customer books without payment and receives tracking')
                v.goto(BASE+'/provider/bookings')
                expect(v.get_by_text('Fictional Car Wash',exact=True)).to_be_visible()
                expect(v.get_by_text('1 new requests',exact=False)).to_be_visible()
                passed('Provider receives request notification in app')
                a.goto(BASE+'/admin/bookings')
                expect(a.get_by_test_id('admin-booking-record')).to_contain_text('Fictional Car Wash')
                expect(a.get_by_test_id('admin-booking-record')).to_contain_text('unpaid')
                passed('Admin sees the same unpaid enquiry')
                v.get_by_role('button',name='Accept',exact=True).click()
                expect(v.get_by_test_id('booking-tracking')).to_contain_text('Accepted')
                expect(c.get_by_test_id('booking-tracking')).to_contain_text('Accepted',timeout=22000)
                passed('Customer receives accepted status automatically')
                v.get_by_role('button',name='On the way',exact=True).click()
                expect(v.get_by_test_id('booking-tracking')).to_contain_text('On the way')
                v.get_by_role('button',name='Share my current location',exact=True).click()
                expect(v.get_by_role('button',name='Stop sharing',exact=True)).to_be_visible()
                c.reload()
                expect(c.get_by_test_id('booking-tracking')).to_contain_text('Provider shared approximate location: 0.123, 0.654')
                passed('Opt-in fictional location appears to assigned customer')
                v.get_by_role('button',name='Start service',exact=True).click()
                expect(v.get_by_test_id('booking-tracking')).to_contain_text('In progress')
                v.get_by_role('button',name='Mark as completed',exact=True).click()
                expect(v.get_by_test_id('booking-tracking')).to_contain_text('Completed')
                c.reload()
                expect(c.get_by_test_id('booking-tracking')).to_contain_text('Completed')
                expect(c.get_by_text('Provider shared approximate location',exact=False)).to_have_count(0)
                passed('Service completion and automatic location removal')
                c.get_by_role('button',name='Leave Review').click()
                c.get_by_test_id('review-comment-input').fill('Fictional real DB QA review')
                c.get_by_test_id('submit-review-btn').click()
                expect(c.get_by_text('Review submitted successfully!',exact=False)).to_be_visible()
                passed('Customer review saved')
                b.close()
            stop(proc);proc=None;stop(mongo);mongo=None

    except Exception as e:
        print('FAILED/BLOCKED',type(e).__name__,str(e)[:600],flush=True);raise
    finally:
        stop(proc);stop(mongo);log.close();mlog.close()
        (ROOT.parent/'ep-provider-ui-results.json').write_text(json.dumps(results))
