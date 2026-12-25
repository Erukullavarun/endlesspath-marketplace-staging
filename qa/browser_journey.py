"""Local browser integration QA. Uses fake customer/provider/admin + mock database only."""
import json,os,sys,secrets,subprocess,time,urllib.request
from datetime import datetime,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:8765'
results=[]
def passed(name):
    results.append(name);print("PASS",name,flush=True)
def login(p,cred,role):
    p.goto(BASE+'/login')
    p.get_by_test_id('login-email-input').fill(cred['email'])
    p.get_by_test_id('login-password-input').fill(cred['password'])
    p.get_by_test_id('login-submit-btn').click()
    p.wait_for_url(f'**/{role}/dashboard',timeout=15000)
def context(b,**kw):
    c=b.new_context(viewport={'width':1280,'height':800},**kw)
    c.route('**/*',lambda route:route.continue_() if route.request.url.startswith(BASE+'/') else route.abort())
    return c

if __name__=='__main__':
    venv=ROOT/'.qa-venv/bin/python'
    py=str(venv) if venv.exists() else sys.executable
    log=open(ROOT.parent/'ep-browser-server.log','w')
    proc=subprocess.Popen([py,str(ROOT/'qa/serve_local_preview.py')],cwd=ROOT,stdout=log,stderr=log)
    creds_path=ROOT/'qa-local-credentials.json'
    try:
        for _ in range(25):
            try:
                if urllib.request.urlopen(BASE+'/api/',timeout=1).status==200:break
            except Exception:time.sleep(1)
        else:raise RuntimeError('Local preview server not reachable')
        creds=json.loads(creds_path.read_text())
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/usr/bin/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking'])
            customer=context(b)
            c=customer.new_page()
            c.goto(BASE+'/register')
            user={'email':'fictional-customer@example.com','password':'Fictional-'+secrets.token_hex(8)}
            c.get_by_test_id('register-name-input').fill('Fictional Customer')
            c.get_by_test_id('register-phone-input').fill('0000000000')
            c.get_by_test_id('register-email-input').fill(user['email'])
            c.get_by_test_id('register-password-input').fill(user['password'])
            c.get_by_test_id('role-customer-btn').click()
            c.get_by_test_id('register-submit-btn').click()
            c.wait_for_url('**/login')
            passed('Customer signup')
            login(c,user,'customer')
            expect(c.get_by_text('Credits',exact=True)).to_be_visible()
            passed('Customer login and dashboard')
            c.goto(BASE+'/services')
            expect(c.get_by_text('Fictional Car Wash',exact=True)).to_be_visible()
            expect(c.get_by_text('599',exact=True)).to_be_visible()
            passed('Service listing and fixed price')
            c.get_by_role('button',name='Book Now').click()
            c.get_by_test_id('booking-date-input').fill((datetime.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'))
            c.get_by_test_id('booking-address-input').fill('Fictional Test Street')
            c.get_by_test_id('booking-notes-input').fill('QA only')
            c.get_by_test_id('confirm-booking-btn').click()
            c.wait_for_url('**/customer/bookings')
            expect(c.get_by_test_id('booking-tracking')).to_contain_text('Unpaid enquiry')
            expect(c.get_by_test_id('booking-tracking')).to_contain_text('Requested')
            passed('No-payment enquiry created and tracking displayed')
            provider=context(b,geolocation={'latitude':0.123456,'longitude':0.654321},permissions=['geolocation'])
            v=provider.new_page()
            login(v,creds['provider'],'provider')
            v.goto(BASE+'/provider/bookings')
            expect(v.get_by_text('Fictional Car Wash',exact=True)).to_be_visible()
            expect(v.get_by_text('1 new requests',exact=False)).to_be_visible()
            passed('Assigned provider receives booking/in-app request count')
            admin=context(b);a=admin.new_page()
            login(a,creds['admin'],'admin')
            a.get_by_test_id('manage-bookings-btn').click()
            expect(a.get_by_test_id('admin-booking-record')).to_contain_text('Fictional Car Wash')
            expect(a.get_by_test_id('admin-booking-record')).to_contain_text('unpaid')
            passed('Admin sees booking and unpaid payment record')
            v.get_by_role('button',name='Accept',exact=True).click()
            expect(v.get_by_test_id('booking-tracking')).to_contain_text('Accepted')
            passed('Provider accepts service')
            v.get_by_role('button',name='On the way',exact=True).click()
            expect(v.get_by_test_id('booking-tracking')).to_contain_text('On the way')
            v.get_by_role('button',name='Share my current location',exact=True).click()
            expect(v.get_by_role('button',name='Stop sharing',exact=True)).to_be_visible()
            c.reload()
            expect(c.get_by_test_id('booking-tracking')).to_contain_text('Provider shared approximate location: 0.123, 0.654')
            passed('Provider consent and fictional approximate location visible to customer')
            v.get_by_role('button',name='Start service',exact=True).click()
            expect(v.get_by_test_id('booking-tracking')).to_contain_text('In progress')
            v.get_by_role('button',name='Mark as completed',exact=True).click()
            expect(v.get_by_test_id('booking-tracking')).to_contain_text('Completed')
            c.reload()
            expect(c.get_by_test_id('booking-tracking')).to_contain_text('Completed')
            expect(c.get_by_text('Provider shared approximate location',exact=False)).to_have_count(0)
            passed('Service completed, customer timeline updated, location removed')
            c.get_by_role('button',name='Leave Review').click()
            c.get_by_test_id('review-comment-input').fill('Fictional QA review')
            c.get_by_test_id('submit-review-btn').click()
            expect(c.get_by_text('Review submitted successfully!',exact=False)).to_be_visible()
            passed('Customer review submitted')
            c.get_by_test_id('logout-btn').click()
            c.evaluate('localStorage.clear()')
            c.reload()
            login(c,user,'customer')
            c.goto(BASE+'/customer/bookings')
            expect(c.get_by_test_id('booking-tracking')).to_contain_text('Completed')
            passed('Logout, cleared browser session, login and data recovery')
            a.goto(BASE+'/admin/dashboard')
            a.get_by_test_id('manage-categories-btn').click()
            expect(a.get_by_role('heading',name='Manage Categories')).to_be_visible()
            passed('Admin category management route')
            b.close()
    except Exception as e:
        print('BLOCKED/FAILED',type(e).__name__,str(e)[:500],flush=True)
        raise
    finally:
        (ROOT.parent/'ep-browser-results.json').write_text(json.dumps(results))
        proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill()
        log.close()
        if creds_path.exists():creds_path.unlink()
