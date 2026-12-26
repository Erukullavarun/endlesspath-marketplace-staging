import React from 'react';

const STATE_LABELS={
 unconfirmed_projection:'Unconfirmed booking projection',
 gateway_confirmed_projection:'Gateway-confirmed payment record; shares not settled',
 manual_cash_projection:'Manual cash statements; not verified or settled',
 sandbox_projection:'Sandbox test only; no real money',
 excluded:'Excluded from projections (unassigned or cancelled / declined)',
 excluded_review:'Excluded from projections; payment needs review',
};
const GROUPS=['unconfirmed_projection','gateway_confirmed_projection','manual_cash_projection','sandbox_projection'];
const validAmount=n=>Number.isSafeInteger(n)&&n>=0;
const format=n=>validAmount(n)?(n/100).toLocaleString('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:2}):'—';
const validSplit=v=>v&&['amount_paise','platform_paise','partner_paise'].every(k=>validAmount(v[k]))&&v.platform_paise+v.partner_paise===v.amount_paise;
export function CommissionBreakdown({booking,stale=false}){
 const value=booking?.commission_breakdown;
 if(stale||!validSplit(value)||value.rate_bps!==1000||value.settlement_verified!==false||value.payout_created!==false||!STATE_LABELS[value.state])return null;
 const excluded=value.state==='excluded'||value.state==='excluded_review';
 return <section aria-label="Commission projection" data-testid="commission-breakdown" className="border border-slate-300 rounded-lg p-3 my-3 text-sm space-y-2">
  <h3 className="font-semibold">{excluded?'Original quoted split (not counted)':'Quoted commission split'}</h3>
  <p className="text-xs text-slate-500">{STATE_LABELS[value.state]}</p>
  <dl className="grid grid-cols-2 gap-2"><div><dt className="text-xs">Platform 10%</dt><dd className="font-semibold">{format(value.platform_paise)}</dd></div><div><dt className="text-xs">Partner 90%</dt><dd className="font-semibold">{format(value.partner_paise)}</dd></div></dl>
  <p className="text-xs text-slate-500">Booked service {format(value.amount_paise)} · before gateway fees and tax. Rounded to paise. No extra customer charge, verified earnings or payout.</p>
 </section>;
}
export function CommissionSummary({summary,role}){
 if(!summary||summary.rate_bps!==1000||summary.settlement_verified!==false||summary.payout_created!==false||summary.history_backfilled!==false||!GROUPS.every(k=>validSplit(summary.groups?.[k])&&validAmount(summary.groups[k].count)))return null;
 return <section aria-label="Commission projection summary" data-testid="commission-summary" className="glass-card p-5 mb-6 space-y-3">
  <div><h2 className="font-bold text-xl">{role==='provider'?'Your projected booking share':'Commission projections'}</h2><p className="text-sm text-slate-500">10% platform / 90% partner, before gateway fees and tax. New recorded bookings only; older bookings are not backfilled.</p></div>
  <div className="space-y-3">{GROUPS.map(k=>{const g=summary.groups[k];return <div className="border rounded-lg p-3" key={k} data-testid={`commission-group-${k}`}><p className="text-sm font-medium">{STATE_LABELS[k]}</p><p className="text-xs text-slate-500">{g.count} recorded {g.count===1?'booking':'bookings'}</p><dl className="grid grid-cols-2 gap-2 mt-2"><div><dt className="text-xs">Platform 10%</dt><dd className="font-semibold">{format(g.platform_paise)}</dd></div><div><dt className="text-xs">{role==='provider'?'Your projected 90%':'Partner 90%'}</dt><dd className="font-semibold">{format(g.partner_paise)}</dd></div></dl></div>;})}</div>
  <p className="text-xs text-slate-500">{validAmount(summary.excluded_count)?`${summary.excluded_count} excluded records. `:''}Amounts are projections only, not earned revenue or partner payouts. Cash reconciliation is not payment verification. No settlement has been verified by this feature.</p>
 </section>;
}
