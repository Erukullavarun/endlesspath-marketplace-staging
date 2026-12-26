import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import { API, apiErrorMessage } from '../context/AuthContext';
import { Button } from './ui/button';
import { toast } from 'sonner';
import { providerMayShare } from '../lib/partnerAccess';
import { createForegroundTracker,LIVE_STATES,PIN_STATES,positionPayload,pointIsFresh,distanceKm,visibleForeground } from '../lib/foregroundTracking';
import {isConnectedGpsQa} from '../lib/connectedGpsQa';

const locationText=point=>`${Number(point.latitude).toFixed(6)}, ${Number(point.longitude).toFixed(6)}`;
const endpoint=(id,suffix)=>`${API}/bookings/${encodeURIComponent(id)}/${suffix}`;

export function CustomerJobPin({booking,refresh}){
  const [consent,setConsent]=useState(false),[busy,setBusy]=useState(false);
  const generation=useRef(0),active=booking.assigned_provider_available===true&&PIN_STATES.includes(booking.status)&&booking.foreground_tracking_allowed===true&&!booking.location_sharing_blocked&&Boolean(booking.provider_id);
  useEffect(()=>{const invalidate=()=>{generation.current++;};const cancel=()=>{invalidate();setBusy(false);};const hidden=()=>{if(!visibleForeground())cancel();};document.addEventListener('visibilitychange',hidden);window.addEventListener('endlesspath:logout',cancel);return()=>{invalidate();document.removeEventListener('visibilitychange',hidden);window.removeEventListener('endlesspath:logout',cancel);};},[]);
  useEffect(()=>{generation.current++;setBusy(false);setConsent(false);},[active,booking.provider_id]);
  const save=()=>{
    if(!active||!consent||!visibleForeground()||busy)return;
    if(!navigator.geolocation){toast.error('Location is unavailable');return;}
    const g=++generation.current;setBusy(true);
    try{navigator.geolocation.getCurrentPosition(async position=>{
      if(g!==generation.current||!visibleForeground())return;
      try{const data=positionPayload(position);await axios.put(endpoint(booking.id,'job-pin'),{...data,expected_provider_id:booking.provider_id});if(g===generation.current){setConsent(false);await refresh();toast.success('Job pin saved for this booking');}}
      catch(error){if(g===generation.current)toast.error(apiErrorMessage(error,error?.message||'Unable to save the job pin'));}
      finally{if(g===generation.current)setBusy(false);}
    },()=>{if(g===generation.current){setBusy(false);toast.error('Location permission or GPS unavailable');}},{enableHighAccuracy:true,timeout:10000,maximumAge:0});}
    catch{if(g===generation.current){setBusy(false);toast.error('Location unavailable');}}
  };
  const remove=async()=>{generation.current++;setBusy(true);try{await axios.delete(endpoint(booking.id,'job-pin'));await refresh();toast.success('Job pin removed');}catch(error){toast.error(apiErrorMessage(error,'Unable to remove the job pin'));}finally{setBusy(false);}};
  if(!active)return null;
  return <section className="mt-3 rounded border border-slate-700 p-3 text-sm" data-testid="customer-job-pin">
    <h4 className="font-bold">Optional job location pin</h4><p className="mt-1 text-slate-300">Save this device's current GPS only if you are at the actual service address. This is one fixed pin for your currently assigned partner, not customer live tracking. If the partner changes, share again only with fresh consent. The written service address remains separate.</p>
    <label className="flex items-start gap-2 my-3"><input type="checkbox" checked={consent} disabled={busy} onChange={e=>setConsent(e.target.checked)} />I agree to share this job pin with the assigned partner after acceptance.</label>
    <div className="flex flex-wrap gap-2"><Button type="button" disabled={!consent||busy} onClick={save}>Save current GPS as job pin</Button>{booking.customer_job_pin&&<Button type="button" disabled={busy} onClick={remove}>Remove job pin</Button>}</div>
  </section>;
}

