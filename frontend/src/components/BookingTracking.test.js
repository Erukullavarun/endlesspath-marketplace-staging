import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import {BookingTimeline,ProviderLocation} from './BookingTracking';
jest.mock('axios');
jest.mock("./ui/button",()=>({Button:({children,...props})=><button {...props}>{children}</button>}));
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);});
afterEach(()=>{act(()=>root.unmount());div.remove();});
const booking={id:'fictional',tracking_reference:'EP-FICTIONAL',price:599,payment_status:'unpaid',timeline:[{status:'pending',at:'2026-12-25T00:00:00Z'},{status:'on_the_way',at:'2026-12-25T01:00:00Z'}],provider_location:{latitude:0.123,longitude:0.654,updated_at:'2026-12-25T01:00:00Z'}};
test('timeline displays fixed price and unpaid enquiry',()=>{
 act(()=>root.render(<BookingTimeline booking={booking}/>));
 expect(div.textContent).toContain('Unpaid enquiry');
 expect(div.textContent).toContain('599');
 expect(div.textContent).toContain('Requested');
 expect(div.textContent).toContain('On the way');
 expect(div.textContent).not.toContain('Provider shared approximate location');
});
test('customer view displays explicitly shared approximate location',()=>{
 act(()=>root.render(<BookingTimeline booking={booking} showLocation/>));
 expect(div.textContent).toContain('0.123, 0.654');
});
test('sandbox payments are labelled distinctly',()=>{
 act(()=>root.render(<BookingTimeline booking={{...booking,payment_status:'paid',payment_mode:'cashfree_sandbox'}}/>));
 expect(div.textContent).toContain('Sandbox paid (no real money)');
});

test('pending and failed payments are not labelled unpaid enquiries or paid',()=>{
 act(()=>root.render(<BookingTimeline booking={{...booking,payment_status:'failed',payment_mode:'cashfree_sandbox'}}/>));
 expect(div.textContent).toContain('Sandbox payment failed (no real money)');
 expect(div.textContent).not.toContain('Sandbox paid');
 act(()=>root.render(<BookingTimeline booking={{...booking,payment_status:'pending',payment_mode:'cashfree_production'}}/>));
 expect(div.textContent).toContain('Payment pending');
 expect(div.textContent).not.toContain('Unpaid enquiry');
});

test('GPS QA WebView never renders legacy approximate collection; precise gate remains authoritative',()=>{
 const original=navigator.userAgent;
 Object.defineProperty(navigator,'userAgent',{configurable:true,value:'Synthetic WebView EndlessPathForegroundGPSQA/1'});
 try {
   const active={...booking,status:'on_the_way',provider_work_allowed:true,provider_access_restricted:false,assigned_provider_available:true,foreground_tracking_allowed:false};
   act(()=>root.render(<ProviderLocation booking={active} refresh={jest.fn()}/>));
   expect(div.textContent).not.toContain('Share my current location');
   expect(div.textContent).not.toContain('Start live GPS sharing');
   act(()=>root.render(<ProviderLocation booking={{...active,foreground_tracking_allowed:true}} refresh={jest.fn()}/>));
   expect(div.textContent).not.toContain('Share my current location');
   expect(div.textContent).toContain('Start live GPS sharing');
   expect([...div.querySelectorAll('button')].find(x=>x.textContent==='Start live GPS sharing').disabled).toBe(true);
 } finally {Object.defineProperty(navigator,'userAgent',{configurable:true,value:original});}
});
