"""Local fictional cash-bookkeeping tests. No gateway calls, real cash or messages."""
import pytest
from bson import ObjectId
from test_functional import qa, run, h, login, PASS, LATER, NOW
import server
import cash_booking
import account_deletion

@pytest.fixture
def checks(qa):
    qa.headers={role:h(qa.token(role)) for role in ("customer","provider","admin")}
    return qa

def create(qa,method="cash",extra=None):
    payload={"service_id":str(qa.service),"scheduled_date":LATER,"notes":"Fictional cash QA","service_address":"Fictional address"}
    if method is not None:payload["payment_method"]=method
    payload.update(extra or {})
    return qa.c.post("/api/bookings",headers=qa.headers["customer"],json=payload)

def status(qa,b,new,actor="provider",extra=None):
    return qa.c.patch("/api/bookings/"+b["id"]+"/status",headers=qa.headers[actor],json={"status":new,**(extra or {})})

def finish(qa,b):
    assert status(qa,b,"accepted").status_code==200
    r=status(qa,b,"completed",extra={"payment_status":"paid","payment_mode":"cashfree_production"})
    assert r.status_code==200,r.text

def record(qa,b):
    return run(qa.db.bookings.find_one({"_id":ObjectId(b["id"])}))

def set_record(qa,b,fields):
    return run(qa.db.bookings.update_one({"_id":ObjectId(b["id"])},{"$set":fields}))

def call(qa,b,action,actor,amount=10000,decision=None,headers=None,extra=None):
    root="/api/admin/bookings/" if action=="reconcile" else "/api/bookings/"
    body={"amount_paise":amount}
    if decision is not None:body["decision"]=decision
    body.update(extra or {})
    return qa.c.patch(root+b["id"]+"/cash/"+action,headers=headers if headers is not None else qa.headers[actor],json=body)

def assert_cash(result,stage):
    assert result.status_code==200,result.text
    data=result.json()
    assert data["payment_mode"]=="cash" and data["payment_status"]==stage
    assert data["cash_expected_amount_paise"]==10000 and data["cash_verified"] is False and data["payout_created"] is False

