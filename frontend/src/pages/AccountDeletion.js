import React, { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { Link } from 'react-router-dom';
import { useAuth, API, apiErrorMessage } from '../context/AuthContext';
import DeletionOtpForm from '../components/DeletionOtpForm';

const descriptions = {
  active_booking: 'Open booking(s) still need resolution.',
  unresolved_cash_record: 'An unresolved cash statement or dispute still needs support review.',
  unresolved_checkout: 'Checkout(s) are not yet reconciled.',
  unresolved_live_checkout: 'A real checkout remains unreconciled.',
  live_payment_reconciliation: 'Captured payment requires financial review before deletion.',
  unresolved_payment: 'Payment(s) are still unresolved.',
  payment_fulfilment_review: 'A payment may still need its purchased entitlement fulfilled.',
  active_subscription: 'An active subscription needs review.'
};

function Blockers({ known = [] }) {
  return <section className="rounded-lg border border-slate-700 p-4" aria-label="Known obligations">
    <h2 className="font-semibold text-slate-100">Known obligations</h2>
    {known.length ? <ul className="list-disc ml-5 mt-2 text-amber-300 text-sm">{known.map(key => <li key={key}>{descriptions[key] || 'An obligation needs review.'}</li>)}</ul> : <p className="text-slate-400 text-sm mt-2">No automatically detected open obligations. Manual review is still required.</p>}
  </section>;
}

export function AccountDeletionPage() {
  const { user, loading } = useAuth();
  const [packet, setPacket] = useState(null);
  const [checking, setChecking] = useState(false);
  const [password, setPassword] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const userId=user?.id;
  const available=['customer','provider'].includes(user?.role);
  const identity=available&&userId?`${user.role}:${userId}`:null;
  const activeIdentity=useRef(identity), operation=useRef(0), savingLock=useRef(null);
  // Never render a previous account's state even for the render before
  // effects run. Ignore all responses that arrive after account change.
  activeIdentity.current=identity;
  const state=packet?.identity===identity?packet.data:null;
  const load=useCallback(async()=>{
    if(!identity||activeIdentity.current!==identity||savingLock.current!==null)return;
    const ticket=++operation.current;
    const current=()=>activeIdentity.current===identity&&operation.current===ticket;
    setChecking(true);setError('');
    try{
      const {data}=await axios.get(`${API}/auth/account-deletion`);
      if(current())setPacket({identity,data});
    }catch(err){
      if(current()){setPacket(null);setError(apiErrorMessage(err,'Unable to check request status. Please retry.'));}
    }finally{if(current())setChecking(false);}
  },[identity]);
  const invalidate=useCallback(()=>{operation.current++;},[]);
  useEffect(()=>{
    invalidate();savingLock.current=null;setPacket(null);setPassword('');setConfirmed(false);setError('');setChecking(false);setSaving(false);load();
    return invalidate;
  },[load,invalidate]);
  const requested=state?.status==='requested';
  const send=async e=>{
    e.preventDefault();
    if(savingLock.current!==null||saving||checking||!state||!confirmed||!password||!identity||activeIdentity.current!==identity)return;
    const ticket=++operation.current;
    const current=()=>activeIdentity.current===identity&&operation.current===ticket;
    savingLock.current=ticket;setSaving(true);setError('');
    const submissionPassword=password;
    setPassword('');setConfirmed(false);
    try{
      const path=requested?'/auth/account-deletion/withdraw':'/auth/account-deletion';
      const confirmation=requested?'WITHDRAW_ACCOUNT_DELETION':'REQUEST_ACCOUNT_DELETION';
      const {data}=await axios.post(`${API}${path}`,{password:submissionPassword,confirmation});
      if(current())setPacket({identity,data});
    }catch(err){
      if(current())setError(apiErrorMessage(err,'The request could not be confirmed. Refresh its status before retrying.'));
    }finally{
      if(savingLock.current===ticket)savingLock.current=null;
      if(current())setSaving(false);
    }
  };
  return <main className="min-h-screen px-4 py-8 pb-28 md:pb-12">
    <div className="glass-card max-w-xl mx-auto p-6 sm:p-9 space-y-5">
      <h1 className="text-3xl font-heading font-bold gradient-text">Request account deletion</h1>
      <p className="text-slate-300 text-sm">Use this page to submit a request from your Endless Path account. Submitting a request does not delete the account or its data. Deletion processing is not yet available; no completion date is promised.</p>
      <p className="text-sm"><Link to="/privacy" data-testid="deletion-privacy-link" className="underline text-emerald-300">Privacy policy review draft</Link></p>
      <p className="text-slate-300 text-sm">Bookings, payments and subscriptions that need settlement must be reviewed before deletion can be completed. Any retention of records must be based on an approved policy. The service currently retains all records while reviewing your request.</p>
      {loading ? <p role="status">Checking your session...</p> : !user ? <div className="space-y-3"><p>Sign in to the account you want to delete. We won’t look up or disclose account details without authentication.</p><Link to="/login?next=account-deletion" className="btn-primary inline-block" data-testid="delete-account-sign-in">Sign in to request deletion</Link><p className="text-xs text-slate-400">If you cannot sign in, see the <Link to="/privacy" className="underline">privacy information</Link> and existing general contact on the About page. A dedicated privacy support process still needs operator approval.</p></div> : !available ? <p>Administrator accounts require a separate reviewed process; self-service requests are unavailable.</p> : <>
        <button type="button" disabled={checking || saving} onClick={load} className="btn-secondary" data-testid="deletion-refresh">{checking ? 'Checking...' : 'Refresh request status'}</button>
        {error && <p role="alert" className="text-red-300 text-sm">{error}</p>}
        {state && !checking && <>
          <div role="status" data-testid="deletion-status" className="bg-slate-900 p-4 rounded-lg">
            {requested ? <><strong className="text-amber-300">Request recorded (not deleted)</strong><p className="text-slate-300 text-sm mt-2">Your account remains available for existing obligations. New commitments are paused while the request is pending. For providers, your public listings are hidden during the request. You can withdraw the request below.</p></> : state.status === 'withdrawn' ? <><strong>Request withdrawn</strong><p className="text-slate-300 text-sm mt-2">Your account has not been deleted. You may submit a new request.</p></> : <strong>No request recorded</strong>}
          </div>
          <Blockers known={state.known_blockers}/>
          {state.verification_method==='sms' ? (state.otp_available===true ? <DeletionOtpForm key={`${identity}:${requested}`} phone={user.phone} requested={requested} risk={state.risk} onResult={data=>{if(activeIdentity.current===identity)setPacket({identity,data});}}/> : <p role="alert">SMS re-verification is currently unavailable. Please use the privacy information for support. No deletion has been performed.</p>) : <form onSubmit={send} className="space-y-4">
            <label htmlFor="deletion-password" className="block text-sm">Confirm your current password</label>
            <input type="password" autoComplete="current-password" id="deletion-password" data-testid="deletion-password" className="w-full bg-slate-950 rounded-lg border border-slate-700 p-3" required maxLength={72} value={password} onChange={e=>setPassword(e.target.value)}/>
            <label className="flex items-start gap-2 text-sm text-slate-300"><input type="checkbox" required checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} data-testid="deletion-confirm" className="mt-1"/><span>{requested ? 'I want to withdraw this pending request. My account is not deleted.' : 'I want to request account deletion. I understand this is a request for review, not immediate deletion, and new commitments will be paused.'}</span></label>
            <button type="submit" disabled={!confirmed || !password || saving} data-testid="deletion-submit" className="btn-secondary w-full disabled:opacity-50">{saving ? 'Sending...' : requested ? 'Withdraw deletion request' : 'Submit deletion request'}</button>
          </form>}
        </>}
      </>}
    </div>
  </main>;
}

