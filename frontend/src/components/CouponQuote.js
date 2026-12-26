import React,{useCallback,useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';

const money=paise=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(paise/100);
export function CouponQuote({serviceId,listedPaise,userId,code,onCode,disabled=false}){
 const [cap,setCap]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[quote,setQuote]=useState(null);
 const generation=useRef(0);
 const invalidate=useCallback(()=>{generation.current++;},[]);
 useEffect(()=>{
  let active=true;
  setCap(null);setQuote(null);setError('');setBusy(false);invalidate();
  axios.get(`${API}/coupons/capability`).then(({data})=>{if(active)setCap(data?.quote_enabled===true&&data?.redeem_enabled===false);}).catch(()=>{if(active)setCap(false);});
  return()=>{active=false;invalidate();};
 },[userId,serviceId,invalidate]);
 const edit=value=>{generation.current++;setQuote(null);setError('');setBusy(false);onCode(value);};
 const apply=async()=>{
  if(!cap||busy||disabled||!code.trim())return;
  setBusy(true);setError('');setQuote(null);const g=++generation.current;
  try{
   const {data}=await axios.post(`${API}/coupons/quote`,{code:code.trim(),service_id:serviceId});
   if(g!==generation.current)return;
   if(data?.quote_only!==true||data?.redeemable!==false||data.service_id!==serviceId||data.listed_amount_paise!==listedPaise||
      !Number.isSafeInteger(data.discount_paise)||data.discount_paise<=0||
      !Number.isSafeInteger(data.projected_customer_amount_paise)||data.projected_customer_amount_paise!==listedPaise-data.discount_paise)throw Error('Coupon quote or listed price changed. Refresh the service and retry.');
   setQuote(data);
  }catch(e){if(g===generation.current)setError(apiErrorMessage(e,e?.message||'Coupon could not be checked'));}
  finally{if(g===generation.current)setBusy(false);}
 };
 return <section className="market-booking-note space-y-2" aria-label="Coupon code" data-testid="coupon-panel">
  <h3 className="font-semibold">Apply a coupon</h3>
  {cap===null?<p role="status" className="text-xs">Checking coupon access…</p>:cap===false?<p role="status" data-testid="coupon-ineligible" className="text-xs">Coupons are not available for this account. Eligible active Advance or Elite membership and coupon-program approval are required.</p>:<>
    <label htmlFor={`coupon-${serviceId}`} className="text-xs">Coupon code</label>
    <div className="flex gap-2"><input id={`coupon-${serviceId}`} data-testid="coupon-code" className="market-dialog-input min-w-0 flex-1" autoComplete="off" maxLength={24} value={code} onChange={e=>edit(e.target.value)} disabled={disabled} placeholder="Enter code"/><button type="button" data-testid="coupon-apply" className="market-button market-button-outline" disabled={busy||disabled||!code.trim()} onClick={apply}>{busy?'Checking…':'Check'}</button></div>
    {error&&<p role="alert" data-testid="coupon-error">{error}</p>}
    {quote&&<dl className="space-y-1 text-sm" data-testid="coupon-quote"><div className="flex justify-between"><dt>Listed price</dt><dd>{money(quote.listed_amount_paise)}</dd></div><div className="flex justify-between"><dt>Proposed coupon</dt><dd>−{money(quote.discount_paise)}</dd></div><div className="flex justify-between font-semibold"><dt>Projected total</dt><dd>{money(quote.projected_customer_amount_paise)}</dd></div></dl>}
    <p className="text-xs" data-testid="coupon-quote-only">Quote only. The discount is not booked, reserved or payable. Remove the coupon to continue at the full listed price.</p>
  </>}
  {code.trim()&&<button type="button" data-testid="coupon-remove" className="market-button market-button-outline" disabled={disabled} onClick={()=>edit('')}>Remove coupon</button>}
 </section>;
}
