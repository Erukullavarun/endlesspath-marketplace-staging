import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {Gift,LockKeyhole} from 'lucide-react';
import {API} from '../context/AuthContext';

const rupees=paise=>Number.isSafeInteger(paise)?`₹${(paise/100).toFixed(0)}`:'';
const endpoint=`${API}/loyalty/milestones`;

function ScratchCard({reward,onReveal,busy}) {
  const gesture=useRef(null);
  const [scratch,setScratch]=useState(0);
  const issued=reward.status==='issued';
  const pending=reward.status==='payout_pending';
  return <article className="rounded-xl border border-slate-700 p-4 space-y-2">
    <span className="text-xs text-slate-400">Milestone {reward.id.replace('milestone-','')} · Six eligible services</span>
    {issued ? <button type="button" data-testid={`loyalty-reveal-${reward.id}`} disabled={busy}
      aria-label={`Reveal guaranteed ${rupees(reward.amount_paise)} reward`}
      className="relative overflow-hidden touch-none select-none w-full text-left rounded-xl border border-emerald-500 p-5 min-h-[100px] bg-slate-800"
      onPointerDown={event=>{gesture.current={x:event.clientX,y:event.clientY,dist:0};event.currentTarget.setPointerCapture?.(event.pointerId);}}
      onPointerMove={event=>{
        if(!gesture.current||busy)return;
        const old=gesture.current;
        old.dist+=Math.abs(event.clientX-old.x)+Math.abs(event.clientY-old.y);
        old.x=event.clientX;old.y=event.clientY;
        setScratch(Math.min(100,old.dist/2));
        if(old.dist>=160){gesture.current=null;onReveal(reward.id);}
      }}
      onPointerCancel={()=>{gesture.current=null;}}
      onPointerUp={()=>{gesture.current=null;}}
      onClick={()=>onReveal(reward.id)}>
      <span className="relative z-10 flex flex-col gap-2"><Gift size={26} aria-hidden="true"/><strong>{rupees(reward.amount_paise)} guaranteed</strong><span>Scratch across or tap to reveal</span></span>
      <span aria-hidden="true" className="absolute inset-0 bg-gradient-to-br from-[#e7f2ea] to-[#cfe4d7] pointer-events-none" style={{opacity:1-scratch/100}}/>
    </button> : <div data-testid={`loyalty-status-${reward.id}`} className="rounded-xl bg-slate-900 p-4">
      {pending?<><strong className="text-emerald-300 text-xl">{rupees(reward.amount_paise)} revealed</strong><p>Payout pending: no money transferred.</p></>:<><strong className="text-amber-300">Reward on hold</strong><p>One or more qualifying bookings needs review. No money transferred.</p></>}
    </div>}
  </article>
}

export function EliteRewards({customerId}) {
  const [state,setState]=useState(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [reload,setReload]=useState(0);
  const request=useRef({active:false,locked:false});
  useEffect(()=>{
    const operation={active:true,locked:false};
    request.current=operation;
    setState(null);setError('');setBusy(false);
    if(!customerId)return()=>{operation.active=false;};
    const controller=new AbortController();
    Promise.resolve().then(()=>axios.post(`${endpoint}/sync`,{}, {signal:controller.signal})).then(({data}={})=>{
      if(operation.active)setState(data?.enabled===true&&data?.qa_only===true&&data?.payout_enabled===false&&Array.isArray(data.rewards)?data:null);
    }).catch(()=>{if(operation.active)setState(null);});
    return()=>{operation.active=false;controller.abort();};
  },[customerId,reload]);
  // Basic/Advance, unavailable server feature, and unknown response: no reward UI.
  if(!state)return null;
  const reveal=async id=>{
    const operation=request.current;
    if(!operation.active||operation.locked)return;
    operation.locked=true;setBusy(true);setError('');
    try{
      const {data}=await axios.post(`${endpoint}/${encodeURIComponent(id)}/reveal`,{});
      if(operation.active&&data?.id===id&&data.payout_transferred===false){
        setState(s=>s&&({...s,rewards:s.rewards.map(r=>r.id===id?data:r)}));
      }
    }catch(err){
      if(operation.active){
        if(err?.response?.status===403){setState(null);}
        else setError('Unable to reveal this reward. Refresh the reward history and try again.');
      }
    }finally{operation.locked=false;if(operation.active)setBusy(false);}
  };
  return <section className="glass-card mb-6 p-5 space-y-4" data-testid="elite-rewards">
    <div className="flex items-center gap-2 text-emerald-300"><Gift aria-hidden="true" size={22}/><h2 className="font-heading font-bold text-xl">Elite loyalty rewards</h2></div>
    <p className="text-sm">Every six distinct eligible completed and confirmed services during your current Elite term earns a fixed {rupees(state.reward_amount_paise)} reward. No entry fee, no random prize.</p>
    <p className="text-xs text-amber-300 flex gap-2"><LockKeyhole size={18} aria-hidden="true"/> Fictional QA only. Payout integration is disabled; no real reward money or bank details are collected.</p>
    <div className="space-y-1"><p className="font-bold" data-testid="loyalty-progress">{state.progress} / 6 toward your next reward</p><progress className="w-full" value={state.progress} max={6} aria-label="Completed eligible services"/></div>
    <button disabled={busy} type="button" className="btn-secondary" onClick={()=>setReload(n=>n+1)}>Refresh rewards</button>
    {error&&<p role="alert" className="text-amber-300">{error}</p>}
    <div className="grid sm:grid-cols-2 gap-3">{state.rewards.map(r=><ScratchCard key={r.id} reward={r} busy={busy} onReveal={reveal}/>)}</div>
  </section>;
}
