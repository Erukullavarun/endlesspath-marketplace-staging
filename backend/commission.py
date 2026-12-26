"""Optional commission projections, not a payout ledger or payment authority.

Enabled only explicitly for new server-priced bookings. Historical records are
never backfilled. Prices use exact integer paise; 10% rounds half up, then the
partner receives the residual 90% nominal share (no fractional paise lost).
Gateway fees, taxes, rewards, transfers and actual settlement are not included.
"""
import os
import re
from decimal import Decimal, DecimalException

RATE_BPS = 1000
MAX_PAISE = 1_000_000_000
ACTIVE_STATES = {'pending','accepted','on_the_way','in_progress','completed'}
GROUPS = ('unconfirmed_projection','gateway_confirmed_projection','manual_cash_projection','sandbox_projection')


def enabled():
    return os.getenv('COMMISSION_PROJECTION_ENABLED') == '1'


def price_paise(price):
    try:
        if isinstance(price,bool):return None
        n=Decimal(str(price))*100
        if n.is_finite() and n==n.to_integral_value() and 0<=n<=MAX_PAISE:
            return int(n)
    except (DecimalException,ValueError,TypeError,OverflowError):pass
    return None


def calculate(amount_paise):
    if type(amount_paise) is not int or not 0<=amount_paise<=MAX_PAISE:
        return None
    platform=(amount_paise+5)//10
    return {'version':1,'rate_bps':RATE_BPS,'amount_paise':amount_paise,
            'platform_paise':platform,'partner_paise':amount_paise-platform}


def snapshot_fields(price):
    if not enabled():return {}
    snapshot=calculate(price_paise(price))
    # Existing non-cash enquiries may permit malformed/unsupported legacy prices.
    # Preserve the booking contract, but never invent a commission estimate for them.
    return {'commission_snapshot':snapshot} if snapshot else {}


def breakdown(row):
    snapshot=row.get('commission_snapshot')
    expected=calculate(price_paise(row.get('price')))
    if not expected or not isinstance(snapshot,dict) or set(snapshot)!=set(expected) or any(type(snapshot[k]) is not int or snapshot[k]!=expected[k] for k in expected):
        return None
    state='unconfirmed_projection'
    if row.get('status') not in ACTIVE_STATES or not row.get('provider_id'):
        state='excluded'
    elif row.get('dispatch_preference')=='matched_partners' and row.get('dispatch_state')!='assigned':
        state='excluded'
    else:
        mode,status=row.get('payment_mode'),row.get('payment_status','unpaid')
        order_id=row.get('payment_order_id')
        if mode=='cash':
            if row.get('cash_expected_amount_paise')!=expected['amount_paise'] or any(row.get(k) is not None for k in ('payment_order_id','payment_id','cashfree_order_id')) or status in ('cash_disputed','cash_cancelled'):
                state='excluded_review'
            elif status in ('cash_acknowledged','cash_reconciled_record') and row.get('status')=='completed':
                state='manual_cash_projection'
            elif status not in ('cash_due','cash_reported'):
                state='excluded_review'
        elif mode in ('cashfree_production','cashfree_sandbox'):
            if status=='paid':
                if mode=='cashfree_production' and isinstance(order_id,str) and re.fullmatch(r'epl_[a-f0-9]{32}',order_id) and row.get('payment_amount_paise')==expected['amount_paise']:
                    state='gateway_confirmed_projection'
                elif mode=='cashfree_sandbox' and isinstance(order_id,str) and re.fullmatch(r'ep_[a-f0-9]{32}',order_id):
                    state='sandbox_projection'
                else:state='excluded_review'
            elif status in ('failed','review','payment_mismatch_review','paid_pending_review'):
                state='excluded_review'
        elif status!='unpaid':
            # Legacy or unrecognized payment state is not payment evidence.
            state='excluded_review'
    return {**snapshot,'state':state,'settlement_verified':False,'payout_created':False}


async def summary(db,provider_id=None):
    """Read only existing snapshots. Stream projected fields, never customer PII."""
    query={'commission_snapshot':{'$exists':True}}
    if provider_id is not None:query['provider_id']=provider_id
    if not enabled() and not await db.bookings.find_one(query,{'_id':1}):return None
    totals={group:{'count':0,'amount_paise':0,'platform_paise':0,'partner_paise':0} for group in GROUPS}
    excluded=0
    fields={k:1 for k in ('commission_snapshot','price','provider_id','status','dispatch_preference','dispatch_state','payment_mode','payment_status','payment_order_id','payment_amount_paise','cash_expected_amount_paise','payment_id','cashfree_order_id')}
    async for row in db.bookings.find(query,fields):
        v=breakdown(row)
        if not v or v['state'] not in totals:
            excluded+=1;continue
        t=totals[v['state']];t['count']+=1
        for field in ('amount_paise','platform_paise','partner_paise'):t[field]+=v[field]
    return {'rate_bps':RATE_BPS,'groups':totals,'excluded_count':excluded,
            'settlement_verified':False,'payout_created':False,'history_backfilled':False}
