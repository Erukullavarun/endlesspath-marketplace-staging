import React from 'react';
import {CreditCard,Landmark,Smartphone,Wallet} from 'lucide-react';
import {Button} from './ui/button';

// These are Cashfree-hosted method families, not a merchant entitlement list.
// The gateway chooses which specific methods are available for each order.
const PAYMENT_METHODS=[
 {label:'UPI',Icon:Smartphone},
 {label:'Credit / debit card',Icon:CreditCard},
 {label:'Net banking',Icon:Landmark},
 {label:'Wallets',Icon:Wallet},
];

export function OnlinePaymentChoices({config,eligible,amountPaise,priceLabel,quoteMismatch=false,loading=false,matched=false,address='',acceptedPolicy=false,onAcceptPolicy,onPay}){
 const sandbox=config?.mode==='sandbox';
 const production=config?.mode==='production';
 const validAmount=Number.isSafeInteger(amountPaise)&&amountPaise>=100;
 const policyReady=!production||Boolean(config?.policy_version&&config?.terms_url&&config?.refund_policy_url);
 const enabled=config?.booking===true&&(sandbox||production)&&eligible===true&&validAmount&&policyReady&&!quoteMismatch;
 const canContinue=enabled&&!loading&&!matched&&(!production||(acceptedPolicy&&address.trim().length>0));
 return <section aria-label="Online payment methods" data-testid="online-payment-methods" className="online-payment-panel">
  <div className="flex justify-between items-start gap-2"><div><h3 className="text-base font-semibold">Pay online instead</h3><p className="mt-1 text-xs">Choose your payment method inside secure Cashfree checkout.</p></div><span data-testid="online-payment-availability" className="text-xs font-semibold text-right">{enabled?(sandbox?'Test only':'Checkout available'):'Not available'}</span></div>
  <ul aria-label="Cashfree supported payment families" className="online-payment-list" data-testid="online-payment-families">
   {PAYMENT_METHODS.map(({label,Icon})=><li key={label} className={'online-payment-row'+(!enabled?' is-unavailable':'')} aria-disabled={!enabled}><Icon size={21} aria-hidden="true"/><span className="payment-method-copy"><strong>{label}</strong><small>{enabled?'Choose in secure checkout':'Currently unavailable'}</small></span>{!enabled&&<span className="payment-unavailable-mark" aria-hidden="true">—</span>}</li>)}
  </ul>
  <p className="text-xs">The specific options depend on the merchant, your device and the order. Card details are entered in Cashfree checkout, not stored by Endless Path.</p>
  {enabled&&production&&<div className="market-booking-note"><label className="flex items-start gap-2"><input type="checkbox" className="mt-1 shrink-0" checked={acceptedPolicy} onChange={e=>onAcceptPolicy(e.target.checked)} disabled={loading}/><span>I have read the <a href={config.terms_url} target="_blank" rel="noreferrer" className="underline">booking terms</a> and <a href={config.refund_policy_url} target="_blank" rel="noreferrer" className="underline">refund policy</a>.</span></label></div>}
  {enabled?<>
   <Button type="button" disabled={!canContinue} onClick={canContinue?onPay:undefined} className="market-button market-button-outline w-full" data-testid="cashfree-booking-btn">{sandbox?'Test online checkout':'Continue to secure checkout'} · {priceLabel}</Button>
   {matched&&<p role="status" className="text-xs">Turn off matched-partner enquiry to choose online payment.</p>}
   {sandbox?<p className="market-sandbox-note">Sandbox test only; no real money collected.</p>:<p className="text-xs">Cashfree confirms payment before the booking request is created. Partner acceptance is separate. If payment is uncertain, check My Bookings before retrying.</p>}
  </>:<p role="status" data-testid="digital-unavailable">{quoteMismatch?'Listed price changed; refresh the service before checkout.':'Online payment is not enabled for this service or account. Send an enquiry or choose eligible cash at service instead.'}</p>}
 </section>;
}
