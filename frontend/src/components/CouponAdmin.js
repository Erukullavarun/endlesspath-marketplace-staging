import React,{useEffect,useState,useRef} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';

const initial={code:'',kind:'percentage_bps',value:'',expiry:'',uses:'',audience:'paid'};
export function CouponAdmin(){
 const [rows,setRows]=useState(null),[form,setForm]=useState(initial),[error,setError]=useState(''),[busy,setBusy]=useState(false),[available,setAvailable]=useState(true);
 const locked=useRef(false),mounted=useRef(false);
 const load=async()=>{try{const {data}=await axios.get(`${API}/admin/coupons`);if(mounted.current){setAvailable(true);setRows(data.coupons);}}catch(e){if(mounted.current){if(e?.response?.status===403)setAvailable(false);else setError('Coupon controls unavailable. Retry later.');}}};
 useEffect(()=>{mounted.current=true;load();return()=>{mounted.current=false;};},[]);
 const change=(key,value)=>setForm(f=>({...f,[key]:value}));
 const submit=async e=>{
  e.preventDefault();if(locked.current)return;
  const number=Number(form.value),uses=Number(form.uses),expiry=new Date(form.expiry);
  const value=form.kind==='percentage_bps'?Math.round(number*100):Math.round(number*100);
  if(!Number.isFinite(number)||number<=0||Math.abs(number*100-value)>0.000001||!Number.isSafeInteger(value)||!Number.isInteger(uses)||uses<1||!Number.isFinite(expiry.valueOf())){setError('Enter a valid value, use limit and expiry.');return;}
  locked.current=true;setBusy(true);setError('');
  try{await axios.post(`${API}/admin/coupons`,{code:form.code,discount_kind:form.kind,discount_value:value,expires_at:expiry.toISOString(),max_uses:uses,audience:form.audience});if(mounted.current){setForm(initial);await load();}}
  catch(e){if(mounted.current)setError(apiErrorMessage(e,'Coupon could not be created'));}
  finally{locked.current=false;if(mounted.current)setBusy(false);}
 };
 const toggle=async row=>{
  if(locked.current)return;
  locked.current=true;setBusy(true);setError('');
  const action=row.active?'deactivate':'activate';
  try{await axios.post(`${API}/admin/coupons/${encodeURIComponent(row.code)}/${action}`,{confirmation:row.active?'DEACTIVATE_QUOTE_ONLY':'ACTIVATE_QUOTE_ONLY'});if(mounted.current)await load();}
  catch(e){if(mounted.current)setError(apiErrorMessage(e,'Coupon could not be updated'));}
  finally{locked.current=false;if(mounted.current)setBusy(false);}
 };
 if(!available)return null;
 return <section className="glass-card p-5 mb-6 space-y-4" data-testid="coupon-admin"><h2 className="text-xl font-heading font-bold">Coupon codes</h2>
  <p className="text-sm">Private quote-only controls. Activate a code deliberately; no booking discounts, charges, payouts or coupon redemption are enabled.</p>
  {error&&<p role="alert">{error}</p>}
  {rows===null?<p>Loading coupon controls…</p>:<>
  <form className="grid md:grid-cols-3 gap-3" onSubmit={submit}>
    <label>Code<input data-testid="admin-coupon-code" className="w-full bg-slate-950 border rounded p-2" required minLength={3} maxLength={24} value={form.code} onChange={e=>change('code',e.target.value)}/></label>
    <label>Discount type<select data-testid="admin-coupon-kind" className="w-full bg-slate-950 border rounded p-2" value={form.kind} onChange={e=>change('kind',e.target.value)}><option value="percentage_bps">Percentage (max 10%)</option><option value="fixed_paise">Fixed rupees (max 10% per quote)</option></select></label>
    <label>{form.kind==='percentage_bps'?'Percentage (%)':'Amount (₹)'}<input data-testid="admin-coupon-value" className="w-full bg-slate-950 border rounded p-2" type="number" required step=".01" min=".01" max={form.kind==='percentage_bps'?10:1000000} value={form.value} onChange={e=>change('value',e.target.value)}/></label>
    <label>Expiry<input data-testid="admin-coupon-expiry" className="w-full bg-slate-950 border rounded p-2" type="datetime-local" required value={form.expiry} onChange={e=>change('expiry',e.target.value)}/></label>
    <label>Total use limit<input data-testid="admin-coupon-uses" className="w-full bg-slate-950 border rounded p-2" type="number" required min="1" max="100000" value={form.uses} onChange={e=>change('uses',e.target.value)}/></label>
    <label>Eligible plan<select data-testid="admin-coupon-audience" className="w-full bg-slate-950 border rounded p-2" value={form.audience} onChange={e=>change('audience',e.target.value)}><option value="paid">Advance / Elite</option><option value="advance">Advance only</option><option value="elite">Elite only</option></select></label>
    <button type="submit" data-testid="admin-coupon-create" disabled={busy} className="btn-secondary">Create inactive code</button>
  </form>
  {!rows.length?<p>No codes configured.</p>:<ul className="space-y-2">{rows.map(row=><li key={row.code} className="flex flex-wrap items-center justify-between border rounded p-3 gap-2"><div><strong>{row.code}</strong><p className="text-xs">{row.active?'Quote active':'Inactive'} · {row.audience} · {row.max_uses} use limit · one use per member</p></div><button type="button" data-testid={`admin-coupon-toggle-${row.code}`} className="btn-secondary" disabled={busy} onClick={()=>toggle(row)}>{row.active?'Deactivate quote':'Activate quote only'}</button></li>)}</ul>}
  </>}
 </section>;
}