function ReviewInventory({accountId}){
  const [data,setData]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const mounted=useRef(false),lock=useRef(false);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const review=async()=>{
    if(lock.current)return;
    lock.current=true;setBusy(true);setError('');setData(null);
    try{
      const response=await axios.get(`${API}/admin/account-deletion/requests/${encodeURIComponent(accountId)}/inventory`);
      if(!mounted.current)return;
      const next=response.data;
      if(next?.account_id!==accountId||next.deletion_completed!==false||next.finalisation_available!==false||!next.counts||typeof next.counts!=='object')throw new Error('Invalid inventory');
      setData(next);
    }catch(err){if(mounted.current)setError(apiErrorMessage(err,'Could not review current data scope. Refresh the request first.'));}
    finally{lock.current=false;if(mounted.current)setBusy(false);}
  };
  return <section className="rounded-lg border border-slate-700 p-3 space-y-2" aria-label="Read-only deletion inventory">
    <button type="button" className="btn-secondary" disabled={busy} data-testid={`inventory-review-${accountId}`} onClick={review}>{busy?'Reviewing…':'Review data scope (read-only)'}</button>
    {error&&<p role="alert" className="text-red-300">{error}</p>}
    {data&&<div data-testid="deletion-inventory" className="space-y-2 text-sm text-slate-300">
      <p className="font-medium text-amber-300">Inventory only — no data was deleted. Owner-approved retention rules, processor checks, backups and final authorisation are still required.</p>
      <ul className="grid sm:grid-cols-2 gap-1">{Object.entries(data.counts).filter(([,count])=>Number.isSafeInteger(count)&&count>=0).map(([name,count])=><li key={name}>{name.replaceAll('_',' ')}: {count}</li>)}</ul>
      {(data.customer_review_scope_truncated||data.related_booking_scope_truncated||data.unclassified_collection_count>0)&&<p role="alert" className="text-amber-300">Inventory is incomplete: additional records or unclassified collections require review.</p>}
      <p>External processor records and destination-digested OTP limits are not included. This does not authorise final deletion.</p>
    </div>}
  </section>;
}

