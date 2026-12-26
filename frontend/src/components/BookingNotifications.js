import React, {useCallback,useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {Bell} from 'lucide-react';
import {toast} from 'sonner';
import {API} from '../context/AuthContext';
import ReminderPreferences from './ReminderPreferences';

// Mounted with identity key by Layout; data exists only while signed in.
// No Web Push, background requests, service worker, personal information or
// native permission prompts. Reads/acks are server scoped.
export default function BookingNotifications({role}) {
  const [rows,setRows]=useState([]);
  const [unread,setUnread]=useState(0);
  const [open,setOpen]=useState(false);
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  const [marking,setMarking]=useState(null);
  const [remindersOpen,setRemindersOpen]=useState(false);
  const [remindersAvailable,setRemindersAvailable]=useState(false);
  const muteReminders=useRef(false);
  const active=useRef(false);
  const current=useRef(null);
  const markingRef=useRef(false);
  const snapshot=useRef(null);
  const reload=useCallback(async()=>{
    if(!active.current||document.visibilityState==='hidden'||current.current)return;
    const controller=new AbortController();
    current.current=controller;
    try {
      const {data}=await axios.get(API+'/notifications',{signal:controller.signal});
      if(!active.current||controller.signal.aborted)return;
      if(!Array.isArray(data.items)||!Number.isInteger(data.unread_count))throw new Error('Unexpected notification response');
      // Baseline existing inbox on sign-in. Later newly observed unread IDs
      // get one foreground alert; refresh/retries do not repeat alerts.
      const old=snapshot.current;
      const allowed=data.capabilities?.reminders_available===true;
      setRemindersAvailable(allowed);
      if(!allowed)setRemindersOpen(false);
      const hideOptional=muteReminders.current||!allowed;
      const visibleItems=hideOptional?data.items.filter(row=>row.kind!=='service_reminder'):data.items;
      if(old) {
        const fresh=visibleItems.filter(row=>!row.read&&!old.has(row.id));
        if(fresh.length)toast.info(fresh.length===1?fresh[0].message:`${fresh.length} new booking notifications`);
      }
      // Retain already observed IDs even if a previous assignment drops out.
      const seen=new Set([...(old||[]),...visibleItems.map(row=>row.id)]);
      snapshot.current=new Set([...seen].slice(-2000));
      setRows(visibleItems);setUnread(hideOptional?visibleItems.filter(row=>!row.read).length:data.unread_count);setError('');
    } catch(e) {
      if(active.current&&!controller.signal.aborted) {
        setRows([]);setUnread(0);setRemindersAvailable(false);setRemindersOpen(false);setError('Notifications unavailable. Please retry.');
      }
    } finally {
      if(current.current===controller)current.current=null;
      if(active.current&&!controller.signal.aborted)setLoading(false);
    }
  },[]);
  useEffect(()=>{
    active.current=true;
    reload();
    const timer=setInterval(reload,30000);
    const abortCurrent=()=>{current.current?.abort();current.current=null;};
    const deactivate=()=>{active.current=false;abortCurrent();};
    const visibility=()=>{
      if(document.visibilityState==='hidden')abortCurrent();
      else reload();
    };
    // The booking screen emits this only after the server confirms a committed
    // booking. Do not trust event payloads or create a local inbox item. Replace
    // an earlier in-flight snapshot that may predate the committed booking.
    const bookingConfirmed=()=>{
      if(!active.current||document.visibilityState==='hidden')return;
      abortCurrent();
      reload();
    };
    const logout=()=>{
      deactivate();snapshot.current=null;
      muteReminders.current=false;setRows([]);setUnread(0);setOpen(false);setRemindersOpen(false);setRemindersAvailable(false);setError('');
    };
    document.addEventListener('visibilitychange',visibility);
    window.addEventListener('endlesspath:logout',logout);
    window.addEventListener('endlesspath:booking-confirmed',bookingConfirmed);
    return()=>{
      deactivate();clearInterval(timer);
      document.removeEventListener('visibilitychange',visibility);
      window.removeEventListener('endlesspath:logout',logout);
      window.removeEventListener('endlesspath:booking-confirmed',bookingConfirmed);
    };
  },[reload]);
  function reminderMutationStart(){
    if(!active.current)return;
    muteReminders.current=true;
    current.current?.abort();current.current=null;
    const remaining=rows.filter(row=>row.kind!=='service_reminder');
    setRows(remaining);setUnread(remaining.filter(row=>!row.read).length);
  }
  function reminderMutationSettled(ok){
    if(!active.current)return;
    // A failed opt-out shows an error and hides optional reminders locally
    // until the request can be retried. Never claim server consent changed.
    if(!ok)return;
    muteReminders.current=false;
    current.current?.abort();current.current=null;
    reload();
  }
  async function markRead(id){
    if(markingRef.current||!active.current)return;
    markingRef.current=true;setMarking(id);
    try {
      await axios.post(API+'/notifications/'+encodeURIComponent(id)+'/read');
      if(!active.current)return;
      // Discard a possibly stale in-flight response after the ack.
      current.current?.abort();current.current=null;
      await reload();
    } catch(e) {
      if(active.current){setRows([]);setUnread(0);setError('Could not mark read. Please retry.');}
    } finally {
      markingRef.current=false;if(active.current)setMarking(null);
    }
  }
  return <div className="relative mx-2 text-slate-100" data-testid="booking-notifications">
    <button type="button" aria-label={'Notifications, '+unread+' unread'} aria-expanded={open}
      onClick={()=>{setOpen(!open);if(!open)reload();}} className="relative rounded-lg p-2 bg-slate-800 text-white hover:bg-slate-700" title="Notifications">
      <Bell size={21} aria-hidden="true"/>
      {unread>0&&<span aria-hidden="true" className="absolute -top-1 -right-1 bg-red-600 text-white rounded-full min-w-[18px] px-1 text-xs font-semibold">{unread}</span>}
    </button>
    {open&&<section aria-label="Booking notifications" className="fixed left-3 right-3 top-20 md:absolute md:left-auto md:right-0 md:top-12 md:w-[22rem] max-h-[65vh] overflow-auto bg-slate-950 border border-slate-700 rounded-lg p-3 shadow-xl z-[80]">
      <div className="flex justify-between items-center mb-2"><h2 className="font-semibold">Notifications</h2><button onClick={()=>setOpen(false)} className="text-sm underline">Close</button></div>
      <p className="text-xs text-slate-400 mb-2">Recent booking updates · latest 50, up to 30 days</p>
      {loading?<p role="status">Loading…</p>:error?<p role="alert" className="text-sm text-red-300">{error} <button onClick={reload} className="underline">Retry</button></p>:rows.length===0?<p className="text-sm">No recent notifications.</p>:
      <ul className="space-y-2">{rows.map(row=><li key={row.id} className={'p-2 border rounded '+(row.read?'border-slate-800':'border-cyan-600')} data-testid="booking-notification-row">
        <div className="font-medium">{row.message}{!row.read&&<span className="ml-2 text-xs text-cyan-300">Unread</span>}</div>
        <p className="text-xs text-slate-400">{new Date(row.at).toLocaleString()}</p>
        {!row.read&&<button disabled={marking!==null} type="button" onClick={()=>markRead(row.id)} className="mt-2 text-xs underline">{marking===row.id?'Saving…':'Mark read'}</button>}
      </li>)}</ul>}
      {role==='customer'&&remindersAvailable&&<><button type="button" aria-expanded={remindersOpen} data-testid="open-reminder-preferences" className="block mt-3 text-sm underline" onClick={()=>setRemindersOpen(v=>!v)}>Repeat-service reminders</button>
      {remindersOpen&&<ReminderPreferences onMutationStart={reminderMutationStart} onMutationSettled={reminderMutationSettled}/>}</>}
      <a className="text-sm underline block mt-3" href={role==='admin'?'/admin/bookings':role==='provider'?'/provider/bookings':'/customer/bookings'}>Open bookings</a>
    </section>}
  </div>
}
