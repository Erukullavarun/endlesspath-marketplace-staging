"""Private loopback only. Synthetic accounts and in-memory mock DB; no external providers."""
import os, sys, asyncio, secrets
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parents[1]
os.environ.update(MONGO_URL='mongodb://127.0.0.1:27017', DB_NAME='fictional_qa', JWT_SECRET_KEY=secrets.token_hex(32), OTP_MODE='off', STAGING_MODE='1', STAGING_ACCESS_PASSWORD='Fictional-local-login-only-review-key-not-real', CASHFREE_MODE='sandbox', ENDLESS_PATH_DEPLOYMENT='preview', FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
# Explicit opt-in only for this loopback fixture server. Default off elsewhere.
if "--gps" in sys.argv:os.environ["FOREGROUND_GPS_ENABLED"]="1"
else:os.environ.pop("FOREGROUND_GPS_ENABLED",None)
sys.path.insert(0,str(ROOT/'backend'))
import server
import membership
os.environ['COUPON_QUOTE_QA_ENABLED']='1'
os.environ['ENDLESSPATH_MEMBERSHIP_QA_FIXTURES_ENABLED']='1'
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient().qa
PASS='Fictional-Loopback-Only!'
async def seed():
    now=datetime.now(timezone.utc).isoformat()
    ids={}
    for role in ['customer','provider','admin']:
        ids[role]=str((await server.db.users.insert_one({'email':role+'@example.com','password':server.get_password_hash(PASS),'full_name':'Fictional '+role,'phone':'0000000000','role':role,'credits':5,'is_active':True,'created_at':now})).inserted_id)
    # Valid, synthetic six-month membership. No simulated or real payment.
    stamp=datetime.now(timezone.utc)
    await server.db.subscriptions.insert_one({'user_id':ids['customer'],'plan_type':'advance','amount':299.0,
       'start_date':stamp.isoformat(),'end_date':membership.six_months_after(stamp).isoformat(),
       'is_active':True,'membership_origin':'fictional_qa_fixture','payment_id':'fictional-membership-browser-coupon'})
    await server.db.users.insert_one({'email':'basic@example.com','password':server.get_password_hash(PASS),'full_name':'Fictional basic customer','phone':'0000000000','role':'customer','credits':5,'is_active':True,'created_at':now})
    await server.db.provider_profiles.insert_one({'user_id':ids['provider'],'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
    partner=str((await server.db.users.insert_one({'email':'partner@example.com','password':server.get_password_hash(PASS),'full_name':'Fictional alternate provider','phone':'0000000000','role':'provider','credits':5,'is_active':True,'created_at':now})).inserted_id)
    await server.db.provider_profiles.insert_one({'user_id':partner,'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
    c=str((await server.db.categories.insert_one({'name':'Fictional repairs','description':'Synthetic fixture','icon':'wrench','created_at':now})).inserted_id)
    scope={'title':'Fictional pipe repair','description':'Synthetic fixture','category_id':c,'category_name':'Fictional repairs','price':599,'duration_minutes':60,'location':'Fictional area','created_at':now,'rating':0,'reviews_count':0,'is_active':True}
    await server.db.services.insert_one({'provider_id':ids['provider'],'provider_name':'Fictional provider',**scope})
    await server.db.services.insert_one({'provider_id':partner,'provider_name':'Fictional alternate provider',**scope})
asyncio.run(seed())
uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
