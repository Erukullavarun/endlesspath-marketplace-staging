import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';

const LABELS={car_wash:'Car wash',home_cleaning:'Home cleaning'};
const valid=packet=>packet&&typeof packet.available==='boolean'&&packet.in_app_only===true&&
    packet.delay_days===30&&packet.display_days===7&&Object.keys(LABELS).every(key=>typeof packet.categories?.[key]==='boolean');

// Opened deliberately by the customer inside the foreground inbox. No local
// persistence, permission prompts, SMS, push or external calls.
export default function ReminderPreferences({onMutationStart,onMutationSettled}){
  const [packet,setPacket]=useState(null),[busy,setBusy]=useState(null),[error,setError]=useState(''),[retry,setRetry]=useState(0);
  const mounted=useRef(false),lock=useRef(false),generation=useRef(0);
  useEffect(()=>{
    mounted.current=true;
    const ctl=new AbortController();const ticket=++generation.current;
    setError('');setPacket(null);
    axios.get(API+'/notifications/reminders/preferences',{signal:ctl.signal}).then(({data})=>{
      if(!ctl.signal.aborted&&mounted.current&&ticket===generation.current){
        if(!valid(data))throw Error('Unexpected reminder preference response');
        setPacket(data);
      }
    }).catch(e=>{if(!ctl.signal.aborted&&mounted.current&&ticket===generation.current)setError(apiErrorMessage(e,'Could not load reminder preferences.'));});
    return()=>{mounted.current=false;ctl.abort();};
  },[retry]);
  const save=async(category,enabled)=>{
    if(lock.current||!mounted.current||!packet||enabled&&!packet.available)return;
    lock.current=true;setBusy(category);setError('');
    onMutationStart?.();
    const ticket=++generation.current;
    let confirmed=false;
    try{
      const {data}=await axios.put(API+'/notifications/reminders/preferences',{category,enabled});
      if(!valid(data)||data.categories[category]!==enabled)throw Error('Reminder preference was not confirmed.');
      confirmed=true;
      if(mounted.current&&ticket===generation.current)setPacket(data);
    }catch(e){if(mounted.current&&ticket===generation.current)setError(apiErrorMessage(e,enabled?'Could not enable reminders. Retry.':'Could not confirm that reminders were disabled. Retry.'));}
    finally{
      lock.current=false;
      onMutationSettled?.(confirmed);
      if(mounted.current&&ticket===generation.current)setBusy(null);
    }
  };
  return <section aria-label="Repeat-service reminders" data-testid="reminder-preferences" className="rounded-lg border border-slate-700 p-3 mt-3 space-y-2">
    <h3 className="text-sm font-semibold">Repeat-service reminders</h3>
    <p className="text-xs text-slate-300">Optional in-app reminders 30 days after a completed, confirmed service. No SMS or push notifications.</p>
    {error&&<p role="alert" className="text-xs text-amber-200">{error}{!packet&&<button type="button" className="underline ml-1" onClick={()=>setRetry(n=>n+1)}>Retry</button>}</p>}
    {!packet&&!error?<p role="status" className="text-xs">Loading preferences…</p>:packet&&<>
      {!packet.available&&<p className="text-xs text-slate-400">New reminders are currently unavailable. You can turn off any previous preference.</p>}
      {Object.entries(LABELS).map(([category,label])=><div key={category} className="flex items-center justify-between gap-2">
        <span className="text-sm">{label}<span className="block text-xs text-slate-400">{packet.categories[category]?'On':'Off'}</span></span>
        <button type="button" data-testid={'reminder-toggle-'+category} aria-label={(packet.categories[category]?'Turn off ':'Opt in to ')+label+' reminders'} disabled={busy!==null||(!packet.categories[category]&&!packet.available)}
          onClick={()=>save(category,!packet.categories[category])} className="min-h-[44px] px-3 text-xs rounded border border-slate-500 disabled:opacity-50">{busy===category?'Saving…':packet.categories[category]?'Turn off':'Opt in'}</button>
      </div>)}
    </>}
  </section>;
}
