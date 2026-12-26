"""No real identities, network calls or database writes by the diagnostic."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from test_functional import qa, run, server
import phone_binding_diagnostics as diagnostics
import phone_pilot
import otp_login

PHONE = "+919000008321"
EMAIL = "fictional-diagnostic@example.test"
TOKEN = "qa-only-token-must-never-appear"
SIGNING = "qa-only-secret-" * 3
GATE = "qa-only-review-gate-" * 3
SUFFIX = "8321"

@pytest.fixture
def config(monkeypatch,caplog):
    values={
      diagnostics.FLAG:"1",diagnostics.SUFFIX:SUFFIX,
      "STAGING_MODE":"1","ENDLESS_PATH_DEPLOYMENT":"preview",
      "OTP_PHONE_FIRST_PILOT":"0","OTP_DIRECT_PHONE_PILOT":"0",
      "OTP_STAGING_PILOT_EMAIL":EMAIL.upper(),"OTP_STAGING_ALLOWED_PHONE":PHONE,
      "OTP_MODE":"sms","OTP_SMS_PROVIDER":"messagecentral","MC_AUTH_TOKEN":TOKEN,
      "OTP_SIGNING_SECRET":SIGNING,"STAGING_ACCESS_PASSWORD":GATE,
    }
    for key,value in values.items():monkeypatch.setenv(key,value)
    caplog.set_level("INFO",logger=diagnostics.__name__)
    # Hard fail if diagnostic calls any OTP eligibility, send, or verification path.
    async def forbidden(*args,**kwargs):raise AssertionError("Unexpected provider/OTP call")
    for name in ("mc_call","mc_begin","mc_confirm","begin","deliver"):
        monkeypatch.setattr(otp_login,name,forbidden)
    monkeypatch.setattr(phone_pilot,"eligible_user",forbidden)
    users=SimpleNamespace(find_one=AsyncMock(return_value={"phone":"90000-08321"}))
    return SimpleNamespace(users=users)

def read(config,caplog):
    caplog.clear()
    assert run(diagnostics.run_on_startup(config)) is None
    lines=[r.getMessage() for r in caplog.records if r.name==diagnostics.__name__]
    assert len(lines)==1
    line=lines[0]
    assert line.startswith(diagnostics.LOG_PREFIX)
    for private in (PHONE,EMAIL,EMAIL.upper(),TOKEN,SIGNING,GATE,SUFFIX,"90000-08321","raw-exception-private"):
        assert private not in line
    obj=json.loads(line.removeprefix(diagnostics.LOG_PREFIX))
    assert all(type(v) is bool for k,v in obj.items() if k!="reason")
    return obj

def test_ready_while_pilot_off_and_read_projection(config,caplog):
    result=read(config,caplog)
    assert result["reason"]=="CONFIGURATION_MATCHES_NOT_DELIVERY_VERIFIED"
    assert result["pilot_closed"] and result["active_customer_found"] and result["customer_phone_matches"]
    assert result["phone_canonical"] and result["suffix_matches"]
    config.users.find_one.assert_awaited_once_with(
        {"email":EMAIL,"role":"customer","is_active":True},{"_id":0,"phone":1})
    assert not phone_pilot.enabled()

@pytest.mark.parametrize("key,value",[(diagnostics.FLAG,"0"),("STAGING_MODE","0"),("ENDLESS_PATH_DEPLOYMENT","production"),("ENDLESS_PATH_DEPLOYMENT","")])
def test_default_or_nonpreview_no_log_query(config,caplog,monkeypatch,key,value):
    monkeypatch.setenv(key,value)
    run(diagnostics.run_on_startup(config))
    config.users.find_one.assert_not_awaited()
    assert not [r for r in caplog.records if r.name==diagnostics.__name__]

@pytest.mark.parametrize("key",["OTP_PHONE_FIRST_PILOT","OTP_DIRECT_PHONE_PILOT"])
def test_open_pilot_does_not_query(config,caplog,monkeypatch,key):
    monkeypatch.setenv(key,"1")
    assert read(config,caplog)["reason"]=="PILOT_NOT_CLOSED"
    config.users.find_one.assert_not_awaited()

@pytest.mark.parametrize("value",["9000008321","+91 9000008321","invalid"])
def test_noncanonical_or_invalid_allowed_phone(config,caplog,monkeypatch,value):
    monkeypatch.setenv("OTP_STAGING_ALLOWED_PHONE",value)
    result=read(config,caplog)
    assert result["reason"]=="BINDING_CONFIGURATION_INVALID"
    assert not result["phone_canonical"]
    config.users.find_one.assert_not_awaited()

def test_email_missing(config,caplog,monkeypatch):
    monkeypatch.delenv("OTP_STAGING_PILOT_EMAIL")
    assert read(config,caplog)["reason"]=="BINDING_CONFIGURATION_INVALID"
    config.users.find_one.assert_not_awaited()

@pytest.mark.parametrize("value,reason",[
  ("0000","PERMITTED_PHONE_SUFFIX_MISMATCH"),
  ("bad","EXPECTED_SUFFIX_INVALID"),
  ("","CONFIGURATION_MATCHES_NOT_DELIVERY_VERIFIED"),
])
def test_suffix_optional_never_disclosed(config,caplog,monkeypatch,value,reason):
    monkeypatch.setenv(diagnostics.SUFFIX,value)
    result=read(config,caplog)
    assert result["reason"]==reason and result["customer_phone_matches"]
    assert not result["suffix_matches"]
    if value:assert value not in str(caplog.records[-1].getMessage())

def test_no_active_customer(config,caplog):
    config.users.find_one.return_value=None
    result=read(config,caplog)
    assert result["reason"]=="ACTIVE_CUSTOMER_NOT_FOUND"
    assert result["binding_read_completed"] and not result["active_customer_found"]

@pytest.mark.parametrize("returned",[{},{"phone":"9000000000"},{"phone":None}])
def test_row_exists_wrong_phone(config,caplog,returned):
    config.users.find_one.return_value=returned
    result=read(config,caplog)
    assert result["reason"]=="CUSTOMER_PHONE_MISMATCH"
    assert result["active_customer_found"] and not result["customer_phone_matches"]

@pytest.mark.parametrize("key,value,reason",[
  ("OTP_MODE","off","SMS_MODE_NOT_SELECTED"),
  ("OTP_MODE","email","SMS_MODE_NOT_SELECTED"),
  ("OTP_SMS_PROVIDER","2factor","MESSAGECENTRAL_CONFIGURATION_INCOMPLETE"),
  ("MC_AUTH_TOKEN","","MESSAGECENTRAL_CONFIGURATION_INCOMPLETE"),
  ("OTP_SIGNING_SECRET","short","SIGNING_OR_REVIEW_CONFIGURATION_INCOMPLETE"),
  ("STAGING_ACCESS_PASSWORD","short","SIGNING_OR_REVIEW_CONFIGURATION_INCOMPLETE")
])
def test_mode_and_credentials_while_closed(config,caplog,monkeypatch,key,value,reason):
    monkeypatch.setenv(key,value)
    result=read(config,caplog)
    assert result["reason"]==reason
    assert result["customer_phone_matches"]

def test_db_error_never_logged_or_raised(config,caplog):
    config.users.find_one.side_effect=RuntimeError("raw-exception-private "+PHONE+" "+EMAIL+" "+TOKEN)
    result=read(config,caplog)
    assert result["reason"]=="BINDING_READ_FAILED" and not result["binding_read_completed"]

def test_actual_startup_hook_closed_otp_and_no_record_mutation(qa,config,caplog,monkeypatch):
    # Ordinary startup has its original index setup; the diagnostic only reads.
    monkeypatch.setenv("OTP_MODE","off")
    monkeypatch.setenv("OTP_STAGING_PILOT_EMAIL","customer@example.com")
    monkeypatch.setenv("ADMIN_EMAIL","")
    monkeypatch.setenv("ADMIN_PASSWORD","")
    before=run(qa.db.users.find({}).to_list(10))
    run(qa.db.users.update_one({"_id":qa.ids["customer"]},{"$set":{"phone":PHONE}}))
    expected=run(qa.db.users.find({}).to_list(10))
    caplog.clear()
    run(server.startup_event())
    lines=[r.getMessage() for r in caplog.records if r.name==diagnostics.__name__]
    assert len(lines)==1
    result=json.loads(lines[0].removeprefix(diagnostics.LOG_PREFIX))
    assert result["reason"]=="SMS_MODE_NOT_SELECTED" and result["customer_phone_matches"]
    assert PHONE not in lines[0] and SUFFIX not in lines[0] and "customer@example.com" not in lines[0]
    assert run(qa.db.users.find({}).to_list(10))==expected
    assert len(before)==len(expected)
    assert run(qa.db.otp_challenges.count_documents({}))==0
    assert run(qa.db.otp_limits.count_documents({}))==0
    assert not phone_pilot.enabled()
    # There is no externally reachable diagnostic endpoint.
    assert not any("diagnostic" in getattr(route,"path","") for route in server.app.routes)
