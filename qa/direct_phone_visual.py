from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
from pathlib import Path
import sys
base='http://127.0.0.1:'+sys.argv[1]
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/tmp/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--single-process','--no-zygote'])
 c=b.new_context(viewport={'width':390,'height':844},device_scale_factor=1.5,is_mobile=True,has_touch=True)
 c.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(base).netloc else r.abort())
 page=c.new_page();page.goto(base);expect(page.get_by_test_id('phone-pilot-mobile')).to_be_visible(timeout=20000)
 assert page.get_by_test_id('login-email-input').count()==0
 assert page.get_by_test_id('login-submit-btn').is_disabled()
 assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
 page.screenshot(path='evidence/Actual_Customer_Mobile_OTP_Screen.png',full_page=True)
 b.close()
print('Actual compiled mobile-first screen captured; no OTP sent')
