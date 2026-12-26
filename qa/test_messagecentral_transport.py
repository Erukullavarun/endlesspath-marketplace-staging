"""Test official Message Central transport contract without real network requests."""
import httpx
import pytest
from test_functional import run
import otp_login

def test_mc_transport_contract(monkeypatch):
    seen=[]
    monkeypatch.setenv("MC_AUTH_TOKEN","fictional-token")
    async def handler(request):
        seen.append(request)
        assert request.url.host=="cpaas.messagecentral.com"
        assert request.headers["authToken"]=="fictional-token"
        if request.url.path.endswith("/send"):
            return httpx.Response(200,json={"responseCode":200,"data":{"verificationId":"9021","timeout":"60"}})
        return httpx.Response(200,json={"responseCode":200,"data":{"verificationId":"9021","verificationStatus":"VERIFICATION_COMPLETED"}})
    actual=httpx.AsyncClient
    def mock_client(**kwargs):
        return actual(transport=httpx.MockTransport(handler),**kwargs)
    monkeypatch.setattr(otp_login.httpx,"AsyncClient",mock_client)
    assert run(otp_login.mc_begin("+919000000000"))==("9021",60)
    assert run(otp_login.mc_confirm({"provider_id":"9021"},"123456")) is True
    assert seen[0].method=="POST" and seen[0].url.params["otpLength"]=="6"
    assert seen[1].method=="GET" and seen[1].url.params["verificationId"]=="9021"

def test_mc_missing_token_fails_without_network(monkeypatch):
    monkeypatch.delenv("MC_AUTH_TOKEN",raising=False)
    with pytest.raises(otp_login.HTTPException) as exc:
        run(otp_login.mc_begin("+919000000000"))
    assert exc.value.status_code==503
