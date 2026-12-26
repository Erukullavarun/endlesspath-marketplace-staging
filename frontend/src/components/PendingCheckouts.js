import React,{useEffect,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';
import {confirmCashfree,openCashfree} from '../lib/cashfree';
import {Button} from './ui/button';
import {toast} from 'sonner';
export function PendingCheckouts({onPaid}){
 const [orders,setOrders]=useState([]);const [busy,setBusy]=useState(false);
 const load=async()=>{try{setOrders((await axios.get(`${API}/cashfree/checkouts`)).data);}catch{}};
 useEffect(()=>{load();},[]);
 const check=async(order,resume)=>{
  setBusy(true);
  try{
   let result=(order.has_session||order.can_check===true)?await confirmCashfree(order.order_id):{status:'pending'};
   if(result.status==='pending'&&resume&&order.can_resume===true){const r=await axios.post(`${API}/cashfree/checkout/${encodeURIComponent(order.order_id)}/resume`);result=await openCashfree(r.data,order.mode);}
   if(result.status==='paid'){toast.success(order.mode==='production'?'Payment confirmed; booking request created':'Sandbox payment confirmed');if(onPaid)await onPaid();}
   else if(result.status==='review')toast.info(order.mode==='sandbox'?'Sandbox record needs support review. No real money collected.':'Payment record needs support review. Do not pay again.');
   else if(result.status==='expired')toast.info('Checkout expired; check status before starting again.');
   else toast.info('Payment not confirmed yet');
   await load();
  }catch(e){toast.error(apiErrorMessage(e,'Unable to check payment'));}
  finally{setBusy(false);}
 };
 return orders.length?<section className="glass-card p-5 mb-6"><h2 className="font-bold text-xl mb-3">Recent payment checkouts</h2>{orders.map(o=><div key={o.order_id} className="flex flex-wrap gap-3 py-2 border-t border-slate-700"><p className="mr-auto">{o.label} · ₹{(o.amount_paise/100).toFixed(2)}{o.mode==='sandbox'?' (sandbox, no real money)':''}{o.status==='paid_pending_review'||o.status==='payment_mismatch_review'?' · Support review required; do not pay again':''}</p><Button disabled={busy||!(o.has_session||o.can_check===true)} onClick={()=>check(o,false)}>Check status</Button>{o.can_resume===true&&!['paid_pending_review','payment_mismatch_review'].includes(o.status)&&<Button disabled={busy} onClick={()=>check(o,true)}>Resume checkout</Button>}</div>)}</section>:null;
}
