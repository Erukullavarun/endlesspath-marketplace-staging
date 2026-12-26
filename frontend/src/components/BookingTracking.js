import React, {useCallback, useEffect, useRef, useState} from 'react';
import axios from 'axios';
import {API, apiErrorMessage} from '../context/AuthContext';
import {Button} from './ui/button';
import {toast} from 'sonner';
import {LiveLocationReadout,LiveProviderTracking} from "./LiveBookingLocation";
import {isConnectedGpsQa} from "../lib/connectedGpsQa";
import {providerMayShare} from '../lib/partnerAccess';
import {paymentLabel} from './OperationsQueue';

const labels = {pending:'Requested', accepted:'Accepted', on_the_way:'On the way', in_progress:'In progress', completed:'Completed', rejected:'Rejected', cancelled:'Cancelled'};
export const statusLabel = value => labels[value] || value;
export function BookingTimeline({booking, showLocation=false, showPayment=true, showJobPin=false}) {
  const events=booking.timeline || [];
  return <section className="mt-4 border-t border-slate-800 pt-3 text-sm" data-testid="booking-tracking">
    <p className="font-semibold">Tracking: {booking.tracking_reference || booking.id}</p>
    {booking.partner_assigned_by_admin===true&&<p className="text-xs text-violet-300 font-medium mt-1" data-testid="assigned-by-endless-path">Assigned by Endless Path</p>}
    {showPayment && <p>Payment: {paymentLabel(booking)}{booking.price != null ? ' · ₹'+booking.price : ''}</p>}
    {booking.service_address && <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">Service address: {booking.service_address}</p>}
    <ol className="mt-2 space-y-1" aria-label="Booking timeline">
      {events.map((event,i)=><li key={i} className="text-slate-300">{statusLabel(event.status)} · {new Date(event.at).toLocaleString()}</li>)}
    </ol>
    <LiveLocationReadout pin={booking.customer_job_pin} point={booking.provider_live_location} status={booking.status} showLive={showLocation} showPin={showJobPin}/>
    {showLocation && booking.provider_location && <p className="mt-3 text-cyan-300">Provider shared approximate location: {booking.provider_location.latitude}, {booking.provider_location.longitude} · updated {new Date(booking.provider_location.updated_at).toLocaleTimeString()}</p>}
  </section>;
}

export function useBookingFeed(role) {
  const [bookings,setBookings]=useState([]);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const busy=useRef(false);
  const mounted=useRef(false);
  const refresh=useCallback(async () => {
    if (busy.current) return;
    busy.current=true;
    try {
      const data=(await axios.get(`${API}/bookings/${role}/me`)).data;
      if(!mounted.current) return;
      setBookings(data);setError('');
    } catch(error) {if(mounted.current) setError(apiErrorMessage(error,'Unable to load bookings'));}
    finally {busy.current=false;if(mounted.current)setLoading(false);}
  },[role]);
  useEffect(()=>{
    mounted.current=true;
    refresh();
    const foregroundRefresh=()=>{if(document.visibilityState!=='hidden')void refresh();};
    const timer=setInterval(foregroundRefresh,15000);
    document.addEventListener('visibilitychange',foregroundRefresh);
    return ()=>{mounted.current=false;clearInterval(timer);document.removeEventListener('visibilitychange',foregroundRefresh);};
  },[refresh]);
  return {bookings,loading,error,refresh};
}

export function ProviderLocation({booking,refresh}) {
  const [busy,setBusy]=useState(false);
  const allowed=providerMayShare(booking), nativeGpsQa=isConnectedGpsQa(), active=useRef(false), generation=useRef(0);
  active.current=allowed;
  useEffect(()=>{
    generation.current++;active.current=allowed;setBusy(false);
    const invalidate=()=>{generation.current++;setBusy(false);};
    const revoke=()=>{active.current=false;generation.current++;};
    const onLogout=()=>{revoke();setBusy(false);};
    const onHidden=()=>{if(document.visibilityState==='hidden')invalidate();};
    window.addEventListener('endlesspath:logout',onLogout);
    document.addEventListener('visibilitychange',onHidden);
    return ()=>{revoke();window.removeEventListener('endlesspath:logout',onLogout);document.removeEventListener('visibilitychange',onHidden);};
  },[booking.id,allowed]);
  const share=()=>{
    if(nativeGpsQa||!active.current||busy||document.visibilityState==='hidden')return;
    const g=++generation.current;
    if(!navigator.geolocation) {toast.error('Location is unavailable');return;}
    setBusy(true);
    navigator.geolocation.getCurrentPosition(async position=>{
      if(!active.current||g!==generation.current||document.visibilityState==='hidden')return;
      try {
        await axios.put(`${API}/bookings/${booking.id}/location`,{
          latitude:position.coords.latitude,longitude:position.coords.longitude,consent:true});
        if(active.current&&g===generation.current){toast.success('Approximate location shared with this customer');await refresh();}
      } catch(error){toast.error(apiErrorMessage(error,'Unable to share location'));}
      finally {if(g===generation.current)setBusy(false);}
    },()=>{if(g===generation.current){toast.error('Location permission not available');setBusy(false);}},{enableHighAccuracy:false,timeout:10000,maximumAge:60000});
  };
  const stop=async()=>{
    if(nativeGpsQa||!active.current||busy)return;
    setBusy(true);
    try {await axios.delete(`${API}/bookings/${booking.id}/location`);await refresh();toast.success('Location sharing stopped');}
    catch(error){toast.error(apiErrorMessage(error,'Unable to stop sharing'));}
    finally{setBusy(false);}
  };
  if(!allowed||(nativeGpsQa&&booking.foreground_tracking_allowed!==true)) return null;
  return <div className="my-3 p-3 border border-slate-700 rounded">
    {!nativeGpsQa&&<>
    <p className="text-sm mb-2">Optional: share your approximate current location with only this booking's customer. No background tracking.</p>
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={share}>Share my current location</Button>
      {booking.provider_location && <Button disabled={busy} onClick={stop}>Stop sharing</Button>}
    </div>
    </>}
    <LiveProviderTracking booking={booking} refresh={refresh} disabled={busy}/>
  </div>;
}
