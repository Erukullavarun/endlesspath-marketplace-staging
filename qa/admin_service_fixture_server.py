"""Only loopback, fictional isolated DB; no external provider or SMS/payment."""
import os,sys,asyncio,secrets
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
for k in list(os.environ):
    if k.startswith(('CASHFREE_','RAZORPAY_','MESSAGECENTRAL_','MC_','OTP_','TWOFACTOR_','FOREGROUND_GPS_','MATCHED_DISPATCH_','ENDLESSPATH_','SERVICE_REMINDER_')):os.environ.pop(k,None)
os.environ.update(MONGO_URL='mongodb://127.0.0.1:27017',DB_NAME='endlesspath_admin_service_fictional_qa',JWT_SECRET_KEY=secrets.token_hex(32),
    OTP_MODE='off',STAGING_MODE='1',STAGING_ACCESS_PASSWORD='Fictional-local-login-only-review-not-real',CASHFREE_MODE='sandbox',
    ENDLESS_PATH_DEPLOYMENT='preview',ENDLESSPATH_ADMIN_SERVICE_FICTIONAL_QA='1',FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
sys.path.insert(0,str(ROOT/'backend'))
import server,admin_services,otp_login
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient()[admin_services.FICTIONAL_DB]
PASS='Fictional-Loopback-Only!'
server.cashfree_sandbox.configured=lambda:False
async def forbidden(*a,**k):raise AssertionError('External provider action disabled in fixture')
server.cashfree_sandbox.create_order=forbidden
server.cashfree_sandbox.get_order=forbidden
otp_login.deliver=forbidden
otp_login.mc_call=forbidden
async def seed():
    stamp=datetime.now(timezone.utc).isoformat()
    roles=[('customer','customer','Fictional customer'),('provider','provider','Fictional selected shop'),('alternate','provider','Fictional alternate shop'),('pending','provider','Fictional pending shop'),('admin','admin','Fictional admin')]
    for email,role,name in roles:
        uid=str((await server.db.users.insert_one({'email':email+'@example.com','password':server.get_password_hash(PASS),'full_name':name,'phone':'0000000000','role':role,'credits':5,'is_active':True,'created_at':stamp})).inserted_id)
        if role=='provider':await server.db.provider_profiles.insert_one({'user_id':uid,'status':'pending' if email=='pending' else 'approved','rating':0,'completed_jobs':0,'total_earnings':0})
    await server.db.categories.insert_one({'name':'Fictional QA cleaning','description':'Synthetic service only','icon':'wrench','created_at':stamp})
asyncio.run(seed())
uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
