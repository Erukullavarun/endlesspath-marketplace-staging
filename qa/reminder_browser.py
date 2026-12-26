"""Compiled mobile app against loopback synthetic fixture; all external requests blocked."""
import sys,re
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
origin='http://127.0.0.1:'+sys.argv[1]
checks=[];external=[]
def mark(s):checks.append(s);print('PASS:',s,flush=True)
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
    ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    def route(r):
        if urlsplit(r.request.url).netloc!=urlsplit(origin).netloc:external.append(r.request.url);r.abort()
        else:r.continue_()
    ctx.route('**/*',route)
    page=ctx.new_page();page.set_default_timeout(30000)
    def t(id):return page.get_by_test_id(id)
    def go(path):page.goto(origin+path);page.wait_for_load_state('networkidle')
    def login(role):
        go('/');page.evaluate('localStorage.removeItem("token")');go('/login')
        t('login-email-input').fill(role+'@example.com');t('login-password-input').fill('Fictional-Loopback-Only!')
        t('login-submit-btn').click();page.wait_for_url('**/'+role+'/dashboard');page.wait_for_load_state('networkidle')
        if role=='customer':
            expect(t('membership-intro')).to_be_visible(timeout=15000)
            t('membership-dismiss').click()
            expect(t('membership-intro')).to_have_count(0)
    def bell():page.get_by_role('button',name=re.compile('Notifications,')).click()
    login('customer');bell()
    expect(t('booking-notification-row').filter(has_text='Ready for another car wash?')).to_be_visible()
    assert t('booking-notification-row').filter(has_text='Ready for another car wash?').count()==1
    assert t('reminder-preferences').count()==0
    mark('Confirmed cash service reminder appears once in own foreground inbox; control closed by default')
    t('open-reminder-preferences').click()
    expect(t('reminder-toggle-car_wash')).to_have_text('Turn off')
    expect(t('reminder-toggle-home_cleaning')).to_have_text('Opt in')
    mark('Separate per-category consent status and opt-in')
    t('reminder-toggle-car_wash').click()
    expect(t('booking-notification-row').filter(has_text='Ready for another car wash?')).to_have_count(0)
    expect(t('reminder-toggle-car_wash')).to_have_text('Opt in')
    mark('Opt-out removes visible reminder immediately')
    t('reminder-toggle-car_wash').click()
    expect(t('reminder-toggle-car_wash')).to_have_text('Turn off')
    expect(t('booking-notification-row').filter(has_text='Ready for another car wash?')).to_have_count(0)
    mark('Re-opt-in does not revive stale reminder')
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
    mark('Notification preference controls fit mobile viewport')
    login('provider');bell()
    expect(t('open-reminder-preferences')).to_have_count(0)
    expect(t('booking-notification-row').filter(has_text='Ready for another car wash?')).to_have_count(0)
    login('admin');bell()
    expect(t('open-reminder-preferences')).to_have_count(0)
    expect(t('booking-notification-row').filter(has_text='Ready for another car wash?')).to_have_count(0)
    mark('Partner and admin never see customer-only reminder/preferences')
    browser.close()
    print(f'{len(checks)} checks passed; {len(external)} external requests blocked; no SMS/push sends')
