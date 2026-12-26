"""Loopback-only synthetic sandbox fixture. Never imported by the real app."""
import os,sys,asyncio,secrets
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
for key in list(os.environ):
    if key.startswith(("CASHFREE_","RAZORPAY_","MESSAGECENTRAL_")):os.environ.pop(key,None)
os.environ.update(MONGO_URL='mongodb://127.0.0.1:27017', DB_NAME='fictional_cashfree_qa', JWT_SECRET_KEY=secrets.token_hex(32), OTP_MODE='off', STAGING_MODE='1', STAGING_ACCESS_PASSWORD='Fictional-local-login-only-review-key-not-real', CASHFREE_MODE='sandbox', ENDLESS_PATH_DEPLOYMENT='preview', FRONTEND_BUILD_DIR=str(ROOT/'frontend/build'))
sys.path.insert(0,str(ROOT/'backend'))
import server
from mongomock_motor import AsyncMongoMockClient
import uvicorn
server.db=AsyncMongoMockClient().qa
PASS='Fictional-Loopback-Only!'
orders={}
server.cashfree_sandbox.configured=lambda:True
async def fake_create(payload,key):
    assert payload["order_currency"]=="INR" and payload["order_amount"]==1.0
    oid=payload["order_id"]
    assert oid.startswith("ep_")
    record=await server.db.cashfree_orders.find_one({"_id":oid})
    assert record and record["amount_paise"]==100
    title=record["booking"]["service_title"]
    state=("PAID" if "success" in title or "review" in title else "ACTIVE")
    amount=2.0 if "review" in title else 1.0
    orders.setdefault(oid,{"order_id":oid,"order_currency":"INR","order_amount":amount,"order_status":state})
    return {"order_id":oid,"payment_session_id":"fictional-"+oid}
async def fake_get(oid):
    assert oid in orders,oid
    return orders[oid].copy()
server.cashfree_sandbox.create_order=fake_create
server.cashfree_sandbox.get_order=fake_get
async def seed():
    stamp=datetime.now(timezone.utc).isoformat()
    ids={}
    for role in ['customer','provider','admin']:
        ids[role]=str((await server.db.users.insert_one({'email':role+'@example.com','password':server.get_password_hash(PASS),'full_name':'Fictional '+role,'phone':'0000000000','role':role,'credits':5,'is_active':True,'created_at':stamp})).inserted_id)
    await server.db.provider_profiles.insert_one({'user_id':ids['provider'],'status':'approved','rating':0,'completed_jobs':0,'total_earnings':0})
    cat=str((await server.db.categories.insert_one({'name':'Fictional QA services','description':'Synthetic fixtures only','icon':'wrench','created_at':stamp})).inserted_id)
    for name,price in [('Fictional ₹1 success',1),('Fictional ₹1 pending',1),('Fictional ₹1 review',1),('Fictional invalid price',0.99)]:
        await server.db.services.insert_one({'title':name,'description':'Synthetic fixture','category_id':cat,'category_name':'Fictional QA services','price':price,'duration_minutes':60,'location':'Fictional area','created_at':stamp,'rating':0,'reviews_count':0,'is_active':True,'provider_id':ids['provider'],'provider_name':'Fictional provider'})
asyncio.run(seed())
uvicorn.run(server.app,host='127.0.0.1',port=int(sys.argv[1]),log_level='warning')
