"""Local-only QA, never uses any live database, payment account or credentials."""
import os,sys,secrets
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.environ.update(MONGO_URL="mongodb://127.0.0.1:27017",DB_NAME="endlesspath_local_demo",JWT_SECRET_KEY=secrets.token_hex(32),
    FRONTEND_BUILD_DIR=str(ROOT/"frontend"/"build"),CORS_ORIGINS="http://127.0.0.1:8765")
os.environ.pop("CASHFREE_SANDBOX_APP_ID",None)
os.environ.pop("CASHFREE_SANDBOX_SECRET",None)
os.environ.pop("RAZORPAY_KEY_ID",None)
os.environ.pop("RAZORPAY_KEY_SECRET",None)
# Environment-specific .env should not be present in this fictional QA package.
sys.path.insert(0,str(ROOT/"backend"))
import asyncio
from datetime import datetime,timezone
from mongomock_motor import AsyncMongoMockClient
import server,uvicorn
server.db=AsyncMongoMockClient().local_demo
server.razorpay_client=None
server.cashfree_sandbox.configured=lambda:False

# Optional fictional gateway for local browser QA, never included in the application runtime.
if os.getenv("QA_FAKE_CASHFREE") in ("paid","pending"):
    orders={}
    async def create_fake(payload,key):
        orders[payload["order_id"]]=dict(payload)
        return {"order_id":payload["order_id"],"payment_session_id":"fictional-"+payload["order_id"]}
    async def get_fake(order_id):
        order=orders[order_id]
        return {**order,"order_status":"PAID" if os.environ["QA_FAKE_CASHFREE"]=="paid" else "ACTIVE"}
    server.cashfree_sandbox.configured=lambda:True
    server.cashfree_sandbox.create_order=create_fake
    server.cashfree_sandbox.get_order=get_fake
async def setup():
    # Fictional provider, administrator and service listing. Customer signs up via browser.
    now=datetime.now(timezone.utc).isoformat()
    # QA passwords generated at runtime; sent only to test harness via local temp file.
    credentials={}
    for role in ["admin","provider"]:
        pw="Fictional-"+secrets.token_hex(8)
        credentials[role]={"email":role+"@example.com","password":pw}
        r=await server.db.users.insert_one({"email":credentials[role]["email"],"password":server.get_password_hash(pw),"role":role,"full_name":"Fictional "+role,"phone":"0000000000","credits":5,"is_active":True,"created_at":now})
        if role=="provider":
            provider=str(r.inserted_id)
            await server.db.provider_profiles.insert_one({"user_id":provider,"status":"approved","rating":0,"completed_jobs":0,"total_earnings":0})
    cat=await server.db.categories.insert_one({"name":"Fictional Vehicle Care","description":"Fictional test category","icon":"wrench","created_at":now})
    await server.db.services.insert_one({"provider_id":provider,"provider_name":"Fictional provider","category_id":str(cat.inserted_id),"category_name":"Fictional Vehicle Care","title":"Fictional Car Wash","description":"QA service only","price":599,"duration_minutes":60,"location":"Fictional test city","created_at":now,"rating":0,"reviews_count":0})
    return credentials
if __name__=="__main__":
    import json
    credentials=asyncio.run(setup())
    cred=ROOT/"qa-local-credentials.json"
    with open(cred,"w") as f:json.dump(credentials,f)
    os.chmod(cred,0o600)
    uvicorn.run(server.app,host="127.0.0.1",port=8765,log_level="warning")
