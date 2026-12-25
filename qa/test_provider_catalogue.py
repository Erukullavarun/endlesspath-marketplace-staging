"""Provider listing management regression tests, fictional local database only."""
from test_functional import qa,run,h,LATER
from test_marketplace import gateway
from uuid import uuid4

def payload(q,price=599):
    return {"title":"Fictional Updated Service","description":"local QA","category_id":str(q.category),"price":price,"duration_minutes":60,"location":"Fictional City"}

def test_provider_edit_visible_to_customer(qa):
    r=qa.c.put("/api/services/"+str(qa.service),headers=h(qa.token("provider")),json=payload(qa))
    assert r.status_code==200 and r.json()["price"]==599
    assert qa.c.get("/api/services").json()[0]["price"]==599

def test_pause_and_publish_listing(qa):
    p=h(qa.token("provider"));url="/api/services/"+str(qa.service)+"/visibility"
    assert qa.c.patch(url,headers=p,json={"is_active":False}).status_code==200
    assert qa.c.get("/api/services").json()==[]
    assert qa.c.get("/api/categories").json()[0]["service_count"]==0
    assert qa.c.get("/api/services/provider/me",headers=p).json()[0]["is_active"] is False
    assert qa.c.patch(url,headers=p,json={"is_active":True}).status_code==200
    assert len(qa.c.get("/api/services").json())==1

def test_paused_listing_no_new_unpaid_booking(qa):
    url="/api/services/"+str(qa.service)+"/visibility"
    qa.c.patch(url,headers=h(qa.token("provider")),json={"is_active":False})
    r=qa.c.post("/api/bookings",headers=h(qa.token("customer")),json={"service_id":str(qa.service),"scheduled_date":LATER})
    assert r.status_code==404

def test_paused_listing_no_new_checkout(qa,gateway):
    url="/api/services/"+str(qa.service)+"/visibility"
    qa.c.patch(url,headers=h(qa.token("provider")),json={"is_active":False})
    r=qa.c.post("/api/cashfree/checkout",headers=h(qa.token("customer")),json={"request_id":str(uuid4()),"kind":"booking","service_id":str(qa.service),"scheduled_date":LATER})
    assert r.status_code==404 and gateway[0].await_count==0

def test_blocked_provider_listings_not_advertised(qa):
    run(qa.db.provider_profiles.update_one({"user_id":str(qa.ids["provider"])},{"$set":{"status":"blocked"}}))
    assert qa.c.get("/api/services").json()==[]
    assert qa.c.get("/api/categories").json()[0]["service_count"]==0

def test_existing_booking_retains_original_snapshot(qa):
    booking=qa.c.post("/api/bookings",headers=h(qa.token("customer")),json={"service_id":str(qa.service),"scheduled_date":LATER}).json()
    assert booking["price"]==100
    r=qa.c.put("/api/services/"+str(qa.service),headers=h(qa.token("provider")),json=payload(qa,599))
    assert r.status_code==200
    saved=next(b for b in qa.c.get("/api/bookings/customer/me",headers=h(qa.token("customer"))).json() if b["id"]==booking["id"])
    assert saved["price"]==100 and saved["service_title"]=="QA repair"
