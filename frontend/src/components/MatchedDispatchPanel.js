import React,{useCallback,useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';
import {Button} from './ui/button';
import {scheduleLabel,servicePriceLabel} from './OperationsQueue';
import {useQaDispatch,validatePreferences,preferencePayload,toIstInput,redactOffers} from '../lib/matchedDispatch';

const expired=offer=>Date.parse(offer.expires_at)<=Date.now();
const fieldClass='block w-full min-h-11 bg-slate-950 border border-slate-700 rounded-lg p-2 text-sm';
export function MatchedDispatchPanel({user,onAssigned}) {
  const {enabled,disable,identity}=useQaDispatch(user);
  const [saved,setSaved]=useState(null),[accepting,setAccepting]=useState(false),[windows,setWindows]=useState([]),[offers,setOffers]=useState([]);
  const [loading,setLoading]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[choice,setChoice]=useState(null);
  const seq=useRef(0),lock=useRef(false),current=useRef(null);
  current.current=enabled?identity:null;
  const gateLost=err=>[401,403,503].includes(err?.response?.status);
  const load=useCallback(async()=>{
    if(!enabled||!identity)return;
    const n=++seq.current;setLoading(true);setError('');setChoice(null);setOffers([]);setSaved(null);
    try{
      const pref=validatePreferences((await axios.get(`${API}/dispatch/provider/preferences`)).data);
      if(seq.current!==n||current.current!==identity)return;
      setSaved(pref);setAccepting(pref.accepting_requests);setWindows(pref.availability.map(w=>({start:toIstInput(w.start),end:toIstInput(w.end)})));
      if(pref.accepting_requests){
        const redacted=redactOffers((await axios.get(`${API}/dispatch/provider/offers`)).data);
        if(seq.current!==n||current.current!==identity)return;
        setOffers(redacted);
      }
    }catch(err){
      if(seq.current!==n||current.current!==identity)return;
      setSaved(null);setOffers([]);if([401,403,503].includes(err?.response?.status)){disable();return;}
      setError(apiErrorMessage(err,'Unable to verify dispatch preferences or offers. Refresh to check.'));
    }finally{if(seq.current===n&&current.current===identity)setLoading(false);}
  },[enabled,identity,disable]);
  useEffect(()=>{if(enabled)load();else{setSaved(null);setOffers([]);setWindows([]);setAccepting(false);setChoice(null);setError('');setMessage('');setLoading(false);setBusy(false);}
    return()=>{seq.current+=1;};},[enabled,load]);
  const changeWindow=(i,key,value)=>setWindows(w=>w.map((row,n)=>n===i?{...row,[key]:value}:row));
  const save=async e=>{
    e.preventDefault();if(!enabled||!saved||loading||busy||lock.current)return;
    let payload;try{payload=preferencePayload(accepting,windows);}catch(err){setError(err.message);return;}
    lock.current=true;setBusy(true);setError('');setMessage('');setChoice(null);
    try{
      const response=validatePreferences((await axios.put(`${API}/dispatch/provider/preferences`,payload)).data);
      if(current.current!==identity)return;
      if(response.accepting_requests!==payload.accepting_requests)throw Error('Preference change could not be confirmed.');
      setMessage(response.accepting_requests?'QA offer availability saved. Check your inbox for redacted offers.':'QA offer requests paused.');
      await load();
    }catch(err){
      if(current.current!==identity)return;
      setSaved(null);setOffers([]);if(gateLost(err)){disable();return;}
      setError(apiErrorMessage(err,'Preference change was not confirmed. Refresh before changing it again.'));
    }finally{lock.current=false;if(current.current===identity)setBusy(false);}
  };
  const choose=(offer,action)=>{
    if(!enabled||!saved?.accepting_requests||loading||busy||lock.current)return;
    if(expired(offer)){setMessage('Offer expired. Refreshing the inbox; no assignment attempted.');load();return;}
    setChoice({offer,action});setMessage('');setError('');
  };
  const actOnOffer=async()=>{
    if(!enabled||!saved?.accepting_requests||!choice||loading||busy||lock.current)return;
    const {offer,action}=choice;
    const latest=offers.find(o=>o.offer_id===offer.offer_id&&o.booking_id===offer.booking_id&&o.expected_version===offer.expected_version);
    if(!latest||expired(latest)){setChoice(null);setMessage('Offer expired or changed. Refreshing the inbox; no assignment attempted.');await load();return;}
    lock.current=true;setBusy(true);setChoice(null);setError('');setMessage('');
    try{
      const {data}=await axios.post(`${API}/dispatch/bookings/${encodeURIComponent(offer.booking_id)}/offers/${encodeURIComponent(offer.offer_id)}/${action}`,{expected_version:offer.expected_version});
      if(current.current!==identity)return;
      const valid=action==='accept'?data?.status==='accepted'&&data.booking_id===offer.booking_id:data?.status==='declined';
      if(!valid)throw Error('Offer response could not be confirmed');
      setMessage(action==='accept'?'The server accepted your offer. Check your assigned booking list for customer details.':'The server recorded your decline.');
      if(action==='accept')await onAssigned?.();
      await load();
    }catch(err){
      if(current.current!==identity)return;
      // No automatic retry: refresh reads only, including the owned booking list on uncertain acceptance.
      setMessage([409,404].includes(err?.response?.status)?'Offer changed, was claimed, or expired. Reloading; no assignment claimed.':'The offer update could not be confirmed. Refreshing records; do not accept again automatically.');
      if(action==='accept')await onAssigned?.();
      if(gateLost(err)){disable();return;}
      await load();
    }finally{lock.current=false;if(current.current===identity)setBusy(false);}
  };
  if(!enabled)return null;
  return <section className="glass-card p-4 md:p-5 mb-5 space-y-4" aria-label="Matched partner offers (QA only)" data-testid="dispatch-panel">
    <div className="flex flex-wrap gap-3 justify-between items-start"><div><span className="text-amber-300 text-xs font-semibold">QA only · No live dispatch</span><h2 className="text-lg font-semibold">Matched partner offers</h2></div><Button type="button" className="btn-secondary" data-testid="dispatch-refresh" disabled={loading||busy} onClick={load}>{loading?'Checking…':'Refresh inbox'}</Button></div>
    <p className="text-sm text-slate-300">Only your approved, active service listings in their published service zones can match an equivalent unpaid request. Change your published service zones in <a href="/provider/services" className="underline text-violet-300">My services</a> before opting in. No live notifications are sent.</p>
    {message&&<p role="status" data-testid="dispatch-message" className="text-sm text-cyan-300">{message}</p>}
    {error&&<p role="alert" data-testid="dispatch-error" className="text-sm text-red-300">{error} Use Refresh inbox before retrying.</p>}
    {saved&&!loading&&<>
      <form onSubmit={save} className="space-y-3 border border-slate-700 rounded-lg p-3">
        <h3 className="font-semibold">Availability and offer consent</h3>
        <p className="text-xs text-slate-400" data-testid="dispatch-saved-state">Saved state: {saved.accepting_requests?'Receiving matched QA offers':'Not receiving matched QA offers'}</p>
        <label className="flex gap-2 items-start text-sm"><input type="checkbox" className="mt-1" data-testid="dispatch-accepting" checked={accepting} disabled={busy} onChange={e=>setAccepting(e.target.checked)}/><span>I agree to receive matched unpaid QA offers for my published services and selected availability.</span></label>
        {accepting?<><p className="text-xs text-slate-400">Availability is entered in India Standard Time (IST), saved as UTC. Provide one or more ordered windows ending within 90 days; maximum 31 days per window. This is not a guaranteed appointment slot.</p>
          {windows.map((w,i)=><div key={i} className="p-2 rounded border border-slate-700 space-y-2"><label className="text-xs">Window {i+1} start (IST)<input aria-label={`Window ${i+1} start (IST)`} type="datetime-local" className={fieldClass} value={w.start} onChange={e=>changeWindow(i,'start',e.target.value)} data-testid={`dispatch-window-start-${i}`} required disabled={busy}/></label><label className="text-xs">Window {i+1} end (IST)<input aria-label={`Window ${i+1} end (IST)`} type="datetime-local" className={fieldClass} value={w.end} onChange={e=>changeWindow(i,'end',e.target.value)} data-testid={`dispatch-window-end-${i}`} required disabled={busy}/></label><Button type="button" className="btn-secondary" disabled={busy} onClick={()=>setWindows(x=>x.filter((_,n)=>n!==i))}>Remove window</Button></div>)}
          <Button type="button" className="btn-secondary" data-testid="dispatch-add-window" disabled={busy||windows.length>=20} onClick={()=>setWindows(x=>[...x,{start:'',end:''}])}>Add availability window</Button></>:<p className="text-xs text-slate-400">Saving this setting pauses matched requests and clears the dispatched availability windows.</p>}
        <Button type="submit" className="btn-primary w-full" data-testid="dispatch-save-preferences" disabled={busy}>Save QA preferences</Button>
      </form>
      {saved.accepting_requests&&<section className="space-y-3" aria-label="Redacted offer inbox"><h3 className="font-semibold">Your offer inbox</h3><p className="text-xs text-slate-400">Offers show only the listed service, zone, time and price; customer identity, address and notes are not revealed before a server-confirmed assignment. The server decides eligibility and first acceptance. Refresh to check current offers.</p>
        {!offers.length?<p role="status" data-testid="dispatch-empty">No eligible open offers returned.</p>:offers.map(offer=><article key={offer.offer_id} className="rounded-lg border border-slate-700 p-3 space-y-2" data-testid={`dispatch-offer-${offer.offer_id}`}><h4 className="font-semibold break-words">{offer.service_title}</h4><p className="text-sm text-slate-300">{offer.category} · {offer.duration_minutes} minutes</p><p className="text-sm break-words">{offer.description}</p><p className="text-xs text-slate-300 break-words">Published service zone: {offer.service_zone}</p><p className="text-xs">{servicePriceLabel(offer.price)} (listed, not payout)</p><p className="text-sm">Scheduled: {scheduleLabel(offer.scheduled_date)}</p><p className="text-xs text-amber-300">Offer expires: {scheduleLabel(offer.expires_at)}</p>
          {choice?.offer.offer_id===offer.offer_id?<div className="border-t border-slate-700 pt-2 space-y-2"><p className="text-sm">{choice.action==='accept'?'Confirm you are available for this service at the listed scheduled time. Assignment is only confirmed by the server.':'Confirm declining this offer. This does not cancel the customer booking.'}</p><div className="flex flex-wrap gap-2"><Button type="button" className="btn-primary" disabled={busy} data-testid={`dispatch-confirm-${offer.offer_id}`} onClick={actOnOffer}>Confirm {choice.action}</Button><Button type="button" className="btn-secondary" disabled={busy} onClick={()=>setChoice(null)}>Cancel</Button></div></div>:<div className="flex gap-2 flex-wrap"><Button type="button" className="btn-primary" disabled={busy||expired(offer)} data-testid={`dispatch-accept-${offer.offer_id}`} onClick={()=>choose(offer,'accept')}>Accept offer</Button><Button type="button" className="btn-secondary" disabled={busy||expired(offer)} data-testid={`dispatch-decline-${offer.offer_id}`} onClick={()=>choose(offer,'decline')}>Decline</Button></div>}
        </article>)}
      </section>}
    </>}
  </section>;
}
