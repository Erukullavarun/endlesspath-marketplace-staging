/* Isolated mock UI tests. No real users, payment gateway or partner mutation. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {toast} from 'sonner';
import {AdminBookings} from './pages/Admin';
import {BookingTimeline} from './components/BookingTracking';
import {canAssignPartner,validateAssignmentOptions,validAssignmentResult} from './components/PartnerAssignment';
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),patch:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn(),info:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:{role:'admin'}}),apiErrorMessage:(e,f)=>e?.response?.data?.detail||f}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));
const booking={id:'b1',provider_id:'p1',provider_name:'Fictional First Provider',customer_name:'Fictional Customer',service_title:'Fixture service',tracking_reference:'EP-FICTION',payment_status:'unpaid',payment_mode:null,price:599,status:'pending',scheduled_date:'2027-01-20T08:00:00Z',assignment_eligible:true,allow_partner_reassignment:true,assignment_version:0,partner_assigned_by_admin:false,timeline:[]};
const choice={target_service_id:'service2',provider_id:'p2',provider_name:'Fictional Second Provider',service_title:booking.service_title};
const choice2={target_service_id:'service3',provider_id:'p3',provider_name:'Fictional Third Provider',service_title:booking.service_title};
const packet={booking_id:booking.id,expected_provider_id:booking.provider_id,expected_assignment_version:booking.assignment_version,options:[choice,choice2]};
const result={booking_id:booking.id,provider_id:choice.provider_id,provider_name:choice.provider_name,assignment_version:1,partner_assigned_by_admin:true};
const assigned={...booking,...result,id:booking.id};
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.append(div);root=createRoot(div);jest.clearAllMocks();axios.get.mockReset();axios.patch.mockReset();});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(node){await act(async()=>root.render(node));}
async function click(selector){await act(async()=>div.querySelector(selector).click());}
async function select(id){const el=div.querySelector('[data-testid="assignment-option-b1"]');await act(async()=>{el.value=id;el.dispatchEvent(new Event('change',{bubbles:true}));});}
function endpoints(rows=[booking],options=packet){axios.get.mockImplementation(url=>Promise.resolve({data:url.includes('/assignment-options')?options:rows}));}

// Pure contract checks are a defensive UI layer only; backend remains authority.
test('eligibility fails closed for paid, nonconsenting, terminal, missing or non-boolean records',()=>{
 expect(canAssignPartner(booking)).toBe(true);
 for(const fields of [{assignment_eligible:false},{assignment_eligible:'true'},{allow_partner_reassignment:false},{allow_partner_reassignment:'true'},{payment_status:'paid'},{payment_mode:'cashfree_sandbox'},{provider_id:''},{status:'accepted'},{assignment_version:'0'},{assignment_version:100},{price:null}])expect(canAssignPartner({...booking,...fields})).toBe(false);
});
test('server options must match current ID/provider/version and exact service title',()=>{
 expect(validateAssignmentOptions(packet,booking).options).toEqual([choice,choice2]);
 for(const altered of [{booking_id:'other'},{expected_provider_id:'other'},{expected_assignment_version:1},{options:null},{options:[{...choice,provider_id:'p1'}]},{options:[{...choice,service_title:'different'}]},{options:[choice,choice]}])expect(()=>validateAssignmentOptions({...packet,...altered},booking)).toThrow();
 expect(validateAssignmentOptions({...packet,options:[]},booking).options).toEqual([]);
});
test('confirmed response must match selected target and increment exact version',()=>{
 expect(validAssignmentResult(result,booking,choice,0)).toBe(true);
 expect(validAssignmentResult({...result,provider_id:'wrong'},booking,choice,0)).toBe(false);
 expect(validAssignmentResult({...result,assignment_version:2},booking,choice,0)).toBe(false);
 expect(validAssignmentResult({...result,partner_assigned_by_admin:false},booking,choice,0)).toBe(false);
});
test('admin only exposes assignment action on eligible unpaid consented row',async()=>{
 endpoints([booking,{...booking,id:'paid',payment_status:'paid'},{...booking,id:'no-consent',allow_partner_reassignment:false},{...booking,id:'not-eligible',assignment_eligible:false}]);await render(<AdminBookings/>);
 expect(div.querySelector('[data-testid="assignment-open-b1"]')).not.toBeNull();
 for(const id of ['paid','no-consent','not-eligible'])expect(div.querySelector(`[data-testid="assignment-open-${id}"]`)).toBeNull();
 expect(axios.patch).not.toHaveBeenCalled();expect(axios.get).toHaveBeenCalledTimes(1);
});
test('no mutation before option selection and explicit confirmation; selection change clears consent',async()=>{
 endpoints();await render(<AdminBookings/>);await click('[data-testid="assignment-open-b1"]');
 expect(axios.get).toHaveBeenCalledWith('/api/admin/bookings/b1/assignment-options',expect.objectContaining({signal:expect.anything()}));
 expect(div.querySelector('[data-testid="assignment-submit-b1"]').disabled).toBe(true);
 await select('service2');expect(div.querySelector('[data-testid="assignment-submit-b1"]').disabled).toBe(true);
 await click('[data-testid="assignment-confirm-b1"]');expect(div.querySelector('[data-testid="assignment-submit-b1"]').disabled).toBe(false);
 await select('service3');expect(div.querySelector('[data-testid="assignment-confirm-b1"]').checked).toBe(false);expect(div.querySelector('[data-testid="assignment-submit-b1"]').disabled).toBe(true);expect(axios.patch).not.toHaveBeenCalled();
});
test('confirmed assignment sends versioned payload once and refreshes to reassigned server record',async()=>{
 let update=false,resolvePatch;
 axios.get.mockImplementation(url=>Promise.resolve({data:url.includes('/assignment-options')?packet:update?[assigned]:[booking]}));
 axios.patch.mockImplementation(()=>new Promise(resolve=>{resolvePatch=()=>{update=true;resolve({data:result});};}));
 await render(<AdminBookings/>);await click('[data-testid="assignment-open-b1"]');await select('service2');await click('[data-testid="assignment-confirm-b1"]');
 const form=div.querySelector('[data-testid="assignment-submit-b1"]').closest('form');await act(async()=>{form.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));form.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));});
 expect(axios.patch).toHaveBeenCalledTimes(1);expect(axios.patch).toHaveBeenCalledWith('/api/admin/bookings/b1/assignment',{target_service_id:'service2',expected_provider_id:'p1',expected_assignment_version:0});
 expect(div.querySelector('[data-testid="assignment-submit-b1"]').disabled).toBe(true);
 await act(async()=>resolvePatch());expect(toast.success).toHaveBeenCalledWith('Partner assignment updated.');
 expect(div.textContent).toContain('Fictional Second Provider');expect(div.textContent).toContain('Assigned by Endless Path');expect(div.querySelector('[data-testid="assignment-open-b1"]').textContent).toContain('Reassign partner');
 expect(axios.get.mock.calls.filter(x=>x[0]==='/api/admin/bookings').length).toBeGreaterThanOrEqual(2);
});
test('empty option response offers no fabricated partner or assign action',async()=>{
 endpoints([booking],{...packet,options:[]});await render(<AdminBookings/>);await click('[data-testid="assignment-open-b1"]');expect(div.querySelector('[data-testid="assignment-empty-b1"]').textContent).toContain('No eligible alternative provider');expect(div.querySelector('[data-testid="assignment-submit-b1"]')).toBeNull();expect(axios.patch).not.toHaveBeenCalled();
});
test('stale GET 409 refreshes record and exposes no mutation option',async()=>{
 axios.get.mockImplementation(url=>url.includes('/assignment-options')?Promise.reject({response:{status:409}}):Promise.resolve({data:[booking]}));
 await render(<AdminBookings/>);await click('[data-testid="assignment-open-b1"]');expect(div.querySelector('[data-testid="assignment-error-b1"]').textContent).toContain('eligibility changed');expect(axios.patch).not.toHaveBeenCalled();expect(axios.get.mock.calls.filter(x=>x[0]==='/api/admin/bookings').length).toBe(2);
});
test('stale PATCH 409 clears options, refreshes and never reassigns automatically',async()=>{
 endpoints();axios.patch.mockRejectedValue({response:{status:409}});await render(<AdminBookings/>);await click('[data-testid="assignment-open-b1"]');await select('service2');await click('[data-testid="assignment-confirm-b1"]');await click('[data-testid="assignment-submit-b1"]');
 expect(axios.patch).toHaveBeenCalledTimes(1);expect(div.querySelector('[data-testid="assignment-error-b1"]').textContent).toContain('changed or is no longer eligible');expect(div.querySelector('[data-testid="assignment-submit-b1"]')).toBeNull();expect(axios.get.mock.calls.filter(x=>x[0]==='/api/admin/bookings').length).toBe(2);expect(toast.success).not.toHaveBeenCalled();
});
test('unexpected success response is not falsely confirmed and new snapshot is required',async()=>{
 endpoints();axios.patch.mockResolvedValue({data:{status:'maybe'}});await render(<AdminBookings/>);await click('[data-testid="assignment-open-b1"]');await select('service2');await click('[data-testid="assignment-confirm-b1"]');await click('[data-testid="assignment-submit-b1"]');expect(toast.success).not.toHaveBeenCalled();expect(div.querySelector('[data-testid="assignment-error-b1"]').textContent).toContain('could not confirm');expect(axios.get.mock.calls.filter(x=>x[0]==='/api/admin/bookings').length).toBe(2);
});
test('public booking tracking shows safe assigned flag only, no private audit even if extra fields supplied',async()=>{
 await render(<BookingTimeline booking={{...booking,partner_assigned_by_admin:true,assignment_audit:[{admin_id:'private-audit-must-not-render'}]}}/>);expect(div.querySelector('[data-testid="assigned-by-endless-path"]').textContent).toBe('Assigned by Endless Path');expect(div.textContent).not.toContain('private-audit-must-not-render');await render(<BookingTimeline booking={{...booking,partner_assigned_by_admin:'true'}}/>);expect(div.querySelector('[data-testid="assigned-by-endless-path"]')).toBeNull();
});
