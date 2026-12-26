"""Synthetic booking/commission contract tests; no payouts, gateways or real accounts."""
import pytest
from bson import ObjectId
from test_functional import qa, run, h, LATER, login, PASS
from test_cash_booking import checks, create as cash_create, finish, call, record
from test_booking_assignment import setup_partner,create as assignment_create,action,provider_rows
from test_marketplace import gateway,start,confirm,headers
from test_cashfree_live_candidate import prod,start as live_start,confirm as live_confirm,remote,signed,post_hook,headers as live_headers
from test_dispatch import f,create as dispatch_create,action as dispatch_action
import booking_dispatch as dispatch
import commission

@pytest.mark.parametrize('amount,platform,partner',[(0,0,0),(1,0,1),(5,1,4),(15,2,13),(100,10,90),(59900,5990,53910),(1000000000,100000000,900000000)])
def test_exact_paise_rounding(amount,platform,partner):
    v=commission.calculate(amount);assert v['platform_paise']==platform and v['partner_paise']==partner and v['platform_paise']+v['partner_paise']==amount

@pytest.mark.parametrize('bad',[None,True,-1,float('nan'),float('inf'),0.001,1.001,1000000000])
def test_invalid_price_never_projects(bad):
    assert commission.price_paise(bad) is None


def row(q,bid,role):
    url='/api/admin/bookings' if role=='admin' else '/api/bookings/'+role+'/me'
    r=q.c.get(url,headers=h(q.token(role)));assert r.status_code==200,r.text
    return next(x for x in r.json() if x['id']==bid)

def totals(q,role='admin'):
    url='/api/admin/stats' if role=='admin' else '/api/provider/earnings'
    r=q.c.get(url,headers=h(q.token(role)));assert r.status_code==200,r.text
    return r.json()['commission_projection']

def test_feature_off_historical_no_backfill(qa,monkeypatch):
    monkeypatch.delenv('COMMISSION_PROJECTION_ENABLED',raising=False)
    b=assignment_create(qa,False);assert record(qa,b).get('commission_snapshot') is None
    assert totals(qa) is None and row(qa,b['id'],'provider')['commission_breakdown'] is None


def test_server_quote_customer_total_and_partner_admin_views(qa,monkeypatch):
    monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1')
    run(qa.db.services.update_one({'_id':qa.service},{'$set':{'price':599}}))
    b=assignment_create(qa,True,extra={'price':1,'commission_snapshot':{'amount_paise':1,'partner_paise':1}})
    assert b['price']==599 and b['commission_breakdown'] is None
    assert row(qa,b['id'],'customer')['commission_breakdown'] is None
    assert row(qa,str(qa.booking),'provider')['commission_breakdown'] is None
    v=row(qa,b['id'],'provider')['commission_breakdown'];assert v['platform_paise']==5990 and v['partner_paise']==53910
    assert v['state']=='unconfirmed_projection' and not v['payout_created'] and not v['settlement_verified']
    assert row(qa,b['id'],'admin')['commission_breakdown']==v
    run(qa.db.services.update_one({'_id':qa.service},{'$set':{'price':999}}))
    assert row(qa,b['id'],'provider')['commission_breakdown']==v
    group=totals(qa)['groups']['unconfirmed_projection'];assert group=={'count':1,'amount_paise':59900,'platform_paise':5990,'partner_paise':53910}
    assert totals(qa,'provider')['groups']['unconfirmed_projection']==group
    assert qa.c.get('/api/admin/stats',headers=h(qa.token('customer'))).status_code==403
    assert qa.c.get('/api/provider/earnings',headers=h(qa.token('customer'))).status_code==403


def test_manual_cash_and_retry_remain_unverified(checks,monkeypatch):
    q=checks;monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1')
    b=cash_create(q).json();assert b['cash_expected_amount_paise']==10000 and b['price']==100
    finish(q,b);assert row(q,b['id'],'provider')['commission_breakdown']['state']=='unconfirmed_projection'
    assert call(q,b,'report','provider').status_code==200
    assert call(q,b,'report','provider').status_code==200
    assert call(q,b,'acknowledge','customer',decision='confirm').status_code==200
    assert call(q,b,'reconcile','admin').status_code==200
    v=row(q,b['id'],'provider')['commission_breakdown'];assert v['state']=='manual_cash_projection' and not v['settlement_verified']
    assert totals(q)['groups']['manual_cash_projection']=={'count':1,'amount_paise':10000,'platform_paise':1000,'partner_paise':9000}
    stats=q.c.get('/api/admin/stats',headers=q.headers['admin']).json();assert stats['total_revenue']==0 and stats['production_gross_confirmed']==0


