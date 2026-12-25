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
   let result=order.has_session?await confirmCashfree(order.order_id):{status:'pending'};
   if(result.status!=='paid'&&resume){const r=await axios.post(`${API}/cashfree/checkout/${order.order_id}/resume`);result=await openCashfree(r.data);}
   if(result.status==='paid'){toast.success('Sandbox payment confirmed');if(onPaid)await onPaid();}
   else toast.info('Payment not confirmed yet');
   await load();
  }catch(e){toast.error(apiErrorMessage(e,'Unable to check payment'));}
  finally{setBusy(false);}
 };
 return orders.length?<section className="glass-card p-5 mb-6"><h2 className="font-bold text-xl mb-3">Pending sandbox checkouts</h2>{orders.map(o=><div key={o.order_id} className="flex flex-wrap gap-3 py-2 border-t border-slate-700"><p className="mr-auto">{o.label} · ₹{(o.amount_paise/100).toFixed(2)}</p><Button disabled={busy} onClick={()=>check(o,false)}>Check status</Button><Button disabled={busy} onClick={()=>check(o,true)}>Resume checkout</Button></div>)}</section>:null;
}
