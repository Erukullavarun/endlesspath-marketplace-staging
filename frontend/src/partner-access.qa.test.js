/* Synthetic role and API fixtures only; no actual booking/payment/location. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {ProviderBookings,ProviderServices} from './pages/Provider';
import {CustomerBookings} from './pages/Customer';
import {ProviderLocation} from './components/BookingTracking';
import {providerMayWork,providerMayTransition,partnerUnavailable} from './lib/partnerAccess';
let mockUser;
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),patch:jest.fn(),post:jest.fn(),put:jest.fn(),delete:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn(),info:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:mockUser}),apiErrorMessage:(e,f)=>e?.response?.data?.detail||f}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));
jest.mock('./components/ui/input',()=>({Input:p=><input {...p}/> }));jest.mock('./components/ui/textarea',()=>({Textarea:p=><textarea {...p}/> }));jest.mock('./components/ui/dialog',()=>({Dialog:({children})=><div>{children}</div>,DialogTrigger:({children})=><div>{children}</div>,DialogContent:()=>null,DialogHeader:({children})=><div>{children}</div>,DialogTitle:({children})=><h2>{children}</h2>}));
jest.mock('./components/PendingCheckouts',()=>({PendingCheckouts:()=>null}));
const approved={id:'fictional-provider',role:'provider',provider_status:'approved'};
const row={id:'fictional-job',provider_id:approved.id,provider_name:'Fictional Partner',service_title:'Fictional Wash',customer_name:'Fictional Private Name',service_address:'Fictional Private Address',notes:'Fictional Private Notes',status:'on_the_way',scheduled_date:'2035-01-01T00:00:00Z',price:599,tracking_reference:'EP-TEST',payment_status:'unpaid',provider_work_allowed:true,provider_access_restricted:false,assigned_provider_available:true,foreground_tracking_allowed:true,customer_job_pin:{latitude:0.123456,longitude:0.654321,accuracy_m:10},provider_location:{latitude:0.123456,longitude:0.654321,updated_at:new Date().toISOString()},timeline:[]};
let div,root,geo,callback;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;mockUser={...approved};jest.resetAllMocks();div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);geo={getCurrentPosition:jest.fn(ok=>{callback=ok;})};Object.defineProperty(navigator,'geolocation',{value:geo,configurable:true});});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(node){await act(async()=>root.render(node));}
const id=x=>div.querySelector('[data-testid="'+x+'"]');
const button=t=>[...div.querySelectorAll('button')].find(b=>b.textContent===t);
async function click(el){await act(async()=>el.click());}
function noPrivate(){for(const hint of ['Fictional Private Name','Fictional Private Address','Fictional Private Notes','0.123456','0.654321'])expect(div.textContent).not.toContain(hint);}
function noWork(){expect(id('accept-fictional-job')).toBeNull();expect(id('reject-fictional-job')).toBeNull();expect(id('advance-fictional-job')).toBeNull();expect(id('finish-confirm-fictional-job')).toBeNull();expect(button('Share my current location')).toBeUndefined();expect(id('provider-live-tracking')).toBeNull();expect(axios.patch).not.toHaveBeenCalled();expect(geo.getCurrentPosition).not.toHaveBeenCalled();}
test('legacy/malformed permission, inconsistent restriction and wrong role all fail closed',()=>{
 for(const b of [{...row,provider_work_allowed:undefined},{...row,provider_work_allowed:'true'},{...row,provider_work_allowed:false},{...row,provider_access_restricted:undefined},{...row,provider_access_restricted:true},{...row,provider_id:'other'}])expect(providerMayWork(b,approved)).toBe(false);
 expect(providerMayWork(row,{...approved,role:'customer'})).toBe(false);expect(providerMayTransition(row,approved,'completed')).toBe(false);expect(providerMayTransition(row,approved,'in_progress')).toBe(true);
});
test('legacy feed displays only safe owner summary, not search-visible private name or work actions',async()=>{
 axios.get.mockResolvedValue({data:[{...row,provider_work_allowed:undefined,provider_access_restricted:undefined}]});await render(<ProviderBookings/>);
 expect(id('booking-fictional-job')).not.toBeNull();expect(id('provider-work-restricted')).not.toBeNull();expect(div.textContent).toContain('EP-TEST');noPrivate();noWork();
 const search=id('booking-search');await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(search,'Fictional Private Name');search.dispatchEvent(new Event('input',{bubbles:true}));});expect(id('booking-fictional-job')).toBeNull();
});
test.each(['pending','accepted','on_the_way','in_progress'])('explicit denial hides all controls and details in %s',async status=>{
 axios.get.mockResolvedValue({data:[{...row,status,provider_work_allowed:false,provider_access_restricted:true}]});await render(<ProviderBookings/>);noPrivate();noWork();expect(id('provider-work-restricted')).not.toBeNull();
});
test.each(['pending','blocked','rejected',undefined])('profile %s cannot act even against contradictory positive booking flags',async provider_status=>{
 mockUser={...approved,provider_status};axios.get.mockResolvedValue({data:[row]});await render(<ProviderBookings/>);noPrivate();noWork();
});
test('wrong owner record never displayed; approved owner record permits deliberate existing transition',async()=>{
 let current=row;axios.get.mockImplementation(()=>Promise.resolve({data:[current,{...row,id:'wrong-owner',provider_id:'other'}]}));axios.patch.mockImplementation((url,data)=>{current={...current,status:data.status};return Promise.resolve({data:{status:'updated'}});});await render(<ProviderBookings/>);
 expect(id('booking-wrong-owner')).toBeNull();expect(div.textContent).toContain('Fictional Private Address');await click(id('advance-fictional-job'));expect(axios.patch).toHaveBeenCalledWith('/api/bookings/fictional-job/status',{status:'in_progress'});
});
test('server refresh revokes permission and removes finish review before any request',async()=>{
 let current={...row,status:'in_progress'};axios.get.mockImplementation(()=>Promise.resolve({data:[current]}));await render(<ProviderBookings/>);await click(id('advance-fictional-job'));expect(id('finish-confirm-fictional-job')).not.toBeNull();current={...current,provider_work_allowed:false,provider_access_restricted:true};await click(id('provider-booking-refresh'));noPrivate();noWork();
});
test('stale feed failure closes work and private controls',async()=>{
 let feedReads=0;axios.get.mockImplementation(url=>url.endsWith('/dispatch/capability')?Promise.resolve({data:{enabled:false}}):++feedReads===1?Promise.resolve({data:[row]}):Promise.reject(new Error('offline')));await render(<ProviderBookings/>);expect(button('Share my current location')).not.toBeUndefined();await click(id('provider-booking-refresh'));noPrivate();noWork();
});
test('late approximate GPS callback after restriction cannot upload',async()=>{
 await render(<ProviderLocation booking={row} refresh={jest.fn()}/>);await click(button('Share my current location'));expect(geo.getCurrentPosition).toHaveBeenCalledTimes(1);
 await render(<ProviderLocation booking={{...row,provider_work_allowed:false}} refresh={jest.fn()}/>);await act(async()=>callback({coords:{latitude:0.123456,longitude:0.654321}}));expect(axios.put).not.toHaveBeenCalled();expect(axios.post).not.toHaveBeenCalled();
});
test('restricted owner can report existing completed cash amount but no work or private contact',async()=>{
 const cash={...row,status:'completed',provider_work_allowed:false,provider_access_restricted:true,payment_mode:'cash',payment_status:'cash_due',cash_expected_amount_paise:59900};mockUser={...approved,provider_status:'blocked'};
 axios.get.mockResolvedValue({data:[cash]});await render(<ProviderBookings/>);noPrivate();noWork();expect(div.textContent).toContain('Cash due after service (not paid)');
 await click(id('cash-choose-report-fictional-job'));axios.patch.mockResolvedValue({data:{booking_id:cash.id,payment_mode:'cash',payment_status:'cash_reported',cash_expected_amount_paise:59900,cash_verified:false,payout_created:false}});await click(id('cash-submit-fictional-job'));
 expect(axios.patch).toHaveBeenCalledWith('/api/bookings/fictional-job/cash/report',{amount_paise:59900});expect(div.textContent).toContain('not a payment receipt');
});
test('terminal jobs do not acquire work controls even with faulty positive flag',async()=>{
 axios.get.mockResolvedValue({data:['completed','cancelled','rejected'].map((status,i)=>({...row,id:i===0?row.id:status,status}))});await render(<ProviderBookings/>);noPrivate();noWork();expect(div.textContent).toContain('Completed');
});
test('unapproved services are read-only without edit, publish or create actions',async()=>{
 mockUser={...approved,provider_status:'blocked'};axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/categories')?[]:[{id:'service',title:'Fictional Service',price:599,is_active:false}]}));await render(<ProviderServices/>);expect(id('add-service-btn')).toBeNull();expect(button('Publish')).toBeUndefined();expect(button('Edit')).toBeUndefined();expect(div.textContent).toContain('read-only');
});
test('customer unavailable note preserves assigned history and unpaid status, no GPS or fake action',async()=>{
 mockUser={id:'fictional-customer',role:'customer'};axios.get.mockResolvedValue({data:[{...row,assigned_provider_available:false}]});await render(<CustomerBookings/>);
 expect(id('assigned-partner-unavailable').textContent).toContain('No reassignment, cancellation or refund has been confirmed');expect(div.textContent).toContain('Fictional Partner');expect(div.textContent).toContain('Unpaid enquiry');expect(div.textContent).not.toContain('Provider shared approximate location');expect(id('customer-job-pin')).toBeNull();expect(axios.patch).not.toHaveBeenCalled();expect(partnerUnavailable({...row,status:'completed',assigned_provider_available:false})).toBe(false);
});
test('customer available preserves explicit pin consent; absent availability cannot send a pin',async()=>{
 mockUser={id:'fictional-customer',role:'customer'};axios.get.mockResolvedValue({data:[row]});await render(<CustomerBookings/>);expect(id('customer-job-pin')).not.toBeNull();expect(button('Save current GPS as job pin').disabled).toBe(true);
 axios.get.mockResolvedValue({data:[{...row,assigned_provider_available:undefined}]});await render(<div/>);await render(<CustomerBookings/>);expect(id('customer-job-pin')).toBeNull();expect(id('assigned-partner-unavailable')).toBeNull();expect(geo.getCurrentPosition).not.toHaveBeenCalled();
});
test('late approximate location callback after logout never uploads',async()=>{
 await render(<ProviderLocation booking={row} refresh={jest.fn()}/>);await click(button('Share my current location'));await act(async()=>window.dispatchEvent(new Event('endlesspath:logout')));await act(async()=>callback({coords:{latitude:0.123456,longitude:0.654321}}));expect(axios.put).not.toHaveBeenCalled();
});
