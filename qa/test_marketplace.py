"""End-to-end functional API cases; all data fictional, database/gateway mocked."""
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from unittest.mock import AsyncMock
import pytest
import test_functional as base
from test_functional import qa
import server

def headers(q,role):return base.h(q.token(role))
def booking(q):
    r=q.c.post("/api/bookings",headers=headers(q,"customer"),json={"service_id":str(q.service),"scheduled_date":base.LATER,"service_address":"Fictional Test Street"})
    assert r.status_code==200,r.text
    return r.json()
def status(q,b,value):
    r=q.c.patch("/api/bookings/"+b["id"]+"/status",headers=headers(q,"provider"),json={"status":value})
    assert r.status_code==200,r.text
def get(q,b,role="customer"):
    return next(v for v in q.c.get("/api/bookings/"+role+"/me",headers=headers(q,role)).json() if v["id"]==b["id"])

def test_no_payment_enquiry_visible_customer_provider_admin(qa):
    b=booking(qa)
    assert b["payment_status"]=="unpaid" and b["tracking_reference"].startswith("EP-")
    assert get(qa,b)["status"]=="pending" and get(qa,b,"provider")["service_address"]=="Fictional Test Street"
    a=qa.c.get("/api/admin/bookings",headers=headers(qa,"admin")).json()
    assert any(x["id"]==b["id"] and x["payment_status"]=="unpaid" for x in a)

def test_tracking_full_timeline(qa):
    b=booking(qa)
    for value in ["accepted","on_the_way","in_progress","completed"]:status(qa,b,value)
    c=get(qa,b)
    assert c["status"]=="completed"
    assert [x["status"] for x in c["timeline"]]==["pending","accepted","on_the_way","in_progress","completed"]

def test_provider_shares_then_stops_approximate_location(qa):
    b=booking(qa);status(qa,b,"accepted");status(qa,b,"on_the_way")
    url="/api/bookings/"+b["id"]+"/location"
    r=qa.c.put(url,headers=headers(qa,"provider"),json={"latitude":0.123456,"longitude":0.654321,"consent":True})
    assert r.status_code==200
    assert get(qa,b)["provider_location"]["latitude"]==0.123
    assert qa.c.delete(url,headers=headers(qa,"provider")).status_code==200
    assert get(qa,b)["provider_location"] is None

def test_location_cleared_on_completion(qa):
    b=booking(qa);status(qa,b,"accepted");status(qa,b,"on_the_way")
    qa.c.put("/api/bookings/"+b["id"]+"/location",headers=headers(qa,"provider"),json={"latitude":0.123,"longitude":0.654,"consent":True})
    status(qa,b,"in_progress");status(qa,b,"completed")
    assert get(qa,b)["provider_location"] is None

def test_expired_location_not_displayed(qa):
    b=booking(qa);status(qa,b,"accepted");status(qa,b,"on_the_way")
    from bson import ObjectId
    base.run(qa.db.bookings.update_one({"_id":ObjectId(b["id"])},{"$set":{"provider_location":{"latitude":0.123,"longitude":0.654,"updated_at":(datetime.now(timezone.utc)-timedelta(minutes=16)).isoformat()}}}))
    assert get(qa,b)["provider_location"] is None

def test_admin_category_create(qa):
    r=qa.c.post("/api/categories",headers=headers(qa,"admin"),json={"name":"Fictional Car Wash","description":"QA only"})
    assert r.status_code==200
    assert any(c["name"]=="Fictional Car Wash" for c in qa.c.get("/api/categories").json())

@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.setattr(server.cashfree_sandbox,"configured",lambda:True)
    create=AsyncMock(side_effect=lambda payload,key:{"order_id":payload["order_id"],"payment_session_id":"fictional-session"})
    get_order=AsyncMock()
    monkeypatch.setattr(server.cashfree_sandbox,"create_order",create)
    monkeypatch.setattr(server.cashfree_sandbox,"get_order",get_order)
    return create,get_order

def start(q,kind="booking",plan="monthly"):
    data={"request_id":str(uuid4()),"kind":kind}
    data.update({"service_id":str(q.service),"scheduled_date":base.LATER} if kind=="booking" else {"plan":plan})
    r=q.c.post("/api/cashfree/checkout",headers=headers(q,"customer"),json=data)
    assert r.status_code==200,r.text
    return r.json()
def confirm(q,o):return q.c.post("/api/cashfree/checkout/"+o["order_id"]+"/confirm",headers=headers(q,"customer"))

def test_cashfree_price_and_pending(qa,gateway):
    o=start(qa)
    assert gateway[0].call_args.args[0]["order_amount"]==100
    gateway[1].return_value={"order_id":o["order_id"],"order_status":"ACTIVE"}
    assert confirm(qa,o).json()["status"]=="pending"
    assert base.run(qa.db.bookings.count_documents({}))==1

def test_cashfree_paid_booking_once(qa,gateway):
    o=start(qa)
    gateway[1].return_value={"order_id":o["order_id"],"order_amount":100,"order_currency":"INR","order_status":"PAID"}
    a=confirm(qa,o).json();assert a["status"]=="paid" and a==confirm(qa,o).json()
    assert get(qa,{"id":a["reference_id"]})["payment_status"]=="paid"
    assert base.run(qa.db.bookings.count_documents({}))==2

@pytest.mark.parametrize("plan,amount",[("advance",299),("elite",599)])
def test_cashfree_subscription(qa,gateway,monkeypatch,plan,amount):
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("ENDLESSPATH_MEMBERSHIP_SANDBOX_ENABLED","1")
    o=start(qa,"subscription",plan)
    assert gateway[0].call_args.args[0]["order_amount"]==amount
    gateway[1].return_value={"order_id":o["order_id"],"order_amount":amount,"order_currency":"INR","order_status":"PAID"}
    assert confirm(qa,o).json()["status"]=="paid"
    assert qa.c.get("/api/memberships",headers=headers(qa,"customer")).json()["current_plan"]==plan

def test_cashfree_pending_resume(qa,gateway):
    o=start(qa);h=headers(qa,"customer")
    gateway[1].return_value={"order_id":o["order_id"],"order_status":"ACTIVE"}
    assert qa.c.get("/api/cashfree/checkouts",headers=h).json()[0]["order_id"]==o["order_id"]
    assert qa.c.post("/api/cashfree/checkout/"+o["order_id"]+"/resume",headers=h).json()==o
    assert gateway[0].await_count==1

def test_cashfree_disabled(qa,monkeypatch):
    monkeypatch.setattr(server.cashfree_sandbox,"configured",lambda:False)
    r=qa.c.post("/api/cashfree/checkout",headers=headers(qa,"customer"),json={"request_id":str(uuid4()),"kind":"subscription","plan":"monthly"})
    assert r.status_code==503
