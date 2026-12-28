import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import {BookingProgress,ServiceDetailsStep,CartStep,CheckoutSummary,validRequestedSlot,isCarWashListing} from './ServiceJourney';
jest.mock('./ui/button',()=>({Button:({children,...props})=><button {...props}>{children}</button>}));
jest.mock('./ui/input',()=>({Input:props=><input {...props}/> }));
jest.mock('./ui/textarea',()=>({Textarea:props=><textarea {...props}/> }));
const service={id:'fixture',title:'Car wash',category_name:'Car & Bike Care',price:599,duration_minutes:45,provider_name:'Fictional partner',location:'Fictional service area',description:'Exterior wash',rating:0,reviews_count:0};
let root,host;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;host=document.createElement('div');document.body.appendChild(host);root=createRoot(host);});
afterEach(async()=>{await act(async()=>root.unmount());host.remove();});
const render=async node=>act(async()=>root.render(node));
const t=id=>host.querySelector(`[data-testid="${id}"]`);
test('representative car wash photo and service price, no credit or payment controls before adding to cart',async()=>{
 const add=jest.fn();await render(<ServiceDetailsStep service={service} onAdd={add}/>);
 expect(t('representative-car-wash').textContent).toContain('not a photo of this partner');expect(t('representative-car-wash').querySelector('img').getAttribute('src')).toContain('car-wash-representative');
 expect(host.textContent).toContain('₹599');expect(host.textContent).toContain('45 min');expect(host.textContent).not.toMatch(/booking credit|payment choice|coupon|checkout/i);
 await act(async()=>t('add-to-cart-btn').click());expect(add).toHaveBeenCalledTimes(1);
 await render(<ServiceDetailsStep service={{...service,title:'Bike wash'}} onAdd={add}/>);expect(t('representative-car-wash')).toBeNull();expect(isCarWashListing({title:'Car Washing Service'})).toBe(true);
});
test('India-time slot is deterministic across device time zone, invalid and elapsed times fail closed',()=>{
 const before=Date.parse('2035-01-01T00:00:00Z');expect(validRequestedSlot('2035-01-05T10:30',before)).toBe('2035-01-05T05:00:00.000Z');
 expect(validRequestedSlot('2035-02-30T10:30',before)).toBeNull();expect(validRequestedSlot('2020-01-05T10:30',before)).toBeNull();expect(validRequestedSlot('',before)).toBeNull();
});
test('cart blocks missing requested date then enables review, not payment; exact address and notes remain editable',async()=>{
 const next=jest.fn();const props={service,address:'Flat 2B, lane 1\nNear park',notes:'Use side entrance',setAddress:jest.fn(),setNotes:jest.fn(),setScheduledDate:jest.fn(),onContinue:next,onBack:jest.fn()};
 await render(<CartStep {...props} scheduledDate=""/>);expect(t('continue-checkout-btn').disabled).toBe(true);expect(host.textContent).not.toContain('Booking payment choice');
 await render(<CartStep {...props} scheduledDate="2035-01-05T10:30"/>);expect(t('continue-checkout-btn').disabled).toBe(false);expect(t('booking-address-input').value).toBe(props.address);expect(t('booking-notes-input').value).toBe(props.notes);await act(async()=>t('continue-checkout-btn').click());expect(next).toHaveBeenCalledTimes(1);
});
test('checkout summary retains exact requested IST, address, notes, and only here discloses credits',async()=>{
 const edit=jest.fn();const addr='Flat 2B, lane 1\nNear park';await render(<CheckoutSummary service={service} scheduledDate="2035-01-05T10:30" address={addr} notes="Use side entrance" user={{credits:5}} qaLoginOnly onEdit={edit}/>);
 expect(t('checkout-address').textContent).toBe(addr);expect(t('checkout-slot').textContent).toContain('10:30');expect(t('checkout-slot').textContent).toContain('IST');expect(host.textContent).toContain('Use side entrance');expect(t('checkout-credit-disclosure').textContent).toContain('Available booking credits: 5');expect(t('checkout-credit-disclosure').textContent).toContain('five request credits');await act(async()=>t('edit-cart-btn').click());expect(edit).toHaveBeenCalledTimes(1);
});
test('booking progress is accessible and does not provide step buttons to bypass validation',async()=>{
 await render(<BookingProgress step="cart"/>);expect(host.querySelector('[aria-current=step]').textContent).toContain('Cart');expect(host.querySelector('button')).toBeNull();
});
test('cash launch has no credit paywall or balance but service price remains payable',async()=>{
 await render(<CheckoutSummary service={service} scheduledDate="2035-01-05T10:30" address="Fictional address" notes="" user={{credits:0}} bookingCreditsRequired={false} onEdit={jest.fn()}/>);
 expect(t('checkout-credit-disclosure').textContent).toContain('No booking credit or subscription is required');
 expect(t('checkout-credit-disclosure').textContent).not.toContain('Available booking credits');
 expect(host.textContent).toContain('₹599');
});