def test_cancelled_disputed_and_tampered_record_excluded(checks,monkeypatch):
    q=checks;monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1')
    rejected=assignment_create(q,False)
    assert q.c.patch('/api/bookings/'+rejected['id']+'/status',headers=q.headers['provider'],json={'status':'rejected'}).status_code==200
    b=cash_create(q).json();finish(q,b);assert call(q,b,'report','provider').status_code==200
    assert call(q,b,'acknowledge','customer',decision='dispute').status_code==200
    assert row(q,b['id'],'provider')['commission_breakdown']['state']=='excluded_review'
    assert row(q,rejected['id'],'provider')['commission_breakdown']['state']=='excluded'
    projection=totals(q);assert projection['excluded_count']==2 and sum(g['count'] for g in projection['groups'].values())==0
    run(q.db.bookings.update_one({'_id':ObjectId(b['id'])},{'$set':{'commission_snapshot.platform_paise':999999}}))
    assert row(q,b['id'],'provider')['commission_breakdown'] is None and totals(q)['excluded_count']==2


def test_reassignment_keeps_snapshot_and_only_current_partner(qa,monkeypatch):
    monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1');b=assignment_create(qa)
    partner,target,email=setup_partner(qa);before=record(qa,b)['commission_snapshot']
    assert action(qa,b,target).status_code==200
    assert record(qa,b)['commission_snapshot']==before
    assert all(x['id']!=b['id'] for x in provider_rows(qa,qa.token('provider')))
    current=next(x for x in provider_rows(qa,login(qa.c,email)) if x['id']==b['id'])
    assert current['commission_breakdown']['partner_paise']==9000
    assert totals(qa,'provider')['groups']['unconfirmed_projection']['count']==0
    assert totals(qa)['groups']['unconfirmed_projection']['count']==1


def test_matched_offer_retry_winner_only(f,monkeypatch):
    monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1');b=dispatch_create(f);same=dispatch_create(f)
    db=f[0];assert b['_id']==same['_id'] and b['commission_snapshot']==same['commission_snapshot']
    assert commission.breakdown(b)['state']=='excluded';assert run(commission.summary(db))['excluded_count']==1
    offer=b['dispatch_offers'][0];run(dispatch.accept(db,offer['provider_id'],b['_id'],offer['offer_id'],dispatch_action()))
    assigned=run(db.bookings.find_one({'_id':b['_id']}));assert assigned['commission_snapshot']==b['commission_snapshot']
    assert run(commission.summary(db,offer['provider_id']))['groups']['unconfirmed_projection']['count']==1
    for other in b['dispatch_offers'][1:]:assert run(commission.summary(db,other['provider_id']))['groups']['unconfirmed_projection']['count']==0


def test_sandbox_checkout_pending_duplicate_and_price_preserved(qa,gateway,monkeypatch):
    monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1');run(qa.db.services.update_one({'_id':qa.service},{'$set':{'price':1}}))
    o=start(qa);key=o['order_id'];gateway[1].return_value={'order_id':key,'order_status':'ACTIVE'}
    assert confirm(qa,o).json()['status']=='pending';assert totals(qa)['groups']['sandbox_projection']['count']==0
    run(qa.db.services.update_one({'_id':qa.service},{'$set':{'price':499}}))
    gateway[1].return_value={'order_id':key,'order_status':'PAID','order_amount':1,'order_currency':'INR'}
    result=confirm(qa,o).json();assert result['status']=='paid' and confirm(qa,o).json()==result
    v=row(qa,result['reference_id'],'provider')['commission_breakdown'];assert v['state']=='sandbox_projection' and v['platform_paise']==10 and v['partner_paise']==90
    assert totals(qa)['groups']['sandbox_projection']['count']==1 and totals(qa)['groups']['gateway_confirmed_projection']['count']==0


def test_production_mock_success_mismatch_and_duplicate_no_settlement(prod,monkeypatch):
    monkeypatch.setenv('COMMISSION_PROJECTION_ENABLED','1');key=live_start(prod)['order_id'];prod.get_mock.return_value=remote(key)
    result=live_confirm(prod,key).json();assert result['status']=='paid'
    raw,headers_=signed(key);assert post_hook(prod,raw,headers_).json()['status']=='paid'
    v=row(prod,result['reference_id'],'provider')['commission_breakdown'];assert v['state']=='gateway_confirmed_projection' and v['partner_paise']==9000 and not v['payout_created']
    assert totals(prod)['groups']['gateway_confirmed_projection']['count']==1
    bad=live_start(prod)['order_id'];prod.get_mock.return_value=remote(bad,amount=99)
    assert live_confirm(prod,bad).status_code==409
    assert run(prod.db.bookings.count_documents({'payment_order_id':bad}))==0
    assert totals(prod)['groups']['gateway_confirmed_projection']['count']==1
