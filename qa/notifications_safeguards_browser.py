"""Private loopback only, exact combined app and fictional Mongo fixture."""
from playwright.sync_api import sync_playwright, expect
from datetime import datetime,timedelta,timezone
from urllib.parse import urlsplit
import os,sys
origin='http://127.0.0.1:'+sys.argv[1]
checks=[]
def mark(label):
    checks.append(label);print('PASS:',label,flush=True)
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
    # Fresh sign-in at each actor boundary; single-process Chromium can reuse
    # token storage across multiple browser contexts in this restricted runtime.
    ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
    page=ctx.new_page();page.set_default_timeout(25000);expect.set_options(timeout=20000);page.on("response",lambda resp:print("Auth fixture HTTP",resp.status,flush=True) if resp.url.endswith("/api/auth/me") else None);page.goto(origin)
    def login(account,role=None):
        page.evaluate('localStorage.removeItem("token")')
        page.goto(origin+'/login')
        page.get_by_test_id('login-email-input').fill(account+'@example.com')
        page.get_by_test_id('login-password-input').fill('Fictional-Loopback-Only!')
        page.get_by_test_id('login-submit-btn').click()
        page.wait_for_url('**/'+(role or account)+'/dashboard')
        return page
    def api(page,method,path,payload=None):
        return page.evaluate('''async ({method,path,payload})=>{const token=localStorage.getItem('token');const resp=await fetch(path,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},...(payload?{body:JSON.stringify(payload)}:{})});return {status:resp.status,data:await resp.json()}}''',{'method':method,'path':path,'payload':payload})
    def notif(page):return page.get_by_test_id('booking-notifications')
    def open_bell(page):
        button=notif(page).get_by_role('button',name='Notifications,',exact=False)
        if button.get_attribute('aria-expanded')!='true':button.click()
        return notif(page).get_by_role('region',name='Booking notifications')
    def reload_bell(page):
        page.reload();expect(notif(page)).to_be_visible();return open_bell(page)
    customer=login('customer')
    services=api(customer,'GET','/api/services')['data']
    original=next(x for x in services if x['provider_name']=='Fictional provider')
    alternate=next(x for x in services if x['provider_name']=='Fictional alternate provider')
    stamp=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
    booking=api(customer,'POST','/api/bookings',{'service_id':original['id'],'scheduled_date':stamp,'service_address':'Fictional private home','notes':'Fictional private note','allow_partner_reassignment':True})
    assert booking['status']==200,booking
    bid=booking['data']['id']
    panel=reload_bell(customer);expect(panel).to_contain_text('Booking request received')
    box=panel.bounding_box();assert box['x']>=0 and box['x']+box['width']<=391,box
    assert customer.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
    mark('Customer sees actual booking request notification; phone panel fits viewport')
    old=login('provider')
    panel=open_bell(old);expect(panel).to_contain_text('New order assigned to you')
    assert 'Fictional private home' not in panel.inner_text()
    expect(notif(old).get_by_role('button',name='Notifications, 1 unread')).to_be_visible()
    panel.get_by_role('button',name='Mark read').click()
    expect(notif(old).get_by_role('button',name='Notifications, 0 unread')).to_be_visible()
    panel=reload_bell(old);expect(panel).to_contain_text('New order assigned to you')
    expect(panel.get_by_role('button',name='Mark read')).to_have_count(0)
    mark('Approved provider receives generic order alert, read persists across refresh')
    admin=login('admin')
    panel=open_bell(admin);expect(panel).to_contain_text('New booking request received')
    assert 'Fictional private home' not in panel.inner_text()
    expect(panel.get_by_role('link',name='Open bookings')).to_have_attribute('href','/admin/bookings')
    panel.get_by_role('button',name='Mark read').first.click()
    expect(notif(admin).get_by_role('button',name='Notifications, 0 unread')).to_be_visible()
    panel=reload_bell(admin);expect(panel).to_contain_text('New booking request received')
    expect(panel.get_by_role('button',name='Mark read')).to_have_count(0)
    mark('Admin receives own generic booking inbox and read state persists; opens admin bookings')
    r=api(admin,'PATCH','/api/admin/bookings/'+bid+'/assignment',{'target_service_id':alternate['id'],'expected_provider_id':original['provider_id'],'expected_assignment_version':0})
    assert r['status']==200,r
    old=login('provider');panel=open_bell(old);expect(panel).to_contain_text('No recent notifications.')
    mark('Reassignment withdraws previous partner notification and unread count')
    new=login('partner','provider');panel=open_bell(new);expect(panel).to_contain_text('New order assigned to you')
    expect(notif(new).get_by_role('button',name='Notifications, 1 unread')).to_be_visible()
    r=api(new,'PATCH','/api/bookings/'+bid+'/status',{'status':'accepted'});assert r['status']==200,r
    customer=login('customer');panel=open_bell(customer);expect(panel).to_contain_text('Your booking was assigned to another partner')
    expect(panel).to_contain_text('Your booking was accepted')
    mark('New partner sees own notification; customer sees reassignment and accepted event')
    admin=login('admin');panel=open_bell(admin)
    expect(panel).to_contain_text('Booking reassigned to another partner')
    expect(panel).to_contain_text('Partner accepted a booking')
    mark('Admin receives reassignment and accepted events from actual booking lifecycle')
    r=api(admin,'PATCH','/api/admin/providers/'+alternate['provider_id']+'/status?status=blocked');assert r['status']==200,r
    new=login('partner','provider');panel=open_bell(new);expect(panel).to_contain_text('Notifications unavailable')
    expect(notif(new).get_by_role('button',name='Notifications, 0 unread')).to_be_visible()
    new.goto(origin+'/provider/bookings');expect(new.get_by_text('Fictional private home',exact=True)).to_have_count(0)
    r=api(new,'GET','/api/bookings/provider/me');assert r['status']==200,r
    record=next(x for x in r['data'] if x['id']==bid)
    assert record['provider_access_restricted'] is True and record['provider_work_allowed'] is False
    mark('Blocked partner receives no alert; restricted history contains no private home')
    customer=login('customer');panel=open_bell(customer);expect(panel).to_contain_text('Your booking was accepted')
    mark('Customer retains own status notifications after provider block')
    browser.close()
print('VERIFIED_BROWSER_CHECKS',len(checks),flush=True)
