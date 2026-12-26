"""Loopback-only integration fixture: no real provider, user, database, or SMS."""
import os,sys,asyncio,secrets
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
for k in list(os.environ):
 if k.startswith(('CASHFREE_','RAZORPAY_','MC_','OTP_','TWOFACTOR_','MESSAGECENTRAL_','FOREGROUND_GPS_','MATCHED_DISPATCH_')):os.environ.pop(k,None)
os.environ.update(
 MONGO_URL='mongodb://127.0.0.1:27017',DB_NAME='loopback_phone_fixture',JWT_SECRET_KEY=secrets.token_hex(32),
 STAGING_MODE='1',STAGING_ACCESS_PASSWORD=secrets.token_hex(32),ENDLESS_PATH_DEPLOYMENT='preview',
 OTP_MODE='sms',OTP_SIGNING_SECRET=secrets.token_hex(32),OTP_PHONE_FIRST_PILOT='1',OTP_DIRECT_PHONE_PILOT='1',
 OTP_DIRECT_PHONE_PILOT_NONCE=secrets.token_urlsafe(32),
 OTP_DIRECT_PHONE_PILOT_EXPIRES_UTC=(datetime.now(timezone.utc)+timedelta(minutes=14)).strftime('%Y-%m-%dT%H:%M:%SZ'),
 OTP_STAGING_PILOT_EMAIL='customer@example.com',OTP_STAGING_ALLOWED_PHONE='+919000000000',
 OTP_SMS_PROVIDER='messagecentral',MC_AUTH_TOKEN='synthetic-local-transport-no-network',
 CASHFREE_MODE='sandbox',FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
sys.path.insert(0,str(ROOT/'backend'))
import server,otp_login,phone_pilot
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient().qa
PASSWORD='Fictional-Loopback-Only!'
events=[]
async def fake_mc(method,endpoint,params):
 if endpoint=='/send':
  assert method=='POST' and params.get('mobileNumber')=='9000000000'
  events.append('send'); print('FICTIONAL SMS SEND',len([i for i in events if i=='send']),flush=True)
  return True,{'responseCode':200,'data':{'verificationId':'123456789','timeout':180}}
 if endpoint=='/validateOtp':
  assert method=='GET' and params['verificationId']=='123456789'
  events.append('verify')
  ok=params['code']=='123456'
  return True,{'responseCode':200 if ok else 702,'data':{'verificationId':'123456789','verificationStatus':'VERIFICATION_COMPLETED' if ok else 'VERIFICATION_FAILED'}}
 raise AssertionError('Unrecognized fake provider route')
otp_login.mc_call=fake_mc
async def forbidden(*a,**k):raise AssertionError('External provider call is prohibited in the fixture')
otp_login.deliver=forbidden
server.cashfree_sandbox.create_order=forbidden
server.cashfree_sandbox.get_order=forbidden
async def seed():
 now=datetime.now(timezone.utc).isoformat()
 ids={}
 for role in ('customer','provider','admin'):
  ids[role]=str((await server.db.users.insert_one({'email':role+'@example.com','password':server.get_password_hash(PASSWORD),'full_name':'Fictional '+role,'phone':'9000000000' if role=='customer' else '0000000000','role':role,'credits':5,'is_active':True,'created_at':now})).inserted_id)
 await server.db.provider_profiles.insert_one({'user_id':ids['provider'],'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
 cid=str((await server.db.categories.insert_one({'name':'Fictional cleaning','description':'Local integration fixture only','icon':'home','created_at':now})).inserted_id)
 await server.db.services.insert_one({'provider_id':ids['provider'],'provider_name':'Fictional service partner','title':'Fictional cleaning service','description':'Local integration fixture only','category_id':cid,'category_name':'Fictional cleaning','price':599,'duration_minutes':60,'location':'Fictional service area','created_at':now,'rating':0,'reviews_count':0,'is_active':True})
asyncio.run(seed())
uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
