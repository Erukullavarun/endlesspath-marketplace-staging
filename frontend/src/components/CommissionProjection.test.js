import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import {CommissionBreakdown,CommissionSummary} from './CommissionProjection';
let root,host;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;host=document.createElement('div');document.body.appendChild(host);root=createRoot(host);});
afterEach(async()=>{await act(async()=>root.unmount());host.remove();});
const split={version:1,rate_bps:1000,amount_paise:59900,platform_paise:5990,partner_paise:53910,state:'unconfirmed_projection',settlement_verified:false,payout_created:false};
const render=async node=>act(async()=>root.render(node));
test('quotes exact rupees without calling projected share a payout; stale and historical records hidden',async()=>{
 await render(<CommissionBreakdown booking={{commission_breakdown:split}}/>);
 expect(host.textContent).toContain('₹59.90');expect(host.textContent).toContain('₹539.10');expect(host.textContent).toContain('No extra customer charge');
 await render(<CommissionBreakdown booking={{commission_breakdown:split}} stale/>);expect(host.textContent).toBe('');
 await render(<CommissionBreakdown booking={{}}/>);expect(host.textContent).toBe('');
});
test.each([['sandbox_projection','no real money'],['manual_cash_projection','not verified or settled'],['gateway_confirmed_projection','not settled'],['excluded_review','payment needs review']])('payment classification %s remains explicit',async(state,label)=>{
 await render(<CommissionBreakdown booking={{commission_breakdown:{...split,state}}}/>);expect(host.textContent).toContain(label);
});
test('summary keeps sandbox and manual cash separate, excludes history and unverified settlement',async()=>{
 const zero={count:0,amount_paise:0,platform_paise:0,partner_paise:0};
 const data={rate_bps:1000,settlement_verified:false,payout_created:false,history_backfilled:false,excluded_count:2,groups:{unconfirmed_projection:zero,gateway_confirmed_projection:zero,manual_cash_projection:zero,sandbox_projection:{count:1,amount_paise:100,platform_paise:10,partner_paise:90}}};
 await render(<CommissionSummary summary={data} role="provider"/>);expect(host.textContent).toContain('Your projected 90%');expect(host.textContent).toContain('₹0.90');expect(host.textContent).toContain('not backfilled');expect(host.textContent).toContain('No settlement has been verified');expect(host.textContent).toContain('2 excluded records');
});