export function LiveProviderTracking({booking,refresh,disabled=false}){
  const [consent,setConsent]=useState(false),[state,setState]=useState({active:false,message:''});
  const tracker=useRef(null),mounted=useRef(false),refreshRef=useRef(refresh),active=providerMayShare(booking)&&LIVE_STATES.includes(booking.status)&&booking.foreground_tracking_allowed===true;
  refreshRef.current=refresh;
  useEffect(()=>{
    mounted.current=true;
    const api={start:async()=> (await axios.post(endpoint(booking.id,'live-location/start'),{consent:true,precision:'precise'},{timeout:10000})).data,point:(session_id,payload)=>axios.put(endpoint(booking.id,'live-location'),{...payload,session_id},{timeout:10000}),stop:async session_id=>{await axios.delete(endpoint(booking.id,'live-location'),{data:{session_id},timeout:10000});if(mounted.current)await refreshRef.current();}};
    const controller=createForegroundTracker({geo:navigator.geolocation,api,onState:next=>{if(mounted.current){setState(next);if(!next.active)setConsent(false);}}});tracker.current=controller;
    const onHidden=()=>{if(!visibleForeground()&&controller.isRunning())void controller.stop('Stopped when this screen went into the background.');};
    const onExit=()=>{if(controller.isRunning())void controller.stop('Tracking stopped; screen or session closed.');};
    const onStorage=event=>{if(event.key==='token'&&!event.newValue)onExit();};
    document.addEventListener('visibilitychange',onHidden);window.addEventListener('pagehide',onExit);window.addEventListener('endlesspath:logout',onExit);window.addEventListener('storage',onStorage);
    return()=>{mounted.current=false;document.removeEventListener('visibilitychange',onHidden);window.removeEventListener('pagehide',onExit);window.removeEventListener('endlesspath:logout',onExit);window.removeEventListener('storage',onStorage);void controller.stop('',false);tracker.current=null;};
  },[booking.id]);
  useEffect(()=>{if(!active&&tracker.current?.isRunning())void tracker.current.stop('Tracking stopped because the booking is no longer active.');},[active]);
  if(!active)return null;
  return <section className="mt-4 rounded border border-slate-700 p-3 text-sm" data-testid="provider-live-tracking">
    <h4 className="font-bold">Optional live GPS sharing</h4><p className="text-slate-300 mt-1">While this screen stays open, share a fresh device location about every 12 seconds for up to 30 minutes with only this booking's customer. No background tracking. GPS accuracy varies by device and surroundings.</p>
    <label className="flex items-start gap-2 my-3"><input type="checkbox" checked={consent} disabled={state.active} onChange={e=>setConsent(e.target.checked)}/>I agree to share my precise device GPS with this customer for this active booking.</label>
    <div className="flex flex-wrap gap-2"><Button disabled={!consent||state.active||disabled} onClick={()=>tracker.current?.start(consent)}>Start live GPS sharing</Button><Button disabled={!state.active} onClick={()=>tracker.current?.stop('Stopped sharing')}>Stop live GPS sharing</Button></div>
    <p role="status" className="text-xs mt-2 text-slate-300">{state.message||(isConnectedGpsQa()?'Live tracking is off. Arm foreground GPS in the private Android QA header first.':'Live tracking is off. Manual approximate sharing remains available separately.')}</p>
  </section>;
}

function RelativeView({pin,point}){
  const km=distanceKm(pin,point);if(km===null)return null;
  const dy=point.latitude-pin.latitude, dx=(point.longitude-pin.longitude)*Math.cos(pin.latitude*Math.PI/180), length=Math.sqrt(dx*dx+dy*dy), scale=length===0?0:45/length;
  const x=75+dx*scale,y=68-dy*scale;
  return <div className="mt-3"><svg viewBox="0 0 150 135" className="w-full max-w-[220px] rounded border border-slate-700 bg-slate-950" role="img" aria-label="Relative position of partner and job pin; not a street map"><line x1="75" y1="68" x2={x} y2={y} stroke="#94a3b8" strokeDasharray="3 3"/><circle cx="75" cy="68" r="6" fill="#34d399"/><circle cx={x} cy={y} r="5" fill="#38bdf8"/><text x="7" y="124" fontSize="7" fill="#cbd5e1">Green: job pin · Blue: partner</text></svg><p className="text-xs text-slate-300 mt-2">Approx. {km<1?`${Math.round(km*1000)} m`:`${km.toFixed(1)} km`} straight-line distance. Relative diagram only; not a road map or ETA.</p></div>;
}

export function LiveLocationReadout({pin,point,status,showLive=false,showPin=false}){
  const [now,setNow]=useState(Date.now());
  useEffect(()=>{if(!point||!showLive)return;setNow(Date.now());const timer=setInterval(()=>setNow(Date.now()),5000);return()=>clearInterval(timer);},[point,showLive]);
  const live=showLive&&LIVE_STATES.includes(status)&&pointIsFresh(point,now);
  const displayPin=showPin&&pin&&(PIN_STATES.includes(status));
  if(!live&&!displayPin&&!(showLive&&LIVE_STATES.includes(status)))return null;
  return <div className="mt-3 space-y-2 text-sm" data-testid="live-location-readout">
    {displayPin&&<p className="text-emerald-300">Consented job pin: {locationText(pin)} · device accuracy about {Math.round(pin.accuracy_m)} m</p>}
    {live?<><p className="text-cyan-300">Partner's latest GPS: {locationText(point)} · device accuracy about {Math.round(point.accuracy_m)} m · updated {new Date(point.updated_at).toLocaleTimeString()}</p>{displayPin&&<RelativeView pin={pin} point={point}/>}</>:showLive&&LIVE_STATES.includes(status)&&<p className="text-slate-300">No fresh live GPS update. The partner may be offline or may have stopped sharing.</p>}
  </div>;
}
