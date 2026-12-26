import {useCallback,useEffect,useState} from 'react';
import axios from 'axios';
import {API} from '../context/AuthContext';

// Positive server response only. A missing endpoint, malformed boolean, production,
// unauthorized user or network failure is disabled, never a guessed feature flag.
export const isQaDispatchEnabled=data=>data?.enabled===true&&data?.environment==='qa';
export function useQaDispatch(user){
  const allowed=!!user?.id&&['customer','provider'].includes(user?.role);
  const identity=allowed?`${user.role}:${user.id}`:null;
  const [result,setResult]=useState({identity:null,enabled:false});
  useEffect(()=>{
    const controller=new AbortController();setResult({identity,enabled:false});
    if(identity){axios.get(`${API}/dispatch/capability`,{signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted)setResult({identity,enabled:isQaDispatchEnabled(data)});
    }).catch(()=>{if(!controller.signal.aborted)setResult({identity,enabled:false});});}
    return()=>controller.abort();
  },[identity]);
  const disable=useCallback(()=>setResult({identity,enabled:false}),[identity]);
  return {enabled:!!identity&&result.identity===identity&&result.enabled===true,disable,identity};
}
const fingerprint=payload=>JSON.stringify([payload.service_id,payload.scheduled_date,payload.notes??null,payload.service_address??null]);
export function dispatchIntent(previous,userId,payload,generate=()=>window.crypto.randomUUID()){
  const keyFingerprint=fingerprint(payload);
  if(previous&&previous.userId===userId){
    if(previous.fingerprint!==keyFingerprint)throw Error('The earlier dispatch request may still exist. Check My Bookings before sending changed details.');
    return previous;
  }
  const key=generate();
  if(typeof key!=='string'||!(/^[A-Za-z0-9_-]{16,128}$/).test(key))throw Error('Unable to create a dispatch request key.');
  return {userId,fingerprint:keyFingerprint,key};
}
export function unpaidRequestPayload(payload,{matched=false,enabled=false,manual=false,key}={}){
  if(matched===true){
    if(!enabled||manual===true||typeof key!=='string'||!(/^[A-Za-z0-9_-]{16,128}$/).test(key))throw Error('Matched dispatch is unavailable; do not submit a different booking automatically.');
    return {...payload,allow_partner_reassignment:false,dispatch_preference:'matched_partners',dispatch_request_key:key};
  }
  return {...payload,allow_partner_reassignment:manual===true};
}
const DISPATCH_STATES={awaiting_partner:'Searching eligible partners',no_available_partner:'No partner available',expired:'Offers expired',cancelled:'Cancelled'};
export const matchedBooking=booking=>booking?.dispatch_preference==='matched_partners';
export function dispatchStateLabel(booking){
  if(!matchedBooking(booking))return null;
  if(booking.dispatch_state==='assigned')return null; // Normal booking lifecycle once server assigns.
  return DISPATCH_STATES[booking.dispatch_state]||'Matching status unavailable';
}
export function bookingProviderLabel(booking){
  if(!matchedBooking(booking))return booking.provider_name||'Not available';
  if(booking.dispatch_state==='assigned'||booking.dispatch_state==='cancelled')return booking.provider_name||'Provider not assigned';
  return 'Not assigned yet';
}
export function dispatchResultConfirmed(data){return typeof data?.id==='string'&&matchedBooking(data)&&['awaiting_partner','no_available_partner','expired','assigned','cancelled'].includes(data.dispatch_state);}
const text=v=>typeof v==='string'&&v.trim().length>0;
function date(value){if(!text(value)||!/(?:Z|[+-]\d{2}:\d{2})$/i.test(value))return null;const instant=new Date(value);return Number.isFinite(instant.getTime())?instant:null;}
const OFFSET=330*60*1000,DAY=86400000;
export function toIstInput(value){const instant=date(value);return instant?new Date(instant.getTime()+OFFSET).toISOString().slice(0,16):'';}
export function fromIstInput(value){
  if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value))return null;
  const parsed=new Date(value+'+05:30');if(!Number.isFinite(parsed.getTime())||toIstInput(parsed.toISOString())!==value)return null;
  return parsed.toISOString();
}
export function preferencePayload(accepting,windows,now=Date.now()){
  if(accepting!==true)return {accepting_requests:false,availability:[]};
  if(!Array.isArray(windows)||!windows.length||windows.length>20)throw Error('Provide 1–20 availability windows to receive matched offers.');
  const availability=windows.map(w=>{
    const start=fromIstInput(w.start),end=fromIstInput(w.end);
    if(!start||!end||Date.parse(start)>=Date.parse(end)||Date.parse(end)<=now||Date.parse(end)-Date.parse(start)>31*DAY||Date.parse(end)>now+90*DAY)throw Error('Use ordered availability windows ending in the next 90 days, maximum 31 days each (IST).');
    return {start,end};
  });
  return {accepting_requests:true,availability};
}
export function validatePreferences(data){
  if(typeof data?.accepting_requests!=='boolean'||!Array.isArray(data.availability)||data.availability.length>20||data.availability.some(w=>!date(w?.start)||!date(w?.end)||Date.parse(w.start)>=Date.parse(w.end)))throw Error('Dispatch preferences could not be verified.');
  return {accepting_requests:data.accepting_requests,availability:data.availability.map(({start,end})=>({start,end}))};
}
export function redactOffers(data){
  if(!Array.isArray(data))throw Error('Offer inbox response could not be verified.');
  const seen=new Set();return data.map(o=>{
    if(!o||!text(o.booking_id)||!text(o.offer_id)||seen.has(o.offer_id)||!Number.isInteger(o.expected_version)||o.expected_version<0||o.expected_version>100||!text(o.service_title)||!text(o.category)||!text(o.description)||!text(o.service_zone)||typeof o.price!=='number'||!Number.isFinite(o.price)||o.price<0||!Number.isInteger(o.duration_minutes)||o.duration_minutes<=0||o.duration_minutes>1440||!date(o.scheduled_date)||!date(o.expires_at))throw Error('Offer inbox response could not be verified.');
    seen.add(o.offer_id);
    // No customer address, name, notes, telephone, identity, tracking ID or competitor data is retained/rendered.
    const {booking_id,offer_id,expected_version,service_title,category,description,price,duration_minutes,service_zone,scheduled_date,expires_at}=o;
    return {booking_id,offer_id,expected_version,service_title,category,description,price,duration_minutes,service_zone,scheduled_date,expires_at};
  });
}
