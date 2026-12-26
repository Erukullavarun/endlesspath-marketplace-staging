"""Private loopback only. Synthetic accounts and in-memory mock DB; no external providers."""
import os, sys, asyncio, secrets
from pathlib import Path
from datetime import datetime, timezone, timedelta
from bson import ObjectId
ROOT=Path(__file__).resolve().parents[1]
for key in list(os.environ):
    if key.startswith(("CASHFREE_","RAZORPAY_","MESSAGECENTRAL_","FIREBASE_","FCM_","PUSH_","SMTP_")):os.environ.pop(key,None)
os.environ.update(MONGO_URL='mongodb://127.0.0.1:27017', DB_NAME='fictional_qa', JWT_SECRET_KEY=secrets.token_hex(32), OTP_MODE='off', STAGING_MODE='1', STAGING_ACCESS_PASSWORD='Fictional-local-login-only-review-key-not-real', CASHFREE_MODE='sandbox', ENDLESS_PATH_DEPLOYMENT='preview', FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
# Explicit opt-in only for this loopback fixture server. Default off elsewhere.
if "--gps" in sys.argv:os.environ["FOREGROUND_GPS_ENABLED"]="1"
else:os.environ.pop("FOREGROUND_GPS_ENABLED",None)
sys.path.insert(0,str(ROOT/'backend'))
import server
import service_reminders
os.environ["SERVICE_REMINDER_QA_ENABLED"]="1"
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient().qa
PASS='Fictional-Loopback-Only!'
async def seed():
    now=datetime.now(timezone.utc).isoformat()
    ids={}
    for role in ['customer','provider','admin']:
        ids[role]=str((await server.db.users.insert_one({'email':role+'@example.com','password':server.get_password_hash(PASS),'full_name':'Fictional '+role,'phone':'0000000000','role':role,'credits':5,'is_active':True,'created_at':now})).inserted_id)
    await server.db.provider_profiles.insert_one({'user_id':ids['provider'],'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
    partner=str((await server.db.users.insert_one({'email':'partner@example.com','password':server.get_password_hash(PASS),'full_name':'Fictional alternate provider','phone':'0000000000','role':'provider','credits':5,'is_active':True,'created_at':now})).inserted_id)
    await server.db.provider_profiles.insert_one({'user_id':partner,'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
    c=str((await server.db.categories.insert_one({'name':'Fictional repairs','description':'Synthetic fixture','icon':'wrench','created_at':now})).inserted_id)
    scope={'title':'Fictional pipe repair','description':'Synthetic fixture','category_id':c,'category_name':'Fictional repairs','price':599,'duration_minutes':60,'location':'Fictional area','created_at':now,'rating':0,'reviews_count':0,'is_active':True}
    await server.db.services.insert_one({'provider_id':ids['provider'],'provider_name':'Fictional provider',**scope})
    await server.db.services.insert_one({'provider_id':partner,'provider_name':'Fictional alternate provider',**scope})
    # Synthetic, confirmed cash job aged 31 days. No messaging or gateway.
    complete=datetime.now(timezone.utc)-timedelta(days=31)
    customer=ids['customer'];provider=ids['provider']
    service=str((await server.db.services.insert_one({'title':'Car wash','description':'Fictional fixture','category_id':c,'category_name':'Car & Bike Care','price':100,'duration_minutes':45,'location':'Fictional area','is_active':True,'provider_id':provider,'provider_name':'Fictional provider','created_at':now,'rating':0,'reviews_count':0})).inserted_id)
    await server.db.bookings.insert_one({'_id':ObjectId(),'customer_id':customer,'provider_id':provider,'service_id':service,'service_title':'Car wash','price':100,
        'customer_name':'Fictional customer','provider_name':'Fictional provider','scheduled_date':(complete-timedelta(minutes=45)).isoformat(),'tracking_reference':'EP-FICTIONAL-REMINDER',
        'created_at':(complete-timedelta(days=1)).isoformat(),'completed_at':complete.isoformat(),'status':'completed',
        'timeline':[{'status':'completed','at':complete.isoformat()}],
        'assignment_service_snapshot':{'title':'Car wash','category_name':'Car & Bike Care','category_id':c,'price':100},
        'payment_mode':'cash','payment_status':'cash_acknowledged','cash_expected_amount_paise':10000,
        'cash_provider_report':{'actor_id':provider,'amount_paise':10000,'at':(complete+timedelta(seconds=1)).isoformat()},
        'cash_customer_acknowledgement':{'actor_id':customer,'amount_paise':10000,'decision':'confirm','at':(complete+timedelta(seconds=2)).isoformat()}})
    await server.db.service_reminder_preferences.insert_one({'_id':service_reminders.preference_id(customer,'car_wash'),'user_id':customer,'category':'car_wash','enabled':True,'consented_at':(complete-timedelta(days=2)).isoformat()})
asyncio.run(seed())
uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
