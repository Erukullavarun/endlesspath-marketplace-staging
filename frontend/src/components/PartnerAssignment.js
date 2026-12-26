import React,{useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {toast} from 'sonner';
import {API,apiErrorMessage} from '../context/AuthContext';
import {Button} from './ui/button';
import {servicePriceLabel} from './OperationsQueue';

// Server's eligibility is authoritative. Additional client checks fail closed for incomplete/paid rows.
export function canAssignPartner(booking) {
  return booking?.assignment_eligible===true && booking.allow_partner_reassignment===true &&
    booking.status==='pending' && booking.payment_status==='unpaid' && booking.payment_mode==null &&
    typeof booking.id==='string' && booking.id.length>0 && typeof booking.provider_id==='string' && booking.provider_id.length>0 &&
    Number.isInteger(booking.assignment_version) && booking.assignment_version>=0 && booking.assignment_version<100 &&
    typeof booking.price==='number' && Number.isFinite(booking.price) && booking.price>=0;
}
function validText(value){return typeof value==='string'&&value.trim().length>0;}
export function validateAssignmentOptions(data, booking) {
  if(!canAssignPartner(booking)||!data||data.booking_id!==booking.id||data.expected_provider_id!==booking.provider_id||data.expected_assignment_version!==booking.assignment_version) {
    throw new Error('Booking assignment changed; refresh and check again.');
  }
  if(!Array.isArray(data.options))throw new Error('Assignment options are unavailable.');
  const ids=new Set();
  for(const option of data.options){
    if(!option||!validText(option.target_service_id)||ids.has(option.target_service_id)||!validText(option.provider_id)||option.provider_id===booking.provider_id||!validText(option.provider_name)||!validText(option.service_title)||option.service_title!==booking.service_title) {
      throw new Error('Assignment options could not be validated. Refresh and check again.');
    }
    ids.add(option.target_service_id);
  }
  return {booking_id:data.booking_id,expected_provider_id:data.expected_provider_id,expected_assignment_version:data.expected_assignment_version,options:data.options.map(({target_service_id,provider_id,provider_name,service_title})=>({target_service_id,provider_id,provider_name,service_title}))};
}
export function validAssignmentResult(data, booking, option, expectedVersion) {
  return data?.booking_id===booking.id&&data.provider_id===option.provider_id&&validText(data.provider_name)&&data.assignment_version===expectedVersion+1&&data.partner_assigned_by_admin===true;
}

export function PartnerAssignmentControl({booking,disabled=false,mutationBusy=false,performAssignment,refreshRecords}) {
  const [open,setOpen]=useState(false),[loading,setLoading]=useState(false),[saving,setSaving]=useState(false);
  const [packet,setPacket]=useState(null),[selected,setSelected]=useState(''),[confirmed,setConfirmed]=useState(false),[error,setError]=useState('');
  const alive=useRef(false),requestId=useRef(0),submitting=useRef(false),optionAbort=useRef(null);
  const eligible=canAssignPartner(booking);
  const option=packet?.options.find(row=>row.target_service_id===selected);
  const currentPacket=packet?.expected_provider_id===booking.provider_id&&packet?.expected_assignment_version===booking.assignment_version;
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;requestId.current+=1;optionAbort.current?.abort();};},[]);
  const clearOptions=()=>{setPacket(null);setSelected('');setConfirmed(false);};
  const close=()=>{
    if(submitting.current||mutationBusy)return;
    requestId.current+=1;optionAbort.current?.abort();setOpen(false);setLoading(false);clearOptions();setError('');
  };
  const load=async()=>{
    if(!eligible||disabled||mutationBusy||submitting.current)return;
    optionAbort.current?.abort();const controller=new AbortController();optionAbort.current=controller;
    const stamp=++requestId.current;
    setOpen(true);setLoading(true);clearOptions();setError('');
    try{
      const {data}=await axios.get(`${API}/admin/bookings/${encodeURIComponent(booking.id)}/assignment-options`,{signal:controller.signal});
      if(!alive.current||stamp!==requestId.current||controller.signal.aborted)return;
      try{setPacket(validateAssignmentOptions(data,booking));}
      catch(err){setError(err.message);toast.error(err.message);await refreshRecords();}
    }catch(err){
      if(!alive.current||stamp!==requestId.current||controller.signal.aborted)return;
      if(err.response?.status===409){const message='This booking or its eligibility changed. Refreshing records; reopen to check current options.';setError(message);toast.error(message);await refreshRecords();}
      else setError(apiErrorMessage(err,'Unable to load assignment options. Try again.'));
    }finally{if(alive.current&&stamp===requestId.current)setLoading(false);}
  };
  const submit=async e=>{
    e.preventDefault();
    if(!eligible||disabled||mutationBusy||submitting.current||loading||!currentPacket||!option||!confirmed)return;
    submitting.current=true;setSaving(true);setError('');
    const target=option;
    const expectedVersion=packet.expected_assignment_version;
    const body={target_service_id:target.target_service_id,expected_provider_id:packet.expected_provider_id,expected_assignment_version:expectedVersion};
    try{
      const result=await performAssignment(booking.id,body);
      if(!validAssignmentResult(result,booking,target,expectedVersion)){
        const message='The server response could not confirm the assignment. Refreshing records; check the result before trying again.';
        if(alive.current){clearOptions();setError(message);}toast.error(message);await refreshRecords();return;
      }
      if(alive.current){clearOptions();setOpen(false);}toast.success('Partner assignment updated.');await refreshRecords();
    }catch(err){
      const message=err.response?.status===409?'Booking assignment changed or is no longer eligible. Refreshing records; reopen to choose current options.':'Unable to confirm the assignment. Refreshing records before another attempt.';
      if(alive.current){setError(message);clearOptions();}toast.error(message);await refreshRecords();
    }finally{submitting.current=false;if(alive.current)setSaving(false);}
  };
  if(!eligible)return null;
  const action=booking.partner_assigned_by_admin===true?'Reassign partner':'Assign partner';
  return <section className="pt-3 border-t border-slate-800" aria-label="Partner assignment">
    {!open?<Button className="btn-secondary" type="button" data-testid={`assignment-open-${booking.id}`} disabled={disabled||mutationBusy} onClick={load}>{action}</Button>:<div className="space-y-3 rounded-lg p-3 bg-slate-950 border border-slate-700">
      <div className="flex flex-wrap gap-2 justify-between items-start"><div><h3 className="text-sm font-semibold">{action}</h3><p className="text-xs text-slate-300">Customer gave permission for another provider for the same service and price. Current provider: {booking.provider_name||'Not available'}.</p></div><button type="button" className="text-xs underline text-slate-300" disabled={saving||mutationBusy} data-testid={`assignment-close-${booking.id}`} onClick={close}>Close</button></div>
      <p className="text-xs text-slate-300">{servicePriceLabel(booking.price)}. This does not charge money or change the booking price.</p>
      {loading&&<p role="status" className="text-sm text-slate-300">Checking eligible partners…</p>}
      {error&&<p role="alert" data-testid={`assignment-error-${booking.id}`} className="text-sm text-red-300">{error}</p>}
      {!loading&&!packet&&<Button type="button" className="btn-secondary" disabled={saving||mutationBusy||disabled} onClick={load} data-testid={`assignment-retry-${booking.id}`}>Refresh eligible options</Button>}
      {!loading&&packet&&!packet.options.length&&<p role="status" data-testid={`assignment-empty-${booking.id}`} className="text-sm text-slate-300">No eligible alternative provider for this exact service and price.</p>}
      {!loading&&packet&&packet.options.length>0&&<form className="space-y-3" onSubmit={submit}>
        <label className="block text-sm text-slate-300" htmlFor={`assignment-option-${booking.id}`}>Eligible partner from server</label>
        <select id={`assignment-option-${booking.id}`} data-testid={`assignment-option-${booking.id}`} className="w-full p-3 bg-slate-900 border border-slate-700 rounded-lg text-slate-100" required disabled={saving||mutationBusy||disabled} value={selected} onChange={e=>{setSelected(e.target.value);setConfirmed(false);}}><option value="">Choose a partner</option>{packet.options.map(o=><option key={o.target_service_id} value={o.target_service_id}>{o.provider_name} · {o.service_title}</option>)}</select>
        {option&&<label className="flex gap-2 items-start text-sm text-slate-200"><input className="mt-1" type="checkbox" data-testid={`assignment-confirm-${booking.id}`} required checked={confirmed} disabled={saving||mutationBusy||disabled} onChange={e=>setConfirmed(e.target.checked)}/><span>I confirm assigning {option.provider_name} for this exact service at the same listed price. The booking remains a request until the partner accepts.</span></label>}
        <Button type="submit" className="btn-primary w-full sm:w-auto" data-testid={`assignment-submit-${booking.id}`} disabled={!option||!confirmed||!currentPacket||saving||mutationBusy||disabled}>{saving?'Assigning…':'Confirm assignment'}</Button>
      </form>}
    </div>}
  </section>;
}
