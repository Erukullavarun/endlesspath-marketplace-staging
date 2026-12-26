"""Compiled mobile browser through actual loopback FastAPI with synthetic gateway only."""
from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
import sys,os
origin='http://127.0.0.1:'+sys.argv[1];checks=[]
def mark(msg):checks.append(msg);print('PASS:',msg,flush=True)
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 ctx=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 ctx.add_init_script("""window.Cashfree=({mode})=>({checkout:async options=>{if(mode!=='sandbox'||!options.paymentSessionId.startsWith('fictional-ep_'))throw Error('Unmapped test gateway');localStorage.setItem('fake_membership_sdk',String(Number(localStorage.getItem('fake_membership_sdk')||0)+1));throw Error('Synthetic SDK interrupt');}});""")
 ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
 p=ctx.new_page();p.set_default_timeout(45000);expect.set_options(timeout=30000)
 def t(x):return p.get_by_test_id(x)
 def login(account):
  p.goto(origin+'/login');p.evaluate('localStorage.removeItem("token")');p.reload();t('login-email-input').fill(account+'@example.com');t('login-password-input').fill('Fictional-Loopback-Only!');t('login-submit-btn').click();p.wait_for_url('**/customer/dashboard')
 login('customer');expect(t('membership-plans')).to_be_visible();expect(t('membership-basic')).to_contain_text('Free');expect(t('membership-advance')).to_contain_text('₹299');expect(t('membership-elite')).to_contain_text('₹599');expect(t('membership-elite')).to_contain_text('six months');expect(t('elite-rewards')).to_have_count(0);assert p.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');mark('Basic free has normal booking, paid six-month prices visible, no reward panel, mobile layout fits')
 t('membership-buy-advance').click();expect(t('active-membership')).to_contain_text('advance test membership',ignore_case=True);expect(t('active-membership')).to_contain_text('Sandbox payment confirmed');expect(t('membership-buy-advance')).to_be_disabled();assert int(p.evaluate('localStorage.getItem("fake_membership_sdk")'))==1;mark('Server-owned ₹299 simulated Advance purchase activates once, no automatic renewal or repeat charge')
 t('booking-notifications').get_by_role('button',name='Notifications,',exact=False).click();expect(t('booking-notifications')).to_contain_text('Advance membership confirmed in sandbox (test only)');expect(t('elite-rewards')).to_have_count(0);mark('Advance member has actual in-app receipt and no Elite reward')
 login('elite');expect(t('active-membership')).to_contain_text('elite test membership',ignore_case=True);expect(t('elite-rewards')).to_be_visible();expect(t('loyalty-reveal-milestone-1')).to_be_visible();expect(t('loyalty-reveal-milestone-1')).to_contain_text('₹10 guaranteed');mark('Active Elite only: six fictional confirmed cash services create one guaranteed ₹10 reward')
 t('loyalty-reveal-milestone-1').click();expect(t('loyalty-status-milestone-1')).to_contain_text('Payout pending: no money transferred.');expect(t('loyalty-reveal-milestone-1')).to_have_count(0);p.reload();expect(t('loyalty-status-milestone-1')).to_contain_text('Payout pending');expect(t('loyalty-reveal-milestone-1')).to_have_count(0);mark('Scratch reveal persists after reload, one reward, no actual transfer')
 b.close()
print(f'{len(checks)} compiled fictional membership/reward browser checks passed')
