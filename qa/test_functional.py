"""Local, fictional-data QA. No remote service, live DB, or payment requests."""
import os, sys, asyncio, secrets
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

# Only loopback, randomly generated ephemeral credentials, mock DB.
os.environ["MONGO_URL"]="mongodb://127.0.0.1:27017"
os.environ["DB_NAME"]="endlesspath_qa"
os.environ["JWT_SECRET_KEY"]=secrets.token_hex(32)
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"backend"))
import server

PASS="LocalOnly-"+secrets.token_hex(8)
NOW=datetime.now(timezone.utc).isoformat()
LATER=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()

def run(coro):return asyncio.run(coro)
def h(token):return {"Authorization":"Bearer "+token}
def login(c,email):
 r=c.post("/api/auth/login",json={"email":email,"password":PASS})
 assert r.status_code==200,r.text
 return r.json()["access_token"]
def register_data(email,role):
 return {"email":email,"password":PASS,"full_name":"Fictional QA "+role,"phone":"0000000000","role":role,"service_category":"QA","experience_years":1}

@pytest.fixture
def qa(monkeypatch):
 db=AsyncMongoMockClient().qa
 monkeypatch.setattr(server,"db",db)
 fake=SimpleNamespace(order=SimpleNamespace(create=Mock(return_value={"id":"local-test-order","amount":9900,"currency":"INR"})),utility=SimpleNamespace(verify_payment_signature=Mock()))
 monkeypatch.setattr(server,"razorpay_client",fake)
 # Use seeded, deliberately fictional existing roles, not public repo credentials.
 ids={}
 for role in ["customer","provider","admin"]:
  doc={"email":role+"@example.com","password":server.get_password_hash(PASS),"full_name":"QA "+role,"phone":"0000000000","role":role,"credits":5,"is_active":True,"created_at":NOW}
  ids[role]=run(db.users.insert_one(doc)).inserted_id
 run(db.provider_profiles.insert_one({"user_id":str(ids["provider"]),"status":"approved","rating":0,"completed_jobs":0,"total_earnings":0}))
 category=run(db.categories.insert_one({"name":"QA category","description":"Fictional","icon":"wrench"})).inserted_id
 service=run(db.services.insert_one({"provider_id":str(ids["provider"]),"provider_name":"QA provider","title":"QA repair","description":"Fictional repair","category_id":str(category),"category_name":"QA category","price":100,"duration_minutes":60,"location":"QA city","created_at":NOW,"rating":0,"reviews_count":0})).inserted_id
 booking=run(db.bookings.insert_one({"customer_id":str(ids["customer"]),"customer_name":"QA customer","service_id":str(service),"service_title":"QA repair","provider_id":str(ids["provider"]),"provider_name":"QA provider","status":"completed","scheduled_date":LATER,"created_at":NOW,"completed_at":NOW})).inserted_id
 c=TestClient(server.app,raise_server_exceptions=False)
 return SimpleNamespace(c=c,db=db,ids=ids,category=category,service=service,booking=booking,token=lambda role:login(c,role+"@example.com"))

def test_health(qa):
 assert qa.c.get("/api/").json()["status"]=="running"
def test_categories(qa):
 r=qa.c.get("/api/categories");assert r.status_code==200 and r.json()[0]["service_count"]==1
def test_customer_registration(qa):
 r=qa.c.post("/api/auth/register",json=register_data("newcustomer@example.com","customer"));assert r.status_code==200 and r.json()["credits"]==5
def test_provider_registration(qa):
 r=qa.c.post("/api/auth/register",json=register_data("newprovider@example.com","provider"));assert r.status_code==200 and r.json()["provider_status"]=="pending"
def test_customer_login(qa):assert qa.token("customer")
def test_wrong_password(qa):
 r=qa.c.post("/api/auth/login",json={"email":"customer@example.com","password":"wrong-password"});assert r.status_code==401
def test_duplicate_registration(qa):
 r=qa.c.post("/api/auth/register",json=register_data("customer@example.com","customer"));assert r.status_code==400
def test_profile(qa):
 r=qa.c.get("/api/auth/me",headers=h(qa.token("customer")));assert r.status_code==200 and r.json()["role"]=="customer"
def test_services_list(qa):
 r=qa.c.get("/api/services",params={"search":"QA repair"});assert r.status_code==200 and len(r.json())==1
def test_service_create(qa):
 r=qa.c.post("/api/services",headers=h(qa.token("provider")),json={"title":"Local QA service","description":"Fictional service","category_id":str(qa.category),"price":50,"duration_minutes":30,"location":"QA city"});assert r.status_code==200 and r.json()["category_name"]=="QA category",r.text
def test_provider_services(qa):
 r=qa.c.get("/api/services/provider/me",headers=h(qa.token("provider")));assert r.status_code==200 and len(r.json())==1
def test_admin_provider_list(qa):
 r=qa.c.get("/api/admin/providers",headers=h(qa.token("admin")));assert r.status_code==200 and len(r.json())==1