def test_full_cash_flow_amount_credits_tracking_separation_and_no_revenue(checks):
    qa=checks
    r=create(qa,extra={"price":1,"cash_expected_amount_paise":1,"payment_status":"paid"})
    assert r.status_code==200,r.text
    b=r.json()
    assert b["payment_status"]=="cash_due" and b["payment_mode"]=="cash"
    assert b["price"]==100 and b["cash_expected_amount_paise"]==10000
    assert b["provider_id"]==str(qa.ids["provider"])
    assert qa.c.get("/api/auth/me",headers=qa.headers["customer"]).json()["credits"]==4
    assert call(qa,b,"report","provider").status_code==409
    finish(qa,b)
    assert record(qa,b)["payment_status"]=="cash_due"
    assert call(qa,b,"reconcile","admin").status_code==409
    assert call(qa,b,"acknowledge","customer",decision="confirm").status_code==409
    assert call(qa,b,"report","provider",amount=9900).status_code==409
    assert call(qa,b,"report","customer").status_code==403
    assert call(qa,b,"report","provider",headers={}).status_code in (401,403)
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    report1=record(qa,b)["cash_provider_report"]
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    assert record(qa,b)["cash_provider_report"]==report1
    assert call(qa,b,"acknowledge","provider",decision="confirm").status_code==403
    assert call(qa,b,"acknowledge","customer",amount=9999,decision="confirm").status_code==409
    assert "unresolved_cash_record" in run(account_deletion.blockers(qa.db,b["customer_id"]))
    assert_cash(call(qa,b,"acknowledge","customer",decision="confirm"),"cash_acknowledged")
    ack1=record(qa,b)["cash_customer_acknowledgement"]
    assert_cash(call(qa,b,"acknowledge","customer",decision="confirm"),"cash_acknowledged")
    assert record(qa,b)["cash_customer_acknowledgement"]==ack1
    assert call(qa,b,"acknowledge","customer",decision="dispute").status_code==409
    assert call(qa,b,"reconcile","customer").status_code==403
    assert_cash(call(qa,b,"reconcile","admin"),"cash_reconciled_record")
    audit=record(qa,b)["cash_admin_reconciliation"]
    assert_cash(call(qa,b,"reconcile","admin"),"cash_reconciled_record")
    assert record(qa,b)["cash_admin_reconciliation"]==audit
    row=record(qa,b)
    assert row["tracking_reference"]==b["tracking_reference"]
    assert row["price"]==b["price"] and row["provider_id"]==b["provider_id"]
    assert row["payment_status"]!="paid"
    assert "unresolved_cash_record" not in run(account_deletion.blockers(qa.db,b["customer_id"]))
    # Role-specific booking views do not expose internal actor/audit objects.
    for actor in ("customer","provider"):
        result=qa.c.get("/api/bookings/"+actor+"/me",headers=qa.headers[actor])
        current=next(x for x in result.json() if x["id"]==b["id"])
        assert current["payment_status"]=="cash_reconciled_record" and current["cash_expected_amount_paise"]==10000
        assert not {"cash_provider_report","cash_customer_acknowledgement","cash_admin_reconciliation"}.intersection(current)
    admin=qa.c.get("/api/admin/bookings",headers=qa.headers["admin"]).json()
    current=next(x for x in admin if x["id"]==b["id"])
    assert current["cash_expected_amount_paise"]==10000 and "cash_admin_reconciliation" not in current
    assert run(qa.db.payments.count_documents({}))==0
    assert run(qa.db.cashfree_orders.count_documents({}))==0
    assert run(qa.db.cashfree_live_orders.count_documents({}))==0
    stats=qa.c.get("/api/admin/stats",headers=qa.headers["admin"]).json()
    assert stats["total_revenue"]==0 and stats["production_gross_confirmed"]==0
    earnings=qa.c.get("/api/provider/earnings",headers=qa.headers["provider"]).json()
    assert earnings["total_earnings"]==0

def other_actor(qa,role):
    email=str(ObjectId())+"@example.com"
    user={"email":email,"password":server.get_password_hash(PASS),"full_name":"Other fictional "+role,
          "phone":"0000000000","role":role,"credits":5,"is_active":True,"created_at":NOW}
    run(qa.db.users.insert_one(user))
    return h(login(qa.c,email))

def test_other_role_matched_but_unassigned_actor_denied(checks):
    qa=checks;b=create(qa).json();finish(qa,b)
    assert call(qa,b,"report","provider",headers=other_actor(qa,"provider")).status_code==403
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    assert call(qa,b,"acknowledge","customer",decision="confirm",headers=other_actor(qa,"customer")).status_code==403
    assert record(qa,b)["payment_status"]=="cash_reported"

def test_disputed_cash_not_reconciled_or_refunded(checks):
    qa=checks;b=create(qa).json();finish(qa,b)
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    assert_cash(call(qa,b,"acknowledge","customer",decision="dispute"),"cash_disputed")
    assert_cash(call(qa,b,"acknowledge","customer",decision="dispute"),"cash_disputed")
    assert call(qa,b,"acknowledge","customer",decision="confirm").status_code==409
    assert call(qa,b,"reconcile","admin").status_code==409
    assert "unresolved_cash_record" in run(account_deletion.blockers(qa.db,b["provider_id"]))
    assert "cash_admin_reconciliation" not in record(qa,b)

