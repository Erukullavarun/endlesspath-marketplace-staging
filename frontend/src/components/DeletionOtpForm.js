import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,apiErrorMessage} from '../context/AuthContext';
import {canonicalMobile,freshNonce,MOBILE_CONSENT,validChallenge} from '../lib/publicMobile';
import {getPublicRiskClient} from '../lib/publicRiskClient';

// Fresh proof is scoped to this single operation. The server owns limits,
// canonical account and bearer binding; no OTP, token or nonce persists here.
export default function DeletionOtpForm({phone,requested,risk,onResult}){
 const [confirmed,setConfirmed]=useState(false),[code,setCode]=useState(''),[attempt,setAttempt]=useState(null),[busy,setBusy]=useState(false),[uncertain,setUncertain]=useState(false),[error,setError]=useState('');
 const lock=useRef(false),controller=useRef(null),tries=useRef(0),mounted=useRef(true);
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;controller.current?.abort();};},[]);
 const action=requested?'withdraw':'request',canonical=canonicalMobile(phone);
 async function submit(e){
  e.preventDefault();if(lock.current||uncertain||!confirmed||!canonical)return;
  if(attempt&&(tries.current>=3||Date.now()>=attempt.expiresAt||!/^\d{6}$/.test(code)))return;
  lock.current=true;setBusy(true);setError('');const abort=new AbortController();controller.current=abort;
  try{
   const client=getPublicRiskClient();if(!client?.configure(risk))throw new Error('Security verification unavailable');
   const data=attempt?{action,phone:canonical,client_nonce:attempt.nonce,challenge_id:attempt.id,code,confirmation:requested?'WITHDRAW_ACCOUNT_DELETION':'REQUEST_ACCOUNT_DELETION'}:
     {action,phone:canonical,client_nonce:freshNonce(),consent:true,consent_version:MOBILE_CONSENT};
   const risk_token=await client.acquire('deletion-'+action+(attempt?'-verify':'-begin'),data,abort.signal);
   if(abort.signal.aborted)return;
   if(attempt)tries.current++;
   const {data:response}=await axios.post(`${API}/auth/account-deletion/otp/${attempt?'verify':'begin'}`,{...data,risk_token},{signal:abort.signal});
   if(abort.signal.aborted||!mounted.current)return;
   if(!attempt){if(!validChallenge(response))throw new Error('SMS request not confirmed');setAttempt({nonce:data.client_nonce,id:response.challenge_id,expiresAt:Date.now()+response.expires_in*1000});setCode('');}
   else {if(response?.deletion_completed!==false||response?.finalisation_available!==false||response?.status!==(requested?'withdrawn':'requested'))throw new Error('Unable to confirm request');setCode('');onResult(response);}
  }catch(err){if(mounted.current&&!abort.signal.aborted){setCode('');if(!attempt)setUncertain(true);setError(apiErrorMessage(err,attempt?'Unable to verify this request. Wait for the latest code or contact support.':'SMS request not confirmed. No extra SMS is requested automatically.'));}}
  finally{lock.current=false;if(mounted.current&&!abort.signal.aborted)setBusy(false);}
 }
 if(!canonical)return <p role="alert">SMS verification is unavailable for this account. Contact support using the privacy information.</p>;
 return <form onSubmit={submit} className="space-y-4" data-testid="deletion-otp-form">
  <p className="text-sm">For your security, verify this specific request with a new SMS code sent to the verified mobile on your account.</p>
  <label className="flex gap-2"><input type="checkbox" required data-testid="deletion-otp-confirm" checked={confirmed} disabled={busy||!!attempt} onChange={e=>setConfirmed(e.target.checked)}/>{requested?'I want to withdraw my pending request and request a verification SMS.':'I want to request account deletion and request a verification SMS. This does not immediately delete my data.'}</label>
  {attempt&&<label className="block">Verification code<input className="w-full border p-3 rounded" data-testid="deletion-otp-code" type="text" autoComplete="one-time-code" inputMode="numeric" value={code} disabled={busy} onChange={e=>setCode(e.target.value.replace(/[^0-9]/g,'').slice(0,6))} required pattern="[0-9]{6}"/></label>}
  {error&&<p role="alert">{error}</p>}
  <button className="btn-secondary w-full" type="submit" data-testid="deletion-otp-submit" disabled={!confirmed||busy||uncertain||(attempt&&(!/^\d{6}$/.test(code)||tries.current>=3))}>{busy?'Please wait…':attempt?(requested?'Verify and withdraw request':'Verify and submit request'):'Request SMS code'}</button>
  {(attempt||uncertain)&&<button type="button" className="btn-secondary" disabled={busy} onClick={()=>{setAttempt(null);setCode('');setConfirmed(false);setUncertain(false);setError('');tries.current=0;}}>Start a new request</button>}
 </form>;
}