def test_admin_stats(qa):
 r=qa.c.get("/api/admin/stats",headers=h(qa.token("admin")));assert r.status_code==200 and r.json()["total_users"]==3
def test_admin_user_list(qa):
 r=qa.c.get("/api/admin/users",headers=h(qa.token("admin")));assert r.status_code==200 and len(r.json())==3
def test_admin_provider_update(qa):
 r=qa.c.patch("/api/admin/providers/"+str(qa.ids["provider"])+"/status",params={"status":"approved"},headers=h(qa.token("admin")));assert r.status_code==200
def test_booking(qa):
 r=qa.c.post("/api/bookings",headers=h(qa.token("customer")),json={"service_id":str(qa.service),"scheduled_date":LATER,"notes":"QA only"});assert r.status_code==200
 r=qa.c.get("/api/auth/me",headers=h(qa.token("customer")));assert r.json()["credits"]==4
def test_invalid_service_no_credit_loss(qa):
 t=h(qa.token("customer"));r=qa.c.post("/api/bookings",headers=t,json={"service_id":str(ObjectId()),"scheduled_date":LATER});assert r.status_code==404
 r=qa.c.get("/api/auth/me",headers=t);assert r.json()["credits"]==5
def test_customer_bookings(qa):
 r=qa.c.get("/api/bookings/customer/me",headers=h(qa.token("customer")));assert r.status_code==200 and len(r.json())==1
def test_provider_bookings(qa):
 r=qa.c.get("/api/bookings/provider/me",headers=h(qa.token("provider")));assert r.status_code==200 and len(r.json())==1
def test_provider_complete(qa):
 run(qa.db.bookings.update_one({"_id":qa.booking},{"$set":{"status":"accepted"}}))
 r=qa.c.patch("/api/bookings/"+str(qa.booking)+"/status",headers=h(qa.token("provider")),json={"status":"completed"});assert r.status_code==200
def test_review(qa):
 r=qa.c.post("/api/reviews",headers=h(qa.token("customer")),json={"booking_id":str(qa.booking),"rating":5,"comment":"Fictional QA"});assert r.status_code==200,r.text
def test_provider_earnings(qa):
 r=qa.c.get("/api/provider/earnings",headers=h(qa.token("provider")));assert r.status_code==200 and r.json()["completed_jobs"]==1
def test_no_subscription(qa):
 r=qa.c.get("/api/subscriptions/me",headers=h(qa.token("customer")));assert r.status_code==200 and r.json() is None
def test_subscription_activation_mock(qa):
 # Legitimate mocked, successful payment record; no provider network requests.
 run(qa.db.payments.insert_one({"user_id":str(qa.ids["customer"]),"order_id":"local-order","payment_id":"fictional-test-payment","amount":9900,"currency":"INR","status":"success","purpose":"subscription"}))
 r=qa.c.post("/api/subscriptions",headers=h(qa.token("customer")),json={"plan_type":"monthly","amount":99,"payment_id":"fictional-test-payment"})
 assert r.status_code==200,r.text
def test_payment_verification_mock(qa):
 run(qa.db.payments.insert_one({"user_id":str(qa.ids["customer"]),"order_id":"local-test-order","amount":9900,"currency":"INR","status":"created","purpose":"subscription"}))
 r=qa.c.post("/api/payments/verify",headers=h(qa.token("customer")),json={"payment_id":"fictional-test-payment","order_id":"local-test-order","signature":"local-stub"})
 assert r.status_code==200,r.text

def test_payment_order_mock(qa):
    r=qa.c.post("/api/payments/create-order",headers=h(qa.token("customer")),json={"amount":9900,"currency":"INR","purpose":"subscription"})
    assert r.status_code==403
    assert server.razorpay_client.order.create.call_count==0
    assert qa.c.get("/api/subscriptions/me",headers=h(qa.token("customer"))).json() is None

def test_active_subscription_visible(qa):
    run(qa.db.subscriptions.insert_one({"user_id":str(qa.ids["customer"]),"plan_type":"monthly","amount":99,"start_date":NOW,"end_date":LATER,"is_active":True,"payment_id":"fictional-record"}))
    r=qa.c.get("/api/subscriptions/me",headers=h(qa.token("customer")))
    assert r.status_code==200 and r.json()["id"] and r.json()["plan_type"]=="monthly"

def test_expired_subscription_not_displayed(qa):
    run(qa.db.subscriptions.insert_one({"user_id":str(qa.ids["customer"]),"plan_type":"monthly","amount":99,"start_date":NOW,"end_date":(datetime.now(timezone.utc)-timedelta(days=1)).isoformat(),"is_active":True,"payment_id":"fictional-record"}))
    r=qa.c.get("/api/subscriptions/me",headers=h(qa.token("customer")))
    assert r.status_code==200 and r.json() is None

def test_configured_startup_categories(qa):
    run(server.startup_event())
    assert run(qa.db.categories.count_documents({}))==1