export function AdminAccountDeletionRequestsPage() {
  const [state,setState] = useState(null);
  const [offset,setOffset] = useState(0);
  const [error,setError] = useState('');
  const [loading,setLoading] = useState(true);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { const {data} = await axios.get(`${API}/admin/account-deletion/requests`, {params:{offset,limit:25}}); setState(data); }
    catch(err) { setState(null); setError(apiErrorMessage(err,'Unable to load requests. Please retry.')); }
    finally {setLoading(false);}
  }, [offset]);
  useEffect(()=>{load();},[load]);
  return <main className="min-h-screen px-4 py-8 pb-28"><div className="max-w-4xl mx-auto glass-card p-6 space-y-4">
    <h1 className="text-3xl font-heading font-bold gradient-text">Account deletion requests</h1>
    <p>Request review only. This screen cannot delete accounts or data. Resolve outstanding obligations, establish the retention and deletion procedure, and verify identity before completing deletion. A clear obligations list does not mean deletion is authorised.</p>
    <button onClick={load} disabled={loading} className="btn-secondary">Refresh</button>
    {error && <p role="alert">{error}</p>}
    {loading ? <p>Loading...</p> : state && <><p data-testid="deletion-admin-total">{state.total} pending request(s)</p>{state.requests.map(row=><article className="border border-slate-700 rounded-lg p-4 space-y-3" key={row.account_id}>
      <h2>Account: <code>{row.account_id}</code> ({row.role})</h2><p className="text-sm text-slate-400">Requested: {row.requested_at}</p><Blockers known={row.known_blockers}/><ReviewInventory key={row.account_id} accountId={row.account_id}/>
    </article>)}<div className="flex gap-3"><button disabled={offset===0} onClick={()=>setOffset(Math.max(0,offset-25))} className="btn-secondary">Previous</button><button disabled={offset+25>=state.total} onClick={()=>setOffset(offset+25)} className="btn-secondary">Next</button></div></>}
  </div></main>;
}
