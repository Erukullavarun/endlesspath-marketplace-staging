import React,{useCallback,useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';
import {confirmCashfree,openCashfree} from '../lib/cashfree';
import {Button} from './ui/button';
import {toast} from 'sonner';

const reviewStatuses=['paid_pending_review','payment_mismatch_review'];
function checkoutStatus(order){
 if(reviewStatuses.includes(order.status))return 'Support review required; do not pay again';
 if(order.status==='closed')return 'Checkout closed; check status before starting again';
 if(['paid_verified','fulfilling'].includes(order.status))return 'Payment verified; confirmation is being finalized';
 if(order.status==='created')return 'Payment not confirmed yet';
 return 'Payment status unavailable; check before retrying';
}
export function PendingCheckouts({onPaid}){
 const [orders,setOrders]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState(false);
 const mounted=useRef(false),action=useRef(false),loadVersion=useRef(0),lastOrders=useRef([]);
 const load=useCallback(async()=>{
  const version=++loadVersion.current;
  try{
   const {data}=await axios.get(`${API}/cashfree/checkouts`);
   if(!Array.isArray(data))throw new Error('Invalid payment history');
   if(!mounted.current||version!==loadVersion.current)return;
   lastOrders.current=data;setOrders(data);setError(false);
  }catch(e){
   if(!mounted.current||version!==loadVersion.current)return;
   // A payment-disabled private environment intentionally has no checkout API.
   // Any previously visible record or unexpected failure must remain visible as stale.
   if(lastOrders.current.length===0&&e?.response?.status===503&&e?.response?.data?.detail==='Sandbox payments are not available in this environment')return;
   setError(true);
  }
 },[]);
 useEffect(()=>{mounted.current=true;void load();return()=>{mounted.current=false;};},[load]);
 const check=async(order,resume)=>{
  if(action.current||error)return;
  action.current=true;setBusy(true);
  try{
   let result=(order.has_session||order.can_check===true)?await confirmCashfree(order.order_id):{status:'pending'};
   if(result.status==='pending'&&resume&&order.can_resume===true){const r=await axios.post(`${API}/cashfree/checkout/${encodeURIComponent(order.order_id)}/resume`);result=await openCashfree(r.data,order.mode);}
   if(result.status==='paid'){toast.success(order.mode==='production'?'Payment confirmed; booking request created':'Sandbox payment confirmed');if(onPaid)await onPaid();}
   else if(result.status==='review')toast.info(order.mode==='sandbox'?'Sandbox record needs support review. No real money collected.':'Payment record needs support review. Do not pay again.');
   else if(result.status==='expired')toast.info('Checkout expired; check status before starting again.');
   else toast.info('Payment not confirmed yet');
   await load();
  }catch(e){toast.error(apiErrorMessage(e,'Unable to check payment'));if(mounted.current)setError(true);}
  finally{action.current=false;if(mounted.current)setBusy(false);}
 };
 return orders.length||error?<section aria-label="Payment checkouts" className="glass-card p-5 mb-6"><h2 className="font-bold text-xl mb-3">Recent payment checkouts</h2>
  {error&&<div role="alert" className="text-amber-200 mb-3" data-testid="checkout-load-error"><p>Payment status is unavailable. Do not start another payment until your existing checkout can be checked.</p><Button className="btn-secondary mt-2" disabled={busy} onClick={load}>Retry payment status</Button></div>}
  {orders.map(o=><div key={o.order_id} className="flex flex-wrap gap-3 py-2 border-t border-slate-700" data-testid={`checkout-${o.order_id}`}><p className="mr-auto">{o.label} · ₹{(o.amount_paise/100).toFixed(2)}{o.mode==='sandbox'?' (sandbox, no real money)':''} · {checkoutStatus(o)}{error?' (last loaded record)':''}</p><Button disabled={busy||error||!(o.has_session||o.can_check===true)} onClick={()=>check(o,false)}>Check status</Button>{o.can_resume===true&&!reviewStatuses.includes(o.status)&&<Button disabled={busy||error} onClick={()=>check(o,true)}>Resume checkout</Button>}</div>)}
 </section>:null;
}
