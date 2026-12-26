"""Local fictional account test. No real SMS, payment, GPS or external calls."""
from playwright.sync_api import sync_playwright, expect
from urllib.parse import urlsplit
import sys
origin='http://127.0.0.1:'+sys.argv[1]
checks=[]
def mark(msg):checks.append(msg);print('PASS',msg,flush=True)
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 ctx=b.new_context(viewport={'width':360,'height':800},is_mobile=True,has_touch=True)
 ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(origin).netloc else r.abort())
 page=ctx.new_page();page.set_default_timeout(45000);expect.set_options(timeout=30000)
 def T(t):return page.get_by_test_id(t)
 def fit():
  assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'), page.evaluate('({scroll:document.documentElement.scrollWidth,width:window.innerWidth})')
 def login(role):
  page.goto(origin+'/login');expect(T('login-submit-btn')).to_be_visible()
  T('login-email-input').fill(role+'@example.com');T('login-password-input').fill('Fictional-Loopback-Only!');T('login-submit-btn').click();page.wait_for_url('**/'+role+'/dashboard')
  expect(T('mobile-account-toggle') if page.viewport_size['width']<1024 else T('logout-btn')).to_be_visible()
  assert page.evaluate('!!localStorage.getItem("token")')
 def logout(role,w):
  if w<1024:
   toggle=T('mobile-account-toggle');expect(toggle).to_have_attribute('aria-expanded','false')
   toggle.click();expect(T('mobile-logout-btn')).to_be_visible();expect(T('mobile-account-deletion-link')).to_be_visible()
   bb=T('mobile-logout-btn').bounding_box();assert bb['height']>=44 and bb['x']>=0 and bb['x']+bb['width']<=w+1,bb
   page.keyboard.press('Escape');expect(toggle).to_have_attribute('aria-expanded','false');expect(toggle).to_be_focused()
   toggle.click();expect(T('mobile-account-deletion-link')).to_have_attribute('href','/account-deletion')
   T('mobile-logout-btn').click()
  else:T('logout-btn').click()
  page.wait_for_url('**/login');expect(T('login-submit-btn')).to_be_visible()
  assert not page.evaluate('localStorage.getItem("token")')
  page.goto(origin+'/'+role+'/dashboard');page.wait_for_url('**/login')
  assert page.request.get(origin+'/api/auth/me').status==401
 for width in [320,360,390,412,768,1024]:
  page.set_viewport_size({'width':width,'height':850})
  for role in ['customer','provider','admin']:
   login(role);fit();logout(role,width)
   mark(f'{role} at {width}px: login, no document overflow, accessible logout, token cleared, protected route returns to login')
 b.close()
print('Verified',len(checks),'mobile/desktop role-width scenarios',flush=True)