def test_legacy_digital_and_linked_payment_cannot_convert(checks):
    qa=checks
    legacy=create(qa,None).json()
    finish(qa,legacy)
    assert record(qa,legacy)["payment_status"]=="unpaid" and record(qa,legacy).get("payment_mode") is None
    assert call(qa,legacy,"report","provider").status_code==409
    set_record(qa,legacy,{"payment_mode":"cashfree_production","payment_status":"paid","payment_order_id":"fake-payment"})
    assert call(qa,legacy,"report","provider").status_code==409
    assert record(qa,legacy)["payment_status"]=="paid"
    b=create(qa).json();finish(qa,b)
    for collection,field,value in (("payments","reference_id",b["id"]),("cashfree_orders","reference",ObjectId(b["id"])),("cashfree_live_orders","booking_id",b["id"])):
        ref=run(qa.db[collection].insert_one({field:value,"status":"created"})).inserted_id
        assert call(qa,b,"report","provider").status_code==409
        run(qa.db[collection].delete_one({"_id":ref}))
    set_record(qa,b,{"payment_order_id":"fake-link"})
    assert call(qa,b,"report","provider").status_code==409
    assert record(qa,b)["payment_status"]=="cash_due"

def test_cancelled_or_rejected_cash_not_due(checks):
    qa=checks
    for terminal,actor in (("rejected","provider"),("cancelled","customer")):
        b=create(qa).json()
        assert status(qa,b,terminal,actor).status_code==200
        assert record(qa,b)["payment_status"]=="cash_cancelled"
        assert call(qa,b,"report","provider").status_code==409
        assert "unresolved_cash_record" not in run(account_deletion.blockers(qa.db,b["customer_id"]))

def test_invalid_amount_and_method_before_credit_or_state_change(checks):
    qa=checks
    for price in [0,1.001,-1]:
        run(qa.db.services.update_one({"_id":qa.service},{"$set":{"price":price}}))
        assert create(qa).status_code==422
    assert qa.c.get("/api/auth/me",headers=qa.headers["customer"]).json()["credits"]==5
    run(qa.db.services.update_one({"_id":qa.service},{"$set":{"price":100}}))
    assert create(qa,"card").status_code==422 # Digital checkout remains separate.
    b=create(qa).json();finish(qa,b)
    for amount in [True,"10000",10000.0,0,-1]:
        assert call(qa,b,"report","provider",amount=amount).status_code==422
    assert call(qa,b,"report","provider",extra={"payment_status":"paid"}).status_code==422
    assert record(qa,b)["payment_status"]=="cash_due"

def test_report_compare_and_set_matching_retry_does_not_duplicate(checks,monkeypatch):
    qa=checks;b=create(qa).json();finish(qa,b)
    collection_type=type(qa.db.bookings);original=collection_type.update_one
    async def race(self,selector,update,*args,**kwargs):
        if update.get("$set",{}).get("payment_status")=="cash_reported":
            await original(self,selector,update,*args,**kwargs)
        return await original(self,selector,update,*args,**kwargs)
    monkeypatch.setattr(collection_type,"update_one",race)
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    event=record(qa,b)["cash_provider_report"]
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    assert record(qa,b)["cash_provider_report"]==event
    assert "cash_customer_acknowledgement" not in record(qa,b)

def test_existing_obligation_can_be_recorded_during_deletion_request(checks):
    qa=checks;b=create(qa).json();finish(qa,b)
    run(qa.db.account_deletion_requests.insert_one({"_id":b["customer_id"],"status":"requested"}))
    assert create(qa).status_code==409
    assert_cash(call(qa,b,"report","provider"),"cash_reported")
    assert_cash(call(qa,b,"acknowledge","customer",decision="confirm"),"cash_acknowledged")

def test_cash_booking_rejects_reassignment_consent_without_credit_loss(checks):
    qa=checks
    response=create(qa,extra={"allow_partner_reassignment":True})
    assert response.status_code==422,response.text
    assert qa.c.get("/api/auth/me",headers=qa.headers["customer"]).json()["credits"]==5
    b=create(qa).json()
    assert b["allow_partner_reassignment"] is False and b["payment_status"]=="cash_due"
    r=qa.c.get("/api/admin/bookings/"+b["id"]+"/assignment-options",headers=qa.headers["admin"])
    assert r.status_code==409
