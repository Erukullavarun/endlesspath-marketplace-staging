"""Browser UI contract fixture only, no real OTP, remote server, accounts or payments."""
from pathlib import Path
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
import json,os
R=Path(__file__).resolve().parents[1]; root=R/'frontend/build'; calls=[]; feature=True; challenge='a'*43
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*args,**kw):super().__init__(*args,directory=str(root),**kw)
 def log_message(self,*args):pass
 def payload(self,data,status=200):self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(json.dumps(data).encode())
 def do_GET(self):
  path=urlsplit(self.path).path
  if path=='/api/auth/phone-pilot/capability':return self.payload({'enabled':feature})
  if path=='/api/auth/me':return self.payload({'id':'fixture','role':'customer','full_name':'Fictional QA customer'})
  if path.startswith('/api/'):return self.payload([])
  if path in ('/login','/customer/dashboard'):self.path='/index.html'
  return super().do_GET()
 def do_POST(self):
  path=urlsplit(self.path).path; data=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or '{}');calls.append((path,data))
  if path=='/api/auth/phone-pilot/begin':return self.payload({'otp_required':True,'challenge_id':challenge,'channel':'sms','expires_in':300,'message':'If this number is eligible, a verification code will arrive shortly.'},202)
  if path=='/api/auth/phone-pilot/verify':
   if data.get('code')!='123456':return self.payload({'detail':'Invalid or expired verification code'},400)
   return self.payload({'access_token':'fictional-test-session','user':{'id':'fixture','role':'customer','full_name':'Fictional QA customer','credits':0}})
  return self.payload({'detail':'Fixture route unavailable'},403)
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
results=[]
def check(name,ok):assert ok,name;results.append(name);print('PASS',name,flush=True)
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path=os.getenv('QA_CHROMIUM','/tmp/chromium'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--single-process','--no-zygote']);ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);remote=[]
 def intercept(route):
  if not route.request.url.startswith(base+'/'):remote.append(route.request.url.split('/')[2]);route.abort();return
  route.continue_()
 ctx.route('**/*',intercept);page=ctx.new_page();page.goto(base+'/login');page.get_by_test_id('phone-pilot-mobile').wait_for();check('capability-enabled mobile-first pilot',page.get_by_test_id('phone-pilot-tab').get_attribute('aria-pressed')=='true' and page.get_by_test_id('login-submit-btn').is_disabled());check('mobile layout fits 390px',page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'))
 page.get_by_test_id('password-tab').click();check('password option remains unchanged',page.get_by_test_id('login-email-input').is_visible() and page.get_by_test_id('login-password-input').is_visible());page.get_by_test_id('phone-pilot-tab').click();page.get_by_test_id('phone-pilot-mobile').fill('9000000000');check('test-SMS requires affirmative checkbox',page.get_by_test_id('login-submit-btn').is_disabled() and not calls);page.get_by_test_id('phone-pilot-consent').check();page.get_by_test_id('login-submit-btn').click();page.get_by_test_id('login-otp-input').wait_for();check('one explicit send, generic acknowledgement, no stored session',calls==[('/api/auth/phone-pilot/begin',{'phone':'9000000000','consent':True})] and page.get_by_text('If this number is eligible',exact=False).is_visible() and page.evaluate("localStorage.getItem('token')") is None)
 page.get_by_test_id('login-otp-input').fill('000000');page.get_by_test_id('login-submit-btn').click();page.get_by_text('Invalid or expired verification code. Try again or restart.',exact=False).first.wait_for();check('wrong mock code is nondisclosing',page.evaluate("localStorage.getItem('token')") is None);page.get_by_test_id('login-otp-input').fill('123456');page.get_by_test_id('login-submit-btn').click();page.wait_for_url('**/customer/dashboard');check('mock verification routes customer dashboard',page.evaluate("localStorage.getItem('token')")=='fictional-test-session');page.evaluate('localStorage.clear()');feature=False;page.goto(base+'/login');page.get_by_test_id('login-email-input').wait_for();page.wait_for_timeout(300);check('feature false removes phone tab',page.get_by_test_id('phone-pilot-tab').count()==0);check('no external fetch permitted by fixture',all(x.startswith(('fonts.googleapis.com','fonts.gstatic.com')) for x in remote));ctx.close();browser.close()
server.shutdown();print(f'{len(results)}/{len(results)} browser mock UI checks passed; no real OTP or device credentials.',flush=True)
