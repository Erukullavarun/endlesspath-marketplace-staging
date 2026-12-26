/* Synthetic mocked UI and contract helpers, never live dispatch. */
import React,{act} from 'react';import {createRoot} from 'react-dom/client';import axios from 'axios';
import {MatchedDispatchPanel} from './components/MatchedDispatchPanel';
import {ProviderBookings} from './pages/Provider';
import {isQaDispatchEnabled,useQaDispatch,dispatchIntent,unpaidRequestPayload,preferencePayload,toIstInput,fromIstInput,redactOffers,dispatchStateLabel,bookingProviderLabel,dispatchResultConfirmed} from './lib/matchedDispatch';
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),post:jest.fn(),put:jest.fn(),patch:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn(),info:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:{id:'fictional-provider',role:'provider',provider_status:'approved'}}),apiErrorMessage:(e,f)=>e?.response?.data?.detail||f}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));jest.mock('./components/ui/input',()=>({Input:p=><input {...p}/> }));jest.mock('./components/ui/textarea',()=>({Textarea:p=><textarea {...p}/> }));jest.mock('./components/ui/dialog',()=>({Dialog:({children})=><div>{children}</div>,DialogTrigger:({children})=><div>{children}</div>,DialogContent:()=>null,DialogHeader:({children})=><div>{children}</div>,DialogTitle:({children})=><h2>{children}</h2>}));
const user={id:'fictional-provider',role:'provider'};const enabled={enabled:true,environment:'qa'},disabled={enabled:false};const start=new Date(Date.now()+2*86400000).toISOString(),end=new Date(Date.now()+3*86400000).toISOString();const pref={accepting_requests:true,availability:[{start,end}]};
const offer={booking_id:'fake-booking',offer_id:'fake-offer',expected_version:0,service_title:'Fictional Repair',category:'Fixture category',description:'Published fixture listing',price:599,duration_minutes:60,service_zone:'Fixture published zone',scheduled_date:start,expires_at:new Date(Date.now()+600000).toISOString(),customer_name:'PRIVATE_CUSTOMER',service_address:'PRIVATE_EXACT_ADDRESS',notes:'PRIVATE_NOTE',tracking_reference:'PRIVATE_TRACKING',competitor_id:'PRIVATE_COMPETITOR'};
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.append(div);root=createRoot(div);jest.clearAllMocks();axios.get.mockReset();axios.post.mockReset();axios.put.mockReset()});
afterEach(async()=>{await act(async()=>root.unmount());div.remove()});
async function render(node){await act(async()=>root.render(node));}
async function click(id){await act(async()=>div.querySelector(`[data-testid="${id}"]`).click());}
async function input(id,value){const el=div.querySelector(`[data-testid="${id}"]`);await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,value);el.dispatchEvent(new Event('input',{bubbles:true}));});}
function responses(cap=enabled,p= pref,o=[offer]){axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?cap:url.endsWith('/preferences')?p:o}));}

