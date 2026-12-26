"""Actual FastAPI entrypoint; fictional mock database only."""
from test_functional import qa, run, h

def test_auth_role_gate(qa,monkeypatch):
    monkeypatch.setenv("MATCHED_DISPATCH_QA","enabled")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("CASHFREE_MODE","sandbox")
    path="/api/dispatch/capability"
    assert qa.c.get(path).status_code==401
    assert qa.c.get(path,headers=h(qa.token("admin"))).status_code==403
    token=qa.token("provider")
    r=qa.c.get(path,headers=h(token))
    assert r.status_code==200 and r.json()=={"enabled":True,"environment":"qa"}
    assert r.headers["Cache-Control"]=="no-store"
    run(qa.db.provider_profiles.update_one({"user_id":str(qa.ids["provider"])},{"$set":{"status":"pending"}}))
    assert qa.c.get(path,headers=h(token)).status_code==403

def test_default_prod_preview_and_no_private_data(qa,monkeypatch):
    path="/api/dispatch/capability"
    token=qa.token("customer")
    monkeypatch.delenv("MATCHED_DISPATCH_QA",raising=False)
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    assert qa.c.get(path,headers=h(token)).json()=={"enabled":False}
    monkeypatch.setenv("MATCHED_DISPATCH_QA","enabled")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","production")
    assert qa.c.get(path,headers=h(token)).json()=={"enabled":False}
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("CASHFREE_MODE","production")
    assert qa.c.get(path,headers=h(token)).json()=={"enabled":False}
    monkeypatch.setenv("CASHFREE_MODE","sandbox")
    monkeypatch.delenv("ENDLESS_PATH_DEPLOYMENT",raising=False)
    assert qa.c.get(path,headers=h(token)).json()=={"enabled":False}
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    assert qa.c.get(path,headers=h(token)).json()=={"enabled":True,"environment":"qa"}

def test_capability_does_not_disclose_opt_in_or_availability(qa,monkeypatch):
    monkeypatch.setenv("MATCHED_DISPATCH_QA","enabled")
    monkeypatch.setenv("ENDLESS_PATH_DEPLOYMENT","preview")
    monkeypatch.setenv("CASHFREE_MODE","sandbox")
    path="/api/dispatch/capability"
    token=qa.token("provider")
    run(qa.db.provider_profiles.update_one({"user_id":str(qa.ids["provider"])},{"$set":{"accepting_requests":True,"dispatch_availability":[{"private":"fictional"}]}}))
    assert qa.c.get(path,headers=h(token)).json()=={"enabled":True,"environment":"qa"}
    run(qa.db.account_deletion_requests.insert_one({"_id":str(qa.ids["provider"]),"status":"requested"}))
    assert qa.c.get(path,headers=h(token)).status_code==403
