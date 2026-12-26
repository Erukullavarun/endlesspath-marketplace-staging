"""Actual middleware + combined API route checks, isolated and mocked only."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_functional import qa, h, PASS, server
from test_account_deletion import URL, CONFIRM
from test_cashfree_live_candidate import prod, order_payload, ORIGIN
from staging_gate import install_staging_gate

REVIEW_PASSWORD='Synthetic-local-review-password-2026-not-real'


def stage_client(monkeypatch):
    monkeypatch.setenv('STAGING_MODE','1')
    monkeypatch.setenv('STAGING_ACCESS_PASSWORD',REVIEW_PASSWORD)
    app=FastAPI();app.include_router(server.api_router)
    install_staging_gate(app)
    return TestClient(app,base_url='https://testserver',raise_server_exceptions=False)


def test_review_gate_and_account_auth_are_separate_with_callback_scoped_exception(qa,monkeypatch):
    token=qa.token('customer')
    monkeypatch.setenv('CASHFREE_MODE','sandbox')
    monkeypatch.setenv('ENDLESS_PATH_DEPLOYMENT','preview')
    monkeypatch.setattr(server.cashfree_sandbox,'configured',lambda:False)
    c=stage_client(monkeypatch)
    denied=c.get(URL,headers=h(token))
    assert denied.status_code==401 and denied.json()['detail']=='Private review access required'
    assert c.post(URL,headers=h(token),json={'password':PASS,'confirmation':CONFIRM}).status_code==401
    # The exact sandbox callback route passes review middleware, but still cannot
    # process an unconfigured/unsigned fake event. Live callback is not exempt.
    assert c.post('/api/cashfree/webhook',content=b'{}').status_code==503
    assert c.post('/api/cashfree/live/webhook',content=b'{}').status_code==401
    r=c.post('/__review',data={'code':REVIEW_PASSWORD},follow_redirects=False)
    assert r.status_code==303 and 'ep_review=' in r.headers['set-cookie']
    assert c.get(URL).status_code==401
    state=c.get(URL,headers=h(token));assert state.status_code==200
    assert state.headers['x-robots-tag']=='noindex,nofollow' and state.headers['cache-control']=='no-store'
    submitted=c.post(URL,headers=h(token),json={'password':PASS,'confirmation':CONFIRM})
    assert submitted.status_code==202 and submitted.json()['deletion_completed'] is False


def test_staging_still_cannot_enable_live_even_with_fictional_full_config(prod,monkeypatch):
    token=prod.token('customer')
    c=stage_client(monkeypatch)
    assert c.post('/api/cashfree/live/webhook',content=b'{}').status_code==401
    assert c.post('/__review',data={'code':REVIEW_PASSWORD},follow_redirects=False).status_code==303
    cfg=c.get('/api/cashfree/config');assert cfg.status_code==200 and cfg.json()['mode']=='disabled'
    assert c.post('/api/cashfree/checkout',headers={**h(token),'Origin':ORIGIN},json=order_payload(prod)).status_code==503
    assert c.post('/api/cashfree/live/webhook',content=b'{}').status_code==503
    assert prod.create_mock.await_count==0 and prod.get_mock.await_count==0
