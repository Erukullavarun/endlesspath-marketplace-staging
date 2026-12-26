import React, { useMemo, useState } from 'react';
import {cashStatusLabel} from '../lib/cashRecords';

const BOOKING_STATUSES = {
  pending: 'Requested', accepted: 'Accepted', on_the_way: 'On the way', in_progress: 'In progress',
  completed: 'Completed', cancelled: 'Cancelled', rejected: 'Rejected'
};
const PROVIDER_STATUSES = { pending: 'Pending approval', approved: 'Approved', rejected: 'Rejected', blocked: 'Blocked' };
const ACTIVE_BOOKINGS = ['accepted','on_the_way','in_progress'];
const IST_FORMAT = new Intl.DateTimeFormat('en-IN', {timeZone:'Asia/Kolkata', day:'numeric', month:'short', year:'numeric', hour:'numeric', minute:'2-digit'});
const IST_KEY = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Kolkata', year:'numeric', month:'2-digit', day:'2-digit'});

// Existing backend interprets an offset-less ISO booking timestamp as UTC.
export function scheduleInstant(raw) {
  if (typeof raw !== 'string' || !raw.trim()) return null;
  const value=raw.trim();
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) return null;
  const date=new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)?value:`${value}Z`);
  return Number.isFinite(date.getTime()) ? date : null;
}
function dayKey(date) {
  if (!date) return '';
  const parts=Object.fromEntries(IST_KEY.formatToParts(date).map(part=>[part.type,part.value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}
export function scheduleLabel(value) {
  const date=scheduleInstant(value);
  return date ? `${IST_FORMAT.format(date)} IST` : 'Scheduled time unavailable';
}
export function bookingStatusLabel(status) { return BOOKING_STATUSES[status] || 'Unknown booking status'; }

// No provider payout or settlement data exists. Label the recorded state, not a financial conclusion.
export function paymentLabel(booking) {
  const status=booking?.payment_status;
  if(booking?.payment_mode==='cash')return cashStatusLabel(status);
  const sandbox=booking?.payment_mode==='cashfree_sandbox';
  if (sandbox && status==='paid') return 'Sandbox paid (no real money)';
  if (sandbox && status==='pending') return 'Sandbox payment pending (no real money)';
  if (sandbox && status==='failed') return 'Sandbox payment failed (no real money)';
  if (sandbox && status==='unpaid') return 'Sandbox unpaid (no real money)';
  if (sandbox) return 'Sandbox payment status unknown (no real money)';
  if (status==='paid' || status==='success') return 'Payment recorded as paid (settlement unverified)';
  if (status==='unpaid') return 'Unpaid enquiry';
  if (status==='pending' || status==='created') return 'Payment pending';
  if (status==='failed') return 'Payment failed';
  return 'Payment status not available';
}
export function servicePriceLabel(price) {
  return typeof price==='number' && Number.isFinite(price) && price>=0
    ? `Service price: ₹${price.toLocaleString('en-IN',{maximumFractionDigits:2})}` : 'Service price unavailable';
}
function matchSearch(values, query) {
  const term=String(query || '').trim().toLowerCase();
  return !term || values.some(value=>String(value ?? '').toLowerCase().includes(term));
}
export function filterBookingRows(rows, {query='',status='all',day='all',sort='soonest'}={}, now=new Date()) {
  const today=dayKey(now);
  return rows.filter(row=>{
    const key=dayKey(scheduleInstant(row.scheduled_date));
    const statusMatches=status==='all' || (status==='active' ? ACTIVE_BOOKINGS.includes(row.status): status==='closed_other' ? ['cancelled','rejected'].includes(row.status):row.status===status);
    const dayMatches=day==='all'||(day==='today'&&key===today)||(day==='upcoming'&&key>today)||(day==='past'&&!!key&&key<today)||(day==='unknown'&&!key);
    return statusMatches && dayMatches && matchSearch([row.id,row.tracking_reference,row.service_title,row.customer_name,row.provider_name],query);
  }).sort((a,b)=>{
    const aTime=scheduleInstant(a.scheduled_date)?.getTime(),bTime=scheduleInstant(b.scheduled_date)?.getTime();
    if(aTime==null&&bTime!=null) return 1;
    if(aTime!=null&&bTime==null) return -1;
    return ((aTime??0)-(bTime??0))*(sort==='latest'?-1:1)||String(a.id).localeCompare(String(b.id));
  });
}
export function filterProviderRows(rows,{query='',status='all'}={}) {
  return rows.filter(row=>(status==='all'||row.status===status)&&matchSearch([row.user_id,row.full_name,row.service_category],query));
}
function Counts({items,current,onSelect,label}) {
  return <div className="grid grid-cols-2 lg:grid-cols-5 gap-2" aria-label={label}>{items.map(({id,name,count})=>
    <button type="button" key={id} aria-pressed={current===id} onClick={()=>onSelect(id)} className={`p-3 text-left rounded-xl border transition-colors min-w-0 ${current===id?'border-violet-400 bg-violet-950/40 text-white':'border-slate-800 bg-slate-900 text-slate-300'}`} data-testid={`queue-count-${id}`}>
      <span className="block text-xl font-semibold">{count}</span><span className="text-xs">{name}</span>
    </button>)}</div>;
}
const controlStyle='block w-full min-h-11 rounded-lg border border-slate-700 bg-slate-950 text-slate-100 px-3 py-2 text-sm';
export function BookingQueue({bookings,renderBooking,scope='admin'}) {
  const [query,setQuery]=useState(''),[status,setStatus]=useState('all'),[day,setDay]=useState('all'),[sort,setSort]=useState('soonest');
  const rows=useMemo(()=>filterBookingRows(bookings,{query,status,day,sort}),[bookings,query,status,day,sort]);
  const counts=[['all','All loaded'],['pending','Requested'],['active','In progress / assigned'],['completed','Completed'],['closed_other','Rejected / cancelled']].map(([id,name])=>({id,name,count:id==='all'?bookings.length:id==='active'?bookings.filter(b=>ACTIVE_BOOKINGS.includes(b.status)).length:id==='closed_other'?bookings.filter(b=>['rejected','cancelled'].includes(b.status)).length:bookings.filter(b=>b.status===id).length}));
  return <section aria-label={scope==='provider'?'Your booking schedule':'Booking records'} className="space-y-4">
    <Counts items={counts} current={status} onSelect={setStatus} label="Loaded booking counts"/>
    <div className="glass-card p-4 space-y-3">
      <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <label className="text-xs text-slate-300">Search bookings<input type="search" data-testid="booking-search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Service, name, reference" className={controlStyle}/></label>
        <label className="text-xs text-slate-300">Booking status<select data-testid="booking-status-filter" className={controlStyle} value={status} onChange={e=>setStatus(e.target.value)}><option value="all">All statuses</option><option value="active">In progress / assigned</option><option value="closed_other">Rejected / cancelled</option>{Object.entries(BOOKING_STATUSES).map(([id,name])=><option value={id} key={id}>{name}</option>)}</select></label>
        <label className="text-xs text-slate-300">Scheduled date (IST)<select data-testid="booking-day-filter" className={controlStyle} value={day} onChange={e=>setDay(e.target.value)}><option value="all">Any day</option><option value="today">Today</option><option value="upcoming">After today</option><option value="past">Before today</option><option value="unknown">Time unavailable</option></select></label>
        <label className="text-xs text-slate-300">Order by schedule<select data-testid="booking-sort" className={controlStyle} value={sort} onChange={e=>setSort(e.target.value)}><option value="soonest">Earliest first</option><option value="latest">Latest first</option></select></label>
      </div>
      <div className="flex flex-wrap justify-between gap-2 items-start text-xs text-slate-400"><p role="status" data-testid="queue-result-count">Showing {rows.length} of {bookings.length} loaded bookings (API returns up to 100 records).</p><button type="button" onClick={()=>{setQuery('');setStatus('all');setDay('all');setSort('soonest');}} data-testid="clear-booking-filters" className="text-violet-300 underline">Clear filters</button></div>
      {scope==='provider'&&<p className="text-xs text-slate-400">This list shows dates of assigned or requested bookings, not an availability calendar.</p>}
    </div>
    {!rows.length?<p className="glass-card p-6 text-slate-300" data-testid="booking-empty-state">{bookings.length?'No bookings match these filters.':'No booking records loaded.'}</p>:<div className="space-y-3">{rows.map(renderBooking)}</div>}
  </section>;
}
export function ProviderQueue({providers,renderProvider}) {
  const [query,setQuery]=useState(''),[status,setStatus]=useState('all');
  const rows=useMemo(()=>filterProviderRows(providers,{query,status}),[providers,query,status]);
  const counts=[['all','All loaded'],...Object.entries(PROVIDER_STATUSES)].map(([id,name])=>({id,name,count:id==='all'?providers.length:providers.filter(p=>p.status===id).length}));
  return <section aria-label="Provider approval queue" className="space-y-4">
    <Counts items={counts} current={status} onSelect={setStatus} label="Loaded approval counts"/>
    <div className="glass-card p-4 space-y-3"><div className="grid sm:grid-cols-2 gap-3"><label className="text-xs text-slate-300">Search providers<input type="search" data-testid="provider-search" value={query} onChange={e=>setQuery(e.target.value)} className={controlStyle} placeholder="Name, category, provider ID"/></label><label className="text-xs text-slate-300">Approval status<select data-testid="provider-status-filter" value={status} onChange={e=>setStatus(e.target.value)} className={controlStyle}><option value="all">All statuses</option>{Object.entries(PROVIDER_STATUSES).map(([id,name])=><option value={id} key={id}>{name}</option>)}</select></label></div><div className="flex flex-wrap gap-2 justify-between text-xs text-slate-400"><p role="status" data-testid="provider-result-count">Showing {rows.length} of {providers.length} loaded providers (API returns up to 100 records).</p><button type="button" className="text-violet-300 underline" onClick={()=>{setQuery('');setStatus('all');}}>Clear filters</button></div><p className="text-xs text-slate-400">These are recorded approval states, not proof of identity verification or training.</p></div>
    {!rows.length?<p className="glass-card p-6 text-slate-300">{providers.length?'No matching providers.':'No providers loaded.'}</p>:<div className="space-y-3">{rows.map(renderProvider)}</div>}
  </section>;
}
const WORKSPACE_LINKS={admin:[['/admin/dashboard','Overview'],['/admin/bookings','Bookings'],['/admin/providers','Approvals'],['/admin/users','Users'],['/admin/categories','Categories']],provider:[['/provider/dashboard','Overview'],['/provider/bookings','Requests & schedule'],['/provider/services','My services']]};
export function WorkspaceNav({role,current}) {
  return <nav aria-label={`${role==='admin'?'Admin':'Provider'} workspace`} className="mb-6 flex gap-2 flex-wrap rounded-xl p-2 border border-slate-800 bg-slate-950" data-testid="ops-workspace-nav">{WORKSPACE_LINKS[role].map(([href,label])=><a href={href} key={href} aria-current={current===href?'page':undefined} className={`px-3 py-2 min-h-10 text-xs sm:text-sm rounded-lg ${current===href?'bg-violet-950 border border-violet-800 text-violet-100':'text-slate-300 hover:bg-slate-900'}`}>{label}</a>)}</nav>;
}
export function WorkspaceCredit() { return <p className="text-center text-xs text-slate-400 mt-8 pt-4 border-t border-slate-800">Powered by Brandova Solutions</p>; }
