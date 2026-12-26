/* Synthetic fixture tests; no real provider or booking updates. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {toast} from 'sonner';
import {FinishServiceGesture,finishDragProgress,finishDragReached} from './components/FinishServiceGesture';
import {ProviderBookings} from './pages/Provider';
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),patch:jest.fn(),put:jest.fn(),delete:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn(),info:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:{role:'provider',id:'mock-provider',provider_status:'approved'}}),apiErrorMessage:(e,f)=>e?.response?.data?.detail||f}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));
jest.mock('./components/ui/input',()=>({Input:p=><input {...p}/> }));jest.mock('./components/ui/textarea',()=>({Textarea:p=><textarea {...p}/> }));jest.mock('./components/ui/dialog',()=>({Dialog:({children})=><div>{children}</div>,DialogTrigger:({children})=><div>{children}</div>,DialogContent:()=>null,DialogHeader:({children})=><div>{children}</div>,DialogTitle:({children})=><h2>{children}</h2>}));
const booking={id:'mock',provider_id:'mock-provider',provider_work_allowed:true,provider_access_restricted:false,status:'in_progress',service_title:'Fictional Test Service',customer_name:'Fictional Customer',scheduled_date:'2035-01-02T10:00:00Z',tracking_reference:'EP-FINISH-QA',payment_status:'unpaid',price:500,timeline:[]};
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);jest.clearAllMocks();axios.get.mockReset();axios.patch.mockReset();});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(node){await act(async()=>root.render(node));}
async function click(id){await act(async()=>div.querySelector(`[data-testid="${id}"]`).click());}
function dragEvent(el,type,x,pointerId=1){const e=new MouseEvent(type,{bubbles:true,clientX:x,button:0});Object.defineProperty(e,'pointerId',{value:pointerId});Object.defineProperty(e,'isPrimary',{value:true});el.dispatchEvent(e);}
async function drag(start,end,cancel=false){const track=div.querySelector('[data-testid="finish-track-mock"]');track.getBoundingClientRect=()=>({width:300});const thumb=div.querySelector('[data-testid="finish-swipe-mock"]');await act(async()=>{dragEvent(thumb,'pointerdown',start);dragEvent(thumb,'pointermove',end);dragEvent(thumb,cancel?'pointercancel':'pointerup',end);});}

test('swipe threshold clamps movement, rejects short, backwards and invalid inputs',()=>{
 expect(finishDragProgress(0,100,300)).toBeCloseTo(100/248);expect(finishDragProgress(10,-5,300)).toBe(0);expect(finishDragProgress(0,600,300)).toBe(1);expect(finishDragReached(0,100,300)).toBe(false);expect(finishDragReached(0,201,300)).toBe(true);expect(finishDragReached(0,100,52)).toBe(false);
});
test('partial and canceled gestures do not open review or call completion',async()=>{
 const onFinish=jest.fn();await render(<FinishServiceGesture booking={booking} onFinish={onFinish}/>);
 await drag(0,100);expect(div.querySelector('[data-testid="finish-confirm-mock"]')).toBeNull();await drag(0,245,true);expect(div.querySelector('[data-testid="finish-confirm-mock"]')).toBeNull();expect(onFinish).not.toHaveBeenCalled();
});
test('deliberate swipe opens review only; cancel leaves no completion',async()=>{
 const onFinish=jest.fn();await render(<FinishServiceGesture booking={booking} onFinish={onFinish}/>);await drag(0,240);expect(div.querySelector('[data-testid="finish-confirm-mock"]')).not.toBeNull();expect(div.textContent).toContain('does not collect, record, or confirm payment');expect(onFinish).not.toHaveBeenCalled();await click('finish-cancel-mock');expect(div.querySelector('[data-testid="advance-mock"]')).not.toBeNull();expect(onFinish).not.toHaveBeenCalled();
});
test('accessible native review and confirm buttons invoke finish only once during request',async()=>{
 let release;const onFinish=jest.fn(()=>new Promise(resolve=>{release=resolve;}));await render(<FinishServiceGesture booking={booking} onFinish={onFinish}/>);await click('advance-mock');expect(onFinish).not.toHaveBeenCalled();const btn=div.querySelector('[data-testid="finish-confirm-mock"]');await act(async()=>{btn.click();btn.click();});expect(onFinish).toHaveBeenCalledTimes(1);expect(btn.disabled).toBe(true);await act(async()=>release(true));expect(div.querySelector('[data-testid="finish-confirm-mock"]')).toBeNull();
});
test('failed finish resets to swipe/review and shows honest failure',async()=>{
 const onFinish=jest.fn(async()=>false);await render(<FinishServiceGesture booking={booking} onFinish={onFinish}/>);await click('advance-mock');await click('finish-confirm-mock');expect(div.querySelector('[data-testid="finish-error-mock"]').textContent).toContain('not confirmed');expect(div.querySelector('[data-testid="advance-mock"]')).not.toBeNull();expect(onFinish).toHaveBeenCalledTimes(1);
});
test('completed and cancelled records have no finish gesture; disabled in-progress has no action',async()=>{
 const onFinish=jest.fn();for(const status of ['completed','cancelled','rejected','pending','on_the_way','accepted']){await render(<FinishServiceGesture booking={{...booking,status}} onFinish={onFinish}/>);expect(div.querySelector('[data-testid="advance-mock"]')).toBeNull();}await render(<FinishServiceGesture booking={booking} disabled onFinish={onFinish}/>);expect(div.querySelector('[data-testid="advance-mock"]').disabled).toBe(true);await drag(0,245);expect(div.querySelector('[data-testid="finish-confirm-mock"]')).toBeNull();expect(onFinish).not.toHaveBeenCalled();
});
test('provider UI uses existing travel/arrived/start/completed transition payloads and completion refresh',async()=>{
 let current={...booking,status:'accepted'};axios.get.mockImplementation(()=>Promise.resolve({data:[current]}));axios.patch.mockImplementation((url,body)=>{current={...current,status:body.status};return Promise.resolve({data:{status:'updated'}});});await render(<ProviderBookings/>);
 expect(div.querySelector('[data-testid="advance-mock"]').textContent).toContain('Begin travel');await click('advance-mock');expect(axios.patch).toHaveBeenLastCalledWith('/api/bookings/mock/status',{status:'on_the_way'});expect(div.querySelector('[data-testid="advance-mock"]').textContent).toContain('Arrived / Start service');await click('advance-mock');expect(axios.patch).toHaveBeenLastCalledWith('/api/bookings/mock/status',{status:'in_progress'});await click('advance-mock');expect(axios.patch).toHaveBeenCalledTimes(2);await click('finish-confirm-mock');expect(axios.patch).toHaveBeenLastCalledWith('/api/bookings/mock/status',{status:'completed'});expect(axios.patch).toHaveBeenCalledTimes(3);expect(div.querySelector('[data-testid="booking-mock"]').textContent).toContain('Completed');expect(div.querySelector('[data-testid="advance-mock"]')).toBeNull();expect(div.textContent).toContain('Unpaid enquiry');
});
test('failed server completion refreshes without fake completed state or payment change',async()=>{
 axios.get.mockResolvedValue({data:[booking]});axios.patch.mockRejectedValue({response:{status:409,data:{detail:'Booking changed; refresh and retry'}}});await render(<ProviderBookings/>);await click('advance-mock');await click('finish-confirm-mock');expect(axios.get.mock.calls.filter(x=>x[0]==='/api/bookings/provider/me').length).toBe(2);expect(div.querySelector('[data-testid="finish-error-mock"]').textContent).toContain('not confirmed');expect(div.querySelector('[data-testid="booking-mock"]').textContent).toContain('In progress');expect(div.textContent).toContain('Unpaid enquiry');expect(toast.success).not.toHaveBeenCalled();
});
test('unexpected successful HTTP response is not treated as confirmed completion',async()=>{
 axios.get.mockResolvedValue({data:[booking]});axios.patch.mockResolvedValue({data:{status:'pending'}});await render(<ProviderBookings/>);await click('advance-mock');await click('finish-confirm-mock');expect(axios.get.mock.calls.filter(x=>x[0]==='/api/bookings/provider/me').length).toBe(2);expect(div.querySelector('[data-testid="finish-error-mock"]').textContent).toContain('not confirmed');expect(toast.success).not.toHaveBeenCalled();
});
