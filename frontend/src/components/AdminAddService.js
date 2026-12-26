import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';

const empty={provider_id:'',category_id:'',title:'',description:'',duration_minutes:'60',location:'',price:'',publish:false};
const paise=value=>{
  if(!/^\d{1,8}(\.\d{1,2})?$/.test(value))return null;
  const [whole,decimal='']=value.split('.');
  const result=Number(whole)*100+Number(decimal.padEnd(2,'0'));
  return Number.isSafeInteger(result)&&result>0?result:null;
};
export function AdminAddService(){
  const [fields,setFields]=useState(empty);
  const [options,setOptions]=useState(null);
  const [loadError,setLoadError]=useState('');
  const [attempt,setAttempt]=useState(0);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState('');
  const [result,setResult]=useState(null);
  const busyRef=useRef(false),request=useRef(null),active=useRef(false);
  useEffect(()=>{
    active.current=true;
    return()=>{active.current=false;};
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    setLoadError('');
    async function load(){
      try{
        const response=await axios.get(API+'/admin/services/options',{signal:controller.signal});
        if(controller.signal.aborted)return;
        const data=response?.data;
        if(!Array.isArray(data?.categories)||!Array.isArray(data?.providers)||!Number.isSafeInteger(data?.max_price_paise))throw new Error('Invalid service options');
        setOptions(data);
        // Ordinary admin forms never default the sale price. The server only
        // offers this exact ₹1 default for a dedicated fictional loopback DB.
        if(data.fictional_qa===true&&data.qa_default_price_paise===100)setFields(old=>old.price?old:{...old,price:'1'});
      }catch{
        if(!controller.signal.aborted){setOptions(null);setLoadError('Unable to load eligible categories and providers.');}
      }
    }
    load();
    return()=>controller.abort();
  },[attempt]);
  const update=(name,value)=>{setFields(old=>({...old,[name]:value}));setResult(null);setMessage('');};
  const amount=paise(fields.price);
  const duration=Number(fields.duration_minutes);
  const valid=!!options&&options.providers.some(p=>p.id===fields.provider_id)&&options.categories.some(c=>c.id===fields.category_id)&&
    fields.title.trim().length>0&&fields.description.trim().length>0&&fields.location.trim().length>0&&
    Number.isInteger(duration)&&duration>=1&&duration<=1440&&amount!==null&&amount<=options.max_price_paise;
  async function submit(event){
    event.preventDefault();
    if(!valid||busyRef.current)return;
    const payload={provider_id:fields.provider_id,category_id:fields.category_id,title:fields.title.trim(),description:fields.description.trim(),
      duration_minutes:duration,location:fields.location.trim(),price_paise:amount,publish:fields.publish};
    const signature=JSON.stringify(payload);
    if(request.current?.signature!==signature){
      if(!window.crypto?.randomUUID){setMessage('Secure request unavailable. Check your browser.');return;}
      request.current={signature,id:window.crypto.randomUUID()};
    }
    busyRef.current=true;setBusy(true);setMessage('');setResult(null);
    try{
      const {data}=await axios.post(API+'/admin/services',{...payload,request_id:request.current.id});
      if(!active.current)return;
      if(typeof data?.id!=='string'||!data.id||data.provider_id!==payload.provider_id||Math.round(data.price*100)!==payload.price_paise||data.is_active!==payload.publish)throw new Error('Service result could not be verified');
      setResult(data);request.current=null;
      setFields({...empty,price:options.fictional_qa===true&&options.qa_default_price_paise===100?'1':''});
    }catch(e){
      if(active.current)setMessage(apiErrorMessage(e,'Service was not confirmed. Retry the same unchanged form to check its existing request.'));
    }finally{busyRef.current=false;if(active.current)setBusy(false);}
  }
  return <section id="admin-add-service" className="glass-card p-5 md:p-8 my-6 scroll-mt-24" aria-labelledby="admin-add-service-heading" data-testid="admin-add-service">
    <h2 id="admin-add-service-heading" className="text-2xl font-heading font-bold mb-2">Add service</h2>
    <p className="text-sm text-slate-400 mb-4">Choose an active, approved partner or shop. Existing listings and prices are not changed.</p>
    {loadError?<p role="alert">{loadError} <button type="button" className="underline" onClick={()=>setAttempt(n=>n+1)}>Retry</button></p>:!options?<p role="status">Loading approved providers and categories…</p>:<>
      {options.fictional_qa===true&&<p className="text-sm text-amber-300 mb-3" data-testid="admin-service-qa-price">Fictional local QA: ₹1 test default. No real payment.</p>}
      {!options.providers.length&&<p role="status" className="text-amber-300">No active approved provider is available.</p>}
      <form onSubmit={submit} className="space-y-4">
        <div className="grid md:grid-cols-2 gap-4">
          <label className="block text-sm font-medium">Provider / shop<select className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" required data-testid="admin-service-provider" value={fields.provider_id} disabled={busy} onChange={e=>update('provider_id',e.target.value)}><option value="">Select approved provider</option>{options.providers.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <label className="block text-sm font-medium">Category<select className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" required data-testid="admin-service-category" value={fields.category_id} disabled={busy} onChange={e=>update('category_id',e.target.value)}><option value="">Select category</option>{options.categories.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label className="block text-sm font-medium">Service name<input className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" required maxLength={150} data-testid="admin-service-title" value={fields.title} disabled={busy} onChange={e=>update('title',e.target.value)}/></label>
          <label className="block text-sm font-medium">Price (₹)<input className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" required inputMode="decimal" maxLength={11} data-testid="admin-service-price" value={fields.price} disabled={busy} onChange={e=>update('price',e.target.value)} placeholder="Enter amount"/></label>
          <label className="block text-sm font-medium">Duration (minutes)<input className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" type="number" required min={1} max={1440} data-testid="admin-service-duration" value={fields.duration_minutes} disabled={busy} onChange={e=>update('duration_minutes',e.target.value)}/></label>
          <label className="block text-sm font-medium">Service area<input className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" required maxLength={150} data-testid="admin-service-location" value={fields.location} disabled={busy} onChange={e=>update('location',e.target.value)}/></label>
        </div>
        <label className="block text-sm font-medium">Description<textarea className="block w-full min-h-[44px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 mt-1" required rows={3} maxLength={2000} data-testid="admin-service-description" value={fields.description} disabled={busy} onChange={e=>update('description',e.target.value)}/></label>
        <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" data-testid="admin-service-publish" checked={fields.publish} disabled={busy} onChange={e=>update('publish',e.target.checked)}/><span>Publish this service for customers. Leave unchecked to save a hidden draft.</span></label>
        <p className="text-xs text-slate-400">Publishing makes the listing available only while the selected provider is eligible. Live online payment approval is separate.</p>
        <button type="submit" className="btn-primary w-full md:w-auto" data-testid="admin-service-submit" disabled={!valid||busy}>{busy?'Saving…':fields.publish?'Create and publish service':'Create draft service'}</button>
      </form>
      {message&&<p role="alert" className="mt-4">{message}</p>}
      {result&&<div role="status" className="mt-4 p-3 rounded border border-emerald-600" data-testid="admin-service-result"><strong>{result.is_active?'Service created and published':'Draft service created'}</strong><p>{result.title} · ₹{Number(result.price).toFixed(2)} · {result.provider_name}</p></div>}
    </>}
  </section>;
}
