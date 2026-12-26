import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {toast} from 'sonner';
import {API,apiErrorMessage} from '../context/AuthContext';
import {Button} from './ui/button';
import {cashAction,cashAmountLabel,cashStatusLabel,validCashAmount,validCashResult} from '../lib/cashRecords';

const labels={report:'Report cash collected',confirm:'Acknowledge cash report',dispute:'Dispute cash report',reconcile:'Record admin reconciliation'};
const prompts={
  report:'I received this exact cash amount in person after completing the job. This records my statement only.',
  confirm:'I confirm that I paid this exact amount in person to the service partner. This records my statement only.',
  dispute:'I dispute the partner’s cash report. This sends the record for support review and does not request or issue a refund.',
  reconcile:'I reviewed the matching partner report and customer acknowledgement. This records the review, not a verified payment or settlement.'
};
export function CashBookingRecord({booking,role,refresh,disabled=false}){
  const [intent,setIntent]=useState(null),[busy,setBusy]=useState(false),[recorded,setRecorded]=useState(false),[message,setMessage]=useState('');
  const lock=useRef(false);
  useEffect(()=>{setIntent(null);setRecorded(false);setMessage('');},[booking.id,booking.payment_status,booking.cash_expected_amount_paise]);
  if(booking.payment_mode!=='cash')return null;
  const valid=validCashAmount(booking.cash_expected_amount_paise);
  const actions=['report','confirm','dispute','reconcile'].filter(a=>!!cashAction(booking,role,a));
  const blocked=disabled||busy||recorded;
  const submit=async()=>{
    const action=cashAction(booking,role,intent);
    if(blocked||lock.current||!action)return;
    lock.current=true;setBusy(true);setMessage('');
    try{
      const response=await axios.patch(API+action.path,action.payload);
      if(!validCashResult(response.data,booking,action))throw new Error('Unable to confirm the cash-record response. Refresh the booking before trying again.');
      setRecorded(true);setIntent(null);toast.success('Cash statement recorded. No payment verification or settlement occurred.');
      await refresh?.();
    }catch(error){
      setIntent(null);
      const msg=apiErrorMessage(error,error.message||'Unable to update cash record');
      setMessage(msg);toast.error(msg);
      try{await refresh?.();}catch{}
    }finally{lock.current=false;setBusy(false);}
  };
  return <section data-testid={`cash-record-${booking.id}`} className="mt-4 p-4 rounded-xl border border-emerald-800 bg-emerald-950/20 space-y-2 text-sm" aria-label="Cash payment record">
    <div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-emerald-200">Cash at service</strong><span className="text-xs text-slate-300">Manual record • not a payment receipt</span></div>
    <p data-testid="cash-record-status">{cashStatusLabel(booking.payment_status)}</p>
    <p className="font-medium">Booked amount: {cashAmountLabel(booking.cash_expected_amount_paise)}</p>
    {!valid&&<p role="alert" className="text-amber-300">Amount unavailable. Contact support before any cash action.</p>}
    {booking.payment_status==='cash_due'&&booking.status!=='completed'&&<p className="text-slate-300">No upfront collection in the app. Partner reporting becomes available only after the job is completed.</p>}
    {booking.payment_status==='cash_disputed'&&<p className="text-amber-300">Contact support. No refund has been issued.</p>}
    {booking.payment_status==='cash_reconciled_record'&&<p className="text-slate-300">Matching statements were recorded; this is not independent verification, earnings, payout or settlement.</p>}
    {!intent&&actions.length>0&&<div className="flex flex-wrap gap-2">{actions.map(a=><Button key={a} type="button" className="btn-secondary" disabled={blocked} data-testid={`cash-choose-${a}-${booking.id}`} onClick={()=>setIntent(a)}>{labels[a]}</Button>)}</div>}
    {intent&&<div className="rounded-lg border border-slate-700 p-3 space-y-2"><p>{prompts[intent]}</p><p className="text-slate-300">Amount: {cashAmountLabel(booking.cash_expected_amount_paise)}</p><div className="flex gap-2 flex-wrap"><Button type="button" className="btn-primary" disabled={blocked} data-testid={`cash-submit-${booking.id}`} onClick={submit}>{busy?'Recording…':'Confirm statement'}</Button><Button type="button" className="btn-secondary" disabled={busy} onClick={()=>setIntent(null)}>Cancel</Button></div></div>}
    {recorded&&<p role="status" className="text-emerald-200">Statement recorded; refreshing status.</p>}
    {message&&<p role="alert" className="text-amber-300">{message}</p>}
  </section>;
}
