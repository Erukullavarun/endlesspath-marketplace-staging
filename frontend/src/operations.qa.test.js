/* Fixture-only operations UI cases. All network calls mocked. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {toast} from 'sonner';
import {AdminBookings,AdminProviders,AdminDashboard} from './pages/Admin';
import {ProviderBookings,ProviderDashboard} from './pages/Provider';
import {filterBookingRows,filterProviderRows,paymentLabel,scheduleLabel,servicePriceLabel,WorkspaceNav} from './components/OperationsQueue';
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),patch:jest.fn(),post:jest.fn(),put:jest.fn(),delete:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn(),info:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:{id:'mock-provider',role:'provider',provider_status:'approved'}}),apiErrorMessage:(e,f)=>e?.response?.data?.detail||f}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));
jest.mock('./components/ui/input',()=>({Input:p=><input {...p}/> }));
jest.mock('./components/ui/textarea',()=>({Textarea:p=><textarea {...p}/> }));
jest.mock('./components/ui/dialog',()=>({Dialog:({children})=><div>{children}</div>,DialogTrigger:({children})=><div>{children}</div>,DialogContent:()=>null,DialogHeader:({children})=><div>{children}</div>,DialogTitle:({children})=><h2>{children}</h2>}));
const job=(id,status,scheduled_date,extra={})=>({id,status,provider_id:'mock-provider',provider_work_allowed:true,provider_access_restricted:false,scheduled_date,service_title:'Fictional Service '+id,customer_name:'Fictional Customer',provider_name:'Fictional Provider',tracking_reference:'EP-MOCK-'+id,payment_status:'unpaid',price:400,timeline:[],...extra});
const bookings=[job('one','pending','2026-12-26T01:00:00Z'),job('two','accepted','2026-12-26T21:00:00Z',{payment_status:'paid',payment_mode:'cashfree_sandbox'}),job('three','completed','2026-12-25T15:00:00Z',{payment_status:'paid'}),job('bad','rejected','invalid',{payment_status:'pending',payment_mode:'cashfree_sandbox',price:null})];
const providers=[{user_id:'p1',full_name:'Fictional Aria',service_category:'Electric',status:'pending',email:'aria@example.invalid',phone:'0000000000'},{user_id:'p2',full_name:'Fictional Ravi',service_category:'Plumbing',status:'approved',email:'ravi@example.invalid',phone:'0000000000'},{user_id:'p3',full_name:'Fictional Bee',service_category:'Cleaning',status:'blocked',email:'bee@example.invalid',phone:'0000000000'}];
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);jest.clearAllMocks();axios.get.mockReset();axios.patch.mockReset();});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(node){await act(async()=>root.render(node));}
async function click(selector){await act(async()=>div.querySelector(selector).click());}
async function input(selector,value){const el=div.querySelector(selector);await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,value);el.dispatchEvent(new Event('input',{bubbles:true}));});}
async function select(selector,value){const el=div.querySelector(selector);await act(async()=>{el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));});}

test('loaded booking search and status filters use existing fields',()=>{
 expect(filterBookingRows(bookings,{query:'ep-mock-two',status:'active'}).map(b=>b.id)).toEqual(['two']);
 expect(filterBookingRows(bookings,{status:'closed_other'}).map(b=>b.id)).toEqual(['bad']);
 expect(filterBookingRows(bookings,{query:'absent'})).toEqual([]);
});
test('IST day boundary and missing time have correct schedule group, no fabricated slot',()=>{
 const now=new Date('2026-12-26T04:00:00Z');
 expect(filterBookingRows(bookings,{day:'today'},now).map(b=>b.id)).toEqual(['one']);
 expect(filterBookingRows(bookings,{day:'upcoming'},now).map(b=>b.id)).toEqual(['two']);
 expect(filterBookingRows(bookings,{day:'past'},now).map(b=>b.id)).toEqual(['three']);
 expect(filterBookingRows(bookings,{day:'unknown'},now).map(b=>b.id)).toEqual(['bad']);
 expect(filterBookingRows(bookings,{sort:'latest'}).map(b=>b.id)).toEqual(['two','one','three','bad']);
 expect(scheduleLabel('2026-12-26T01:00:00')).toBe(scheduleLabel('2026-12-26T01:00:00Z'));
 expect(scheduleLabel('invalid')).toBe('Scheduled time unavailable');
});
test('payment labels distinguish actual recorded state from settlement or revenue',()=>{
 expect(paymentLabel({payment_mode:'cashfree_sandbox',payment_status:'paid'})).toBe('Sandbox paid (no real money)');
 expect(paymentLabel({payment_mode:'cashfree_sandbox',payment_status:'pending'})).toContain('pending');
 expect(paymentLabel({payment_mode:'cashfree_sandbox',payment_status:'failed'})).toContain('failed');
 expect(paymentLabel({payment_status:'paid'})).toContain('settlement unverified');
 expect(paymentLabel({})).toBe('Payment status not available');
 expect(servicePriceLabel(null)).toBe('Service price unavailable');
});
test('provider approval search combines name/category with status; no false KYC claim',()=>{
 expect(filterProviderRows(providers,{query:'plumbing',status:'approved'}).map(p=>p.user_id)).toEqual(['p2']);
 expect(filterProviderRows(providers,{query:'plumbing',status:'blocked'})).toEqual([]);
});
test('admin booking records show counts bounded to loaded rows and support filters/reset',async()=>{
 axios.get.mockResolvedValue({data:bookings});await render(<AdminBookings/>);
 expect(div.querySelector('[data-testid="queue-result-count"]').textContent).toContain('Showing 4 of 4 loaded bookings');
 expect(div.querySelector('[data-testid="queue-count-pending"]').textContent).toContain('1');
 await click('[data-testid="queue-count-active"]');
 expect(div.querySelectorAll('[data-testid="admin-booking-record"]').length).toBe(1);
 expect(div.querySelector('[data-testid="admin-booking-payment"]').textContent).toContain('Sandbox paid (no real money)');
 await input('[data-testid="booking-search"]','not in records');
 expect(div.querySelector('[data-testid="booking-empty-state"]').textContent).toContain('No bookings match');
 await click('[data-testid="clear-booking-filters"]');
 expect(div.querySelectorAll('[data-testid="admin-booking-record"]').length).toBe(4);
 expect(axios.patch).not.toHaveBeenCalled();
});
test('admin load failure does not present fictitious empty queue; retry restores records',async()=>{
 axios.get.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({data:bookings});await render(<AdminBookings/>);
 expect(div.querySelector('[role="alert"]').textContent).toContain('Unable to load');
 expect(div.querySelector('[data-testid="queue-result-count"]')).toBeNull();
 await click('[data-testid="admin-booking-refresh"]');expect(div.querySelectorAll('[data-testid="admin-booking-record"]').length).toBe(4);
});
test('admin pending approval action is scoped to selected record and disables during request',async()=>{
 axios.get.mockResolvedValueOnce({data:providers}).mockResolvedValue({data:providers.map(p=>p.user_id==='p1'?{...p,status:'approved'}:p)});
 let release;axios.patch.mockImplementation(()=>new Promise(resolve=>{release=resolve;}));await render(<AdminProviders/>);
 await click('[data-testid="queue-count-pending"]');expect(div.querySelector('[data-testid="provider-p2"]')).toBeNull();
 await act(async()=>div.querySelector('[data-testid="approve-p1"]').click());
 expect(div.querySelector('[data-testid="reject-p1"]').disabled).toBe(true);
 expect(axios.patch).toHaveBeenCalledWith('/api/admin/providers/p1/status',null,{params:{status:'approved'}});
 await act(async()=>{release({data:{status:'updated'}})});
 // Keep the selected pending filter across refresh; approved row leaves the queue.
 expect(axios.get).toHaveBeenCalledTimes(2);
 expect(div.querySelector('[data-testid="provider-p1"]')).toBeNull();
 expect(div.querySelector('[data-testid="queue-count-pending"]').getAttribute('aria-pressed')).toBe('true');
 await click('[data-testid="queue-count-all"]');
 expect(div.querySelector('[data-testid="block-p1"]')).not.toBeNull();
 expect(div.textContent).toContain('recorded approval states');
});
test('approval load failure hides counts and actions, and can retry',async()=>{
 axios.get.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({data:providers});await render(<AdminProviders/>);
 expect(div.querySelector('[role="alert"]').textContent).toContain('Unable to load provider approvals');
 expect(div.querySelector('[data-testid="provider-result-count"]')).toBeNull();
 await click('[data-testid="provider-approval-refresh"]');expect(div.querySelector('[data-testid="approve-p1"]')).not.toBeNull();
});
test('provider schedule retains existing accept action and refreshes after success',async()=>{
 let feedReads=0;axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?{enabled:false}:++feedReads===1?bookings:bookings.map(b=>b.id==='one'?{...b,status:'accepted'}:b)}));axios.patch.mockResolvedValue({data:{status:'updated'}});
 await render(<ProviderBookings/>);await select('[data-testid="booking-status-filter"]','pending');
 expect(div.querySelector('[data-testid="booking-two"]')).toBeNull();
 expect(div.textContent).toContain('not an availability calendar');
 await click('[data-testid="accept-one"]');expect(axios.patch).toHaveBeenCalledWith('/api/bookings/one/status',{status:'accepted'});
 expect(div.querySelector('[data-testid="booking-one"]')).toBeNull();
 await click('[data-testid="clear-booking-filters"]');expect(div.querySelector('[data-testid="advance-one"]')).not.toBeNull();
 expect(div.querySelector('[data-testid="booking-two"]').textContent).toContain('Sandbox paid (no real money)');
});
test('provider status update failure retains existing state and reports server error',async()=>{
 axios.get.mockResolvedValue({data:bookings});axios.patch.mockRejectedValue({response:{data:{detail:'Booking changed; refresh and retry'}}});await render(<ProviderBookings/>);
 await click('[data-testid="accept-one"]');expect(toast.error).toHaveBeenCalledWith('Booking changed; refresh and retry');expect(div.querySelector('[data-testid="accept-one"]')).not.toBeNull();
});
test('provider unknown payment state does not inherit misleading paid timeline label',async()=>{
 axios.get.mockResolvedValue({data:[job('test','pending','invalid',{payment_mode:'cashfree_sandbox',payment_status:'pending'})]});await render(<ProviderBookings/>);
 expect(div.querySelector('[data-testid="provider-booking-payment"]').textContent).toContain('Sandbox payment pending');expect(div.textContent).not.toContain('Sandbox paid (no real money)');
});
test('provider payout and admin live revenue are not reported as verified',async()=>{
 axios.get.mockResolvedValueOnce({data:{total_earnings:500,completed_jobs:2,rating:4.5,total_reviews:2}});await render(<ProviderDashboard/>);
 expect(div.querySelector('[data-testid="provider-payout-unavailable"]').textContent).toContain('Payouts not connected');expect(div.textContent).not.toContain('₹500');
 await act(async()=>root.unmount());root=createRoot(div);
 axios.get.mockResolvedValueOnce({data:{total_users:5,total_bookings:4,total_providers:3,total_revenue:1000,payment_mode:'sandbox',sandbox_payment_total:99}});await render(<AdminDashboard/>);
 expect(div.textContent).toContain('Live revenue not available');expect(div.querySelector('[data-testid="sandbox-revenue-notice"]').textContent).toContain('not real money');expect(div.textContent).not.toContain('₹1000');
});
test('role-specific workspace navigation surfaces supported routes only',async()=>{
 await render(<WorkspaceNav role="provider" current="/provider/bookings"/>);
 expect(div.querySelector('[aria-current="page"]').getAttribute('href')).toBe('/provider/bookings');
 expect(Array.from(div.querySelectorAll('a')).map(x=>x.getAttribute('href'))).toEqual(['/provider/dashboard','/provider/bookings','/provider/services']);
});

test('authorized admin record renders exact submitted multiline service address and IST slot; missing address stays unknown',async()=>{
 const exact='Flat 12, lane 7\nOpposite park';
 axios.get.mockResolvedValue({data:[job('address','pending','2035-01-05T05:00:00Z',{service_address:exact}),job('missing','pending','2035-01-05T05:00:00Z')]});
 await render(<AdminBookings/>);
 const rows=Array.from(div.querySelectorAll('[data-testid="admin-booking-record"]'));
 const withAddress=rows.find(r=>r.textContent.includes('Fictional Service address'));
 const missing=rows.find(r=>r.textContent.includes('Fictional Service missing'));
 expect(withAddress.querySelector('[data-testid="admin-booking-address"] span').textContent).toBe(exact);
 expect(withAddress.querySelector('[data-testid="admin-booking-slot"]').textContent).toContain('10:30');
 expect(withAddress.querySelector('[data-testid="admin-booking-slot"]').textContent).toContain('IST');
 expect(missing.querySelector('[data-testid="admin-booking-address"]').textContent).toContain('Not provided');
});