test('strict explicit QA positive only, no production/malformed/missing capability',()=>{
 expect(isQaDispatchEnabled(enabled)).toBe(true);
 for(const row of [null,{},disabled,{enabled:'true',environment:'qa'},{enabled:true},{enabled:true,environment:'production'}])expect(isQaDispatchEnabled(row)).toBe(false);
});
test('default unpaid request remains selected provider; matched opt-in has strict safe fields and rejects manual combined',()=>{
 const fields={service_id:'svc',scheduled_date:start,notes:'synthetic note',service_address:'synthetic address'};
 expect(unpaidRequestPayload(fields)).toEqual({...fields,allow_partner_reassignment:false});expect(unpaidRequestPayload(fields,{manual:true})).toEqual({...fields,allow_partner_reassignment:true});
 expect(unpaidRequestPayload(fields,{matched:true,enabled:true,key:'fixture-key-12345'})).toEqual({...fields,allow_partner_reassignment:false,dispatch_preference:'matched_partners',dispatch_request_key:'fixture-key-12345'});
 expect(()=>unpaidRequestPayload(fields,{matched:true,enabled:false,key:'fixture-key-12345'})).toThrow();expect(()=>unpaidRequestPayload(fields,{matched:true,enabled:true,manual:true,key:'fixture-key-12345'})).toThrow();
});
test('unchanged explicit retry reuses request key; changed details cannot reuse unresolved intent',()=>{
 const generate=jest.fn(()=> 'synthetic-key-12345');const fields={service_id:'svc',scheduled_date:start,notes:'fictional note',service_address:'synthetic address'};
 const first=dispatchIntent(null,'fixture-user',fields,generate);expect(dispatchIntent(first,'fixture-user',{...fields},generate)).toBe(first);expect(generate).toHaveBeenCalledTimes(1);expect(()=>dispatchIntent(first,'fixture-user',{...fields,service_address:'different'},generate)).toThrow(/Check My Bookings/);
});
test('IST availability inputs convert to UTC, reject missing/invalid and do not invent service zone payload',()=>{
 expect(fromIstInput('2035-01-02T10:00')).toBe('2035-01-02T04:30:00.000Z');expect(toIstInput('2035-01-02T04:30:00Z')).toBe('2035-01-02T10:00');expect(fromIstInput('2035-02-30T10:00')).toBeNull();
 expect(()=>preferencePayload(true,[])).toThrow();expect(()=>preferencePayload(true,[{start:toIstInput(end),end:toIstInput(start)}])).toThrow();expect(preferencePayload(false,[{start:'invalid'}])).toEqual({accepting_requests:false,availability:[]});expect(preferencePayload(true,[{start:toIstInput(start),end:toIstInput(end)}])).toEqual({accepting_requests:true,availability:[{start:fromIstInput(toIstInput(start)),end:fromIstInput(toIstInput(end))}]});
});
test('offer data is whitelisted and malformed response fails closed',()=>{
 const [redacted]=redactOffers([offer]);expect(Object.keys(redacted).sort()).toEqual(['booking_id','offer_id','expected_version','service_title','category','description','price','duration_minutes','service_zone','scheduled_date','expires_at'].sort());expect(JSON.stringify(redacted)).not.toContain('PRIVATE');expect(()=>redactOffers([{...offer,expected_version:'0'}])).toThrow();expect(()=>redactOffers([offer,offer])).toThrow();
});
test('history uses actual server dispatch state and hides pre-assignment provider',()=>{
 const waiting={id:'b',dispatch_preference:'matched_partners',dispatch_state:'awaiting_partner',provider_name:'UNEXPECTED_NAME'};expect(dispatchStateLabel(waiting)).toBe('Searching eligible partners');expect(bookingProviderLabel(waiting)).toBe('Not assigned yet');expect(dispatchResultConfirmed(waiting)).toBe(true);expect(dispatchStateLabel({...waiting,dispatch_state:'no_available_partner'})).toBe('No partner available');expect(dispatchStateLabel({...waiting,dispatch_state:'expired'})).toBe('Offers expired');expect(dispatchStateLabel({...waiting,dispatch_state:'assigned'})).toBeNull();expect(bookingProviderLabel({...waiting,dispatch_state:'assigned',provider_name:'Fixture winner'})).toBe('Fixture winner');expect(dispatchResultConfirmed({id:'b'})).toBe(false);
});
test('no provider controls if capability is false, production or nonpositive',async()=>{
 responses(disabled);await render(<MatchedDispatchPanel user={user}/>);expect(div.querySelector('[data-testid="dispatch-panel"]')).toBeNull();expect(axios.get.mock.calls.map(c=>c[0])).toEqual(['/api/dispatch/capability']);
});
test('capability error hides all controls; no fallback/probing',async()=>{
 axios.get.mockRejectedValue({response:{status:403}});await render(<MatchedDispatchPanel user={user}/>);expect(div.querySelector('[data-testid="dispatch-panel"]')).toBeNull();expect(axios.get).toHaveBeenCalledTimes(1);expect(axios.post).not.toHaveBeenCalled();
});
test('guest never probes capability',async()=>{
 function Probe(){const result=useQaDispatch(null);return <span>{result.enabled?'enabled':'disabled'}</span>;}await render(<Probe/>);expect(div.textContent).toBe('disabled');expect(axios.get).not.toHaveBeenCalled();
});
test('provider opt-in requires valid published listing context and explicit availability save',async()=>{
 let saved={accepting_requests:false,availability:[]};axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?enabled:url.endsWith('/preferences')?saved:[offer]}));axios.put.mockImplementation((url,body)=>{saved=body;return Promise.resolve({data:body});});await render(<MatchedDispatchPanel user={user}/>);
 expect(div.textContent).toContain('Not receiving matched QA offers');expect(div.querySelector('[data-testid="dispatch-accepting"]').checked).toBe(false);expect(axios.put).not.toHaveBeenCalled();await click('dispatch-accepting');await click('dispatch-add-window');await input('dispatch-window-start-0',toIstInput(start));await input('dispatch-window-end-0',toIstInput(end));await click('dispatch-save-preferences');expect(axios.put).toHaveBeenCalledWith('/api/dispatch/provider/preferences',{accepting_requests:true,availability:[{start:fromIstInput(toIstInput(start)),end:fromIstInput(toIstInput(end))}]});expect(div.textContent).toContain('Published service zone: Fixture published zone');expect(div.textContent).not.toContain('PRIVATE');
});
test('redacted offer accept confirmation is explicit and stale 409 refreshes, no retry or fake winner',async()=>{
 let stale=false;const onAssigned=jest.fn();axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?enabled:url.endsWith('/preferences')?pref:stale?[]:[offer]}));axios.post.mockImplementation(()=>{stale=true;return Promise.reject({response:{status:409}})});await render(<MatchedDispatchPanel user={user} onAssigned={onAssigned}/>);expect(div.textContent).not.toContain('PRIVATE');await click('dispatch-accept-fake-offer');expect(axios.post).not.toHaveBeenCalled();await click('dispatch-confirm-fake-offer');expect(axios.post).toHaveBeenCalledTimes(1);expect(axios.post).toHaveBeenCalledWith('/api/dispatch/bookings/fake-booking/offers/fake-offer/accept',{expected_version:0});expect(div.querySelector('[data-testid="dispatch-message"]').textContent).toContain('no assignment claimed');expect(div.querySelector('[data-testid="dispatch-empty"]').textContent).toContain('No eligible');expect(onAssigned).toHaveBeenCalledTimes(1);
});
test('confirmed accepted offer refreshes assigned booking feed, without private details in inbox',async()=>{
 let accepted=false;const onAssigned=jest.fn();axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?enabled:url.endsWith('/preferences')?pref:accepted?[]:[offer]}));axios.post.mockImplementation(()=>{accepted=true;return Promise.resolve({data:{status:'accepted',booking_id:offer.booking_id}})});await render(<MatchedDispatchPanel user={user} onAssigned={onAssigned}/>);await click('dispatch-accept-fake-offer');await click('dispatch-confirm-fake-offer');expect(div.querySelector('[data-testid="dispatch-message"]').textContent).toContain('server accepted');expect(onAssigned).toHaveBeenCalledTimes(1);expect(div.textContent).not.toContain('PRIVATE');
});
test('decline requires confirmation and sends only expected version; not a customer cancellation',async()=>{
 let declined=false;const onAssigned=jest.fn();axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?enabled:url.endsWith('/preferences')?pref:declined?[]:[offer]}));axios.post.mockImplementation(()=>{declined=true;return Promise.resolve({data:{status:'declined'}})});await render(<MatchedDispatchPanel user={user} onAssigned={onAssigned}/>);await click('dispatch-decline-fake-offer');expect(axios.post).not.toHaveBeenCalled();await click('dispatch-confirm-fake-offer');expect(axios.post).toHaveBeenCalledWith('/api/dispatch/bookings/fake-booking/offers/fake-offer/decline',{expected_version:0});expect(onAssigned).not.toHaveBeenCalled();expect(div.querySelector('[data-testid="dispatch-message"]').textContent).toContain('recorded your decline');
});
test('provider matched booking details render only for current assigned user; leaked unassigned/wrong-owner fixture rows hidden',async()=>{
 const base={id:'winner',status:'accepted',service_title:'Fixture',customer_name:'Fixture customer',service_address:'WINNER ADDRESS',provider_id:'fictional-provider',provider_work_allowed:true,provider_access_restricted:false,dispatch_preference:'matched_partners',dispatch_state:'assigned',payment_status:'unpaid',scheduled_date:start,timeline:[]};
 axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/dispatch/capability')?disabled:[base,{...base,id:'loser',provider_id:'wrong',service_address:'PRIVATE_LOSER_ADDRESS'},{...base,id:'waiting',dispatch_state:'awaiting_partner',provider_id:null,service_address:'PRIVATE_WAIT_ADDRESS'}]}));await render(<ProviderBookings/>);
 expect(div.querySelector('[data-testid="booking-winner"]').textContent).toContain('WINNER ADDRESS');expect(div.textContent).not.toContain('PRIVATE_LOSER');expect(div.textContent).not.toContain('PRIVATE_WAIT');expect(div.querySelector('[data-testid="booking-loser"]')).toBeNull();expect(div.querySelector('[data-testid="booking-waiting"]')).toBeNull();
});
