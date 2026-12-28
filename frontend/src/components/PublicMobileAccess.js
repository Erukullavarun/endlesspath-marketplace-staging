import React,{useEffect,useRef,useState} from 'react';
import {Link,useNavigate} from 'react-router-dom';
import {useAuth} from '../context/AuthContext';
import {canonicalMobile,freshNonce} from '../lib/publicMobile';

// Code, phone and nonce are memory-only; the backend independently rate limits.
export default function PublicMobileAccess({initialPurpose='signin',onAccountSignIn}){
 const {publicBegin,publicVerify}=useAuth(),navigate=useNavigate();
 const [purpose,setPurpose]=useState(initialPurpose);
 const [phone,setPhone]=useState(''),[name,setName]=useState(''),[email,setEmail]=useState('');
 const [consent,setConsent]=useState(false),[code,setCode]=useState('');
 const [attempt,setAttempt]=useState(null),[busy,setBusy]=useState(false);
 const [notice,setNotice]=useState(''),[uncertain,setUncertain]=useState(false);
 const lock=useRef(false),tries=useRef(0),request=useRef(null);
 useEffect(()=>()=>request.current?.abort(),[]);
 const changePurpose=next=>{if(lock.current||attempt||uncertain)return;setPurpose(next);setConsent(false);setNotice('');setCode('');};
 const submit=async e=>{
  e.preventDefault();if(lock.current||uncertain)return;
  if(attempt&&(tries.current>=3||Date.now()>=attempt.expiresAt)){setNotice('This verification request expired or reached its attempt limit. Contact support if needed.');return;}
  const normalized=canonicalMobile(phone);
  if(!attempt&&(!normalized||!consent)){setNotice('Enter a valid Indian mobile number and confirm SMS consent.');return;}
  lock.current=true;setBusy(true);setNotice('');
  const controller=new AbortController();request.current=controller;
  try{
   if(!attempt){
    const nonce=freshNonce(),data=await publicBegin(purpose,normalized,nonce,controller.signal);
    setAttempt({phone:normalized,nonce,id:data.challenge_id,expiresAt:Date.now()+data.expires_in*1000});setConsent(false);tries.current=0;
   }else{
    if(!/^\d{6}$/.test(code))return;
    tries.current++;const fields={phone:attempt.phone,client_nonce:attempt.nonce,challenge_id:attempt.id,code};
    if(purpose==='signup')Object.assign(fields,{full_name:name.trim(),email:email.trim()});
    await publicVerify(purpose,fields,controller.signal);
    setPhone('');setCode('');setName('');setEmail('');setAttempt(null);
    navigate(new URLSearchParams(window.location.search).get('next')==='account-deletion'?'/account-deletion':'/customer/dashboard',{replace:true});
   }
  }catch{
   if(controller.signal.aborted)return;
   if(!attempt){setUncertain(true);setNotice('We could not confirm your verification request. No additional SMS will be requested automatically. Wait for any existing message or contact support.');}
   else{setCode('');setNotice('Unable to verify this account. Check the code or contact support.');}
  }finally{lock.current=false;if(!controller.signal.aborted)setBusy(false);}
 };
 const restart=()=>{if(lock.current)return;setAttempt(null);setCode('');setPhone('');setConsent(false);setName('');setEmail('');setNotice('');setUncertain(false);tries.current=0;};
 return <div className="role-auth-shell"><section className="glass-card role-auth-card" data-testid="public-mobile-panel">
  <img className="auth-mark" src="/brand/endless-path-app-icon.svg" alt="Endless Path"/>
  <h2 className="text-3xl font-heading font-bold mb-4">{attempt?'Verify your mobile number':purpose==='signup'?'Create your account':'Welcome back'}</h2>
  <p className="auth-intro">Book home services with your mobile number.</p>
  {!attempt&&!uncertain&&<div role="group" aria-label="Account access" className="auth-phone-tabs flex gap-2 mb-4">
   <button type="button" className={purpose==='signin'?'btn-primary flex-1':'btn-secondary flex-1'} disabled={busy} aria-pressed={purpose==='signin'} onClick={()=>changePurpose('signin')}>Sign in</button>
   <button type="button" className={purpose==='signup'?'btn-primary flex-1':'btn-secondary flex-1'} disabled={busy} aria-pressed={purpose==='signup'} onClick={()=>changePurpose('signup')}>Create account</button></div>}
  <form className="auth-form space-y-4" onSubmit={submit}>
   {!attempt?<><div><label htmlFor="public-mobile">Mobile number</label><input id="public-mobile" data-testid="public-mobile-input" type="tel" inputMode="tel" autoComplete="tel" placeholder="+91 mobile number" maxLength={40} required value={phone} disabled={busy||uncertain} onChange={e=>{setPhone(e.target.value);setConsent(false);}} className="w-full border rounded-lg p-3"/></div>
   <label className="flex gap-2 items-start"><input type="checkbox" data-testid="public-mobile-consent" required checked={consent} disabled={busy||uncertain} onChange={e=>setConsent(e.target.checked)}/>I request an SMS verification code for this mobile number.</label></>:
   <><p>If eligible, a verification code will arrive by SMS. Never share it.</p><div><label htmlFor="public-code">Verification code</label><input id="public-code" data-testid="public-mobile-code" type="text" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required disabled={busy} value={code} onChange={e=>setCode(e.target.value.replace(/[^0-9]/g,'').slice(0,6))} className="w-full border rounded-lg p-3"/></div>
   {purpose==='signup'&&<><div><label htmlFor="public-name">Full name</label><input id="public-name" data-testid="public-mobile-name" autoComplete="name" maxLength={100} required disabled={busy} value={name} onChange={e=>setName(e.target.value)} className="w-full border rounded-lg p-3"/></div><div><label htmlFor="public-email">Contact email (not verified)</label><input id="public-email" data-testid="public-mobile-email" type="email" autoComplete="email" maxLength={254} required disabled={busy} value={email} onChange={e=>setEmail(e.target.value)} className="w-full border rounded-lg p-3"/><small>Email is not a recovery credential.</small></div></>}</>}
   {notice&&<p role="alert" data-testid="public-mobile-notice">{notice}</p>}
   <button type="submit" data-testid="public-mobile-submit" disabled={busy||uncertain||(!attempt&&(!consent||!canonicalMobile(phone)))||(attempt&&(!/^\d{6}$/.test(code)||tries.current>=3))} className="w-full btn-primary">{busy?'Please wait...':attempt?'Verify code':'Request SMS code'}</button>
  </form>
  {(attempt||uncertain)&&<button className="btn-secondary w-full mt-3" type="button" disabled={busy} onClick={restart}>Start a new request</button>}
  <p className="mt-4 text-sm">Changed your number or cannot access SMS? <Link to="/privacy" className="underline">Recovery and privacy help</Link>. Do not share your verification code.</p>
  {onAccountSignIn&&!attempt&&!uncertain&&<button type="button" className="btn-secondary w-full mt-3" disabled={busy} onClick={onAccountSignIn}>Staff / existing account sign-in</button>}
 </section></div>;
}
