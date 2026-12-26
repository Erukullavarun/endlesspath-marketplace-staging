"""Private fictional loopback fixture for service-detail/cart/checkout QA. No external call."""
import os,sys,asyncio,secrets
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for k in list(os.environ):
 if k.startswith(('CASHFREE_','RAZORPAY_','OTP_','MC_','MESSAGECENTRAL_','ENDLESSPATH_','COMMISSION_','COUPON_','FOREGROUND_GPS_')):os.environ.pop(k,None)
os.environ.update(MONGO_URL='mongodb://127.0.0.1:27017',DB_NAME='fictional_service_journey',JWT_SECRET_KEY=secrets.token_hex(32),STAGING_MODE='1',STAGING_ACCESS_PASSWORD=secrets.token_hex(32),ENDLESS_PATH_DEPLOYMENT='preview',OTP_MODE='off',CASHFREE_MODE='sandbox',FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
sys.path.insert(0,str(ROOT/'backend'));import server
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient().qa
password='Fictional-Loopback-Only!'
async def seed():
 stamp=datetime.now(timezone.utc).isoformat();ids={}
 for role in ('customer','provider','admin'):
  ids[role]=str((await server.db.users.insert_one({'email':role+'@example.com','password':server.get_password_hash(password),'full_name':'Fictional '+role,'phone':'0000000000','role':role,'credits':5,'is_active':True,'created_at':stamp})).inserted_id)
 await server.db.provider_profiles.insert_one({'user_id':ids['provider'],'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
 cat=str((await server.db.categories.insert_one({'name':'Car & Bike Care','description':'Fictional category','icon':'car','created_at':stamp})).inserted_id)
 await server.db.services.insert_one({'title':'Fictional Car Wash','description':'Exterior hand wash with cleaning cloth. Synthetic QA listing; no real provider.','category_id':cat,'category_name':'Car & Bike Care','price':599,'duration_minutes':45,'location':'Fictional service area','created_at':stamp,'rating':0,'reviews_count':0,'is_active':True,'provider_id':ids['provider'],'provider_name':'Fictional provider'})
asyncio.run(seed());uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
