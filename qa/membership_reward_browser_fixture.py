"""Fictional loopback fixture only. No real payment or payout provider call."""
import os,sys,asyncio,secrets
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for k in list(os.environ):
 if k.startswith(('CASHFREE_','RAZORPAY_','OTP_','MC_','MESSAGECENTRAL_','ENDLESSPATH_','COMMISSION_','COUPON_','FOREGROUND_GPS_')):os.environ.pop(k,None)
os.environ.update(MONGO_URL='mongodb://127.0.0.1:27017',DB_NAME='fictional_membership_reward',JWT_SECRET_KEY=secrets.token_hex(32),STAGING_MODE='1',STAGING_ACCESS_PASSWORD=secrets.token_hex(32),ENDLESS_PATH_DEPLOYMENT='preview',OTP_MODE='off',CASHFREE_MODE='sandbox',ENDLESSPATH_MEMBERSHIP_SANDBOX_ENABLED='1',ENDLESSPATH_MEMBERSHIP_QA_FIXTURES_ENABLED='1',ENDLESSPATH_LOYALTY_QA_ENABLED='1',FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
sys.path.insert(0,str(ROOT/'backend'));import server,membership
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient().qa
password='Fictional-Loopback-Only!';orders={}
server.cashfree_sandbox.configured=lambda:True
async def create(payload,key):
 oid=payload['order_id'];r=await server.db.cashfree_orders.find_one({'_id':oid})
 assert r['kind']=='subscription' and r['plan']=='advance' and r['amount_paise']==29900 and payload['order_amount']==299 and payload['order_currency']=='INR'
 orders.setdefault(oid,{'order_id':oid,'order_currency':'INR','order_amount':299.,'order_status':'PAID'});print('FICTIONAL MEMBERSHIP ORDER',len(orders),flush=True)
 return {'order_id':oid,'payment_session_id':'fictional-'+oid}
async def get(oid):return orders[oid].copy()
server.cashfree_sandbox.create_order=create;server.cashfree_sandbox.get_order=get
async def seed():
 now=datetime.now(timezone.utc);stamp=now.isoformat();ids={}
 for name,role in [('customer','customer'),('elite','customer'),('provider','provider'),('admin','admin')]:
  ids[name]=str((await server.db.users.insert_one({'email':name+'@example.com','password':server.get_password_hash(password),'full_name':'Fictional '+name,'phone':'0000000000','role':role,'credits':5,'is_active':True,'created_at':stamp})).inserted_id)
 await server.db.provider_profiles.insert_one({'user_id':ids['provider'],'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
 start=now-timedelta(days=5)
 await server.db.subscriptions.insert_one({'user_id':ids['elite'],'plan_type':'elite','amount':599.0,'start_date':start.isoformat(),'end_date':membership.six_months_after(start).isoformat(),'is_active':True,'membership_origin':'fictional_qa_fixture','payment_id':'fictional-membership-elite-browser'})
 cat=str((await server.db.categories.insert_one({'name':'Fictional QA services','description':'Synthetic fixture','icon':'wrench','created_at':stamp})).inserted_id)
 svc=str((await server.db.services.insert_one({'title':'Fictional home cleaning','description':'Synthetic fixture','category_id':cat,'category_name':'Fictional QA services','price':100,'duration_minutes':60,'location':'Fictional area','created_at':stamp,'rating':0,'reviews_count':0,'is_active':True,'provider_id':ids['provider'],'provider_name':'Fictional provider'})).inserted_id)
 for n in range(6):
  completed=(now-timedelta(hours=3,minutes=n)).isoformat();report=(now-timedelta(hours=2,minutes=n)).isoformat();ack=(now-timedelta(hours=1,minutes=n)).isoformat()
  await server.db.bookings.insert_one({'customer_id':ids['elite'],'customer_name':'Fictional elite','provider_id':ids['provider'],'provider_name':'Fictional provider','service_id':svc,'service_title':'Fictional home cleaning','status':'completed','payment_mode':'cash','payment_status':'cash_acknowledged','price':100,'cash_expected_amount_paise':10000,'created_at':start.isoformat(),'scheduled_date':completed,'completed_at':completed,'service_address':'Fictional address','tracking_reference':'QA-REWARD-'+str(n),'cash_provider_report':{'actor_id':ids['provider'],'amount_paise':10000,'at':report},'cash_customer_acknowledgement':{'actor_id':ids['elite'],'amount_paise':10000,'decision':'confirm','at':ack}})
asyncio.run(seed());uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
