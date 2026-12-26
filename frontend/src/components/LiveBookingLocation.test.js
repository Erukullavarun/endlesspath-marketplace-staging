import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {CustomerJobPin,LiveProviderTracking,LiveLocationReadout} from './LiveBookingLocation';
jest.mock('axios');
jest.mock('./ui/button',()=>({Button:({children,...props})=><button {...props}>{children}</button>}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn()}}));
let div,root,ok,error,geo;
const booking={id:'fictional',status:'on_the_way',provider_id:'fictional-provider',foreground_tracking_allowed:true,provider_work_allowed:true,provider_access_restricted:false,assigned_provider_available:true};
const sample=()=>({coords:{latitude:0.123456,longitude:0.654321,accuracy:10},timestamp:Date.now()});
const button=name=>[...div.querySelectorAll('button')].find(b=>b.textContent===name);
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;jest.resetAllMocks();div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);geo={getCurrentPosition:jest.fn((success,failure)=>{ok=success;error=failure;})};Object.defineProperty(navigator,'geolocation',{value:geo,configurable:true});Object.defineProperty(document,'visibilityState',{value:'visible',configurable:true});axios.post.mockResolvedValue({data:{session_id:'fictional-session',expires_at:new Date(Date.now()+1800000).toISOString()}});axios.put.mockResolvedValue({data:{status:'shared'}});axios.delete.mockResolvedValue({data:{status:'stopped'}});});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();delete document.visibilityState;});
test('customer pin does not request permission before checkbox and explicit button; writes exact point only after permission',async()=>{
 await act(async()=>root.render(<CustomerJobPin booking={booking} refresh={jest.fn()}/>));expect(button('Save current GPS as job pin').disabled).toBe(true);expect(geo.getCurrentPosition).not.toHaveBeenCalled();
 await act(async()=>div.querySelector('input[type=checkbox]').click());expect(button('Save current GPS as job pin').disabled).toBe(false);
 await act(async()=>button('Save current GPS as job pin').click());expect(geo.getCurrentPosition).toHaveBeenCalledTimes(1);expect(axios.put).not.toHaveBeenCalled();
 await act(async()=>ok(sample()));expect(axios.put).toHaveBeenCalledWith('/api/bookings/fictional/job-pin',{latitude:0.123456,longitude:0.654321,accuracy_m:10,consent:true,expected_provider_id:"fictional-provider"});
});
test('provider start is consent-gated, background event revokes session and prevents stale callback',async()=>{
 await act(async()=>root.render(<LiveProviderTracking booking={booking} refresh={jest.fn()}/>));expect(button('Start live GPS sharing').disabled).toBe(true);expect(axios.post).not.toHaveBeenCalled();
 await act(async()=>div.querySelector('input[type=checkbox]').click());await act(async()=>button('Start live GPS sharing').click());expect(axios.post).toHaveBeenCalledWith('/api/bookings/fictional/live-location/start',{consent:true,precision:'precise'},{timeout:10000});
 Object.defineProperty(document,'visibilityState',{value:'hidden',configurable:true});await act(async()=>document.dispatchEvent(new Event('visibilitychange')));await act(async()=>ok(sample()));expect(axios.put).not.toHaveBeenCalled();expect(axios.delete).toHaveBeenCalledWith('/api/bookings/fictional/live-location',{data:{session_id:'fictional-session'},timeout:10000});
});
test('provider logout synchronously revokes session, permission errors do not upload',async()=>{
 await act(async()=>root.render(<LiveProviderTracking booking={booking} refresh={jest.fn()}/>));await act(async()=>div.querySelector('input[type=checkbox]').click());await act(async()=>button('Start live GPS sharing').click());await act(async()=>window.dispatchEvent(new Event('endlesspath:logout')));await act(async()=>error());expect(axios.put).not.toHaveBeenCalled();expect(axios.delete).toHaveBeenCalledTimes(1);
});
test('terminal status and stale points never display precise location; relative view labels no road ETA',async()=>{
 const point={latitude:0.123456,longitude:0.654321,accuracy_m:10,updated_at:new Date().toISOString()},pin={latitude:0.124,longitude:0.654,accuracy_m:15,updated_at:new Date().toISOString()};
 await act(async()=>root.render(<LiveLocationReadout pin={pin} point={point} status="on_the_way" showPin showLive/>));expect(div.textContent).toContain("Partner's latest GPS");expect(div.textContent).toContain('not a road map or ETA');
 await act(async()=>root.render(<LiveLocationReadout pin={pin} point={{...point,updated_at:new Date(Date.now()-46000).toISOString()}} status="on_the_way" showPin showLive/>));expect(div.textContent).not.toContain("Partner's latest GPS");expect(div.textContent).toContain('No fresh live GPS update');
 await act(async()=>root.render(<LiveLocationReadout pin={pin} point={point} status="completed" showPin showLive/>));expect(div.textContent).toBe('');
});

test('missing or blocked server permission never requests device GPS',async()=>{
 await act(async()=>root.render(<CustomerJobPin booking={{...booking,foreground_tracking_allowed:false}} refresh={jest.fn()}/>));
 expect(button('Save current GPS as job pin')).toBeUndefined();
 expect(geo.getCurrentPosition).not.toHaveBeenCalled();
 await act(async()=>root.render(<LiveProviderTracking booking={{...booking,location_sharing_blocked:true}} refresh={jest.fn()}/>));
 expect(button('Start live GPS sharing')).toBeUndefined();
 expect(axios.post).not.toHaveBeenCalled();
});
test('changed provider invalidates old pin consent and outstanding GPS callback',async()=>{
 await act(async()=>root.render(<CustomerJobPin booking={booking} refresh={jest.fn()}/>));
 await act(async()=>div.querySelector('input[type=checkbox]').click());
 await act(async()=>button('Save current GPS as job pin').click());
 await act(async()=>root.render(<CustomerJobPin booking={{...booking,provider_id:"new-provider"}} refresh={jest.fn()}/>));
 await act(async()=>ok(sample()));
 expect(axios.put).not.toHaveBeenCalled();
 expect(button('Save current GPS as job pin').disabled).toBe(true);
});
