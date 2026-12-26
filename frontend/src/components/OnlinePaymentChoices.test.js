import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import {OnlinePaymentChoices} from './OnlinePaymentChoices';
jest.mock('./ui/button',()=>({Button:({children,...props})=><button {...props}>{children}</button>}));
let host,root,onPay,onAcceptPolicy;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;host=document.createElement('div');document.body.appendChild(host);root=createRoot(host);onPay=jest.fn();onAcceptPolicy=jest.fn();});
afterEach(async()=>{await act(async()=>root.unmount());host.remove();});
const config={mode:'sandbox',booking:true};
const production={mode:'production',booking:true,terms_url:'https://fictional.example/terms',refund_policy_url:'https://fictional.example/refunds',policy_version:'fictional'};
const render=async(props)=>act(async()=>root.render(<OnlinePaymentChoices config={config} eligible={true} amountPaise={100} priceLabel="₹1" onPay={onPay} onAcceptPolicy={onAcceptPolicy} {...props}/>));
const button=()=>host.querySelector('[data-testid="cashfree-booking-btn"]');
const text=()=>host.textContent;
test('inactive merchant explains supported families without offering a fake payment action',async()=>{
 await render({config:{mode:'disabled',booking:false}});
 for(const method of ['UPI','Credit / debit card','Net banking','Wallets'])expect(text()).toContain(method);
 expect(text()).toContain('Not available');expect(text()).toContain('not enabled');expect(button()).toBeNull();expect(onPay).not.toHaveBeenCalled();
 expect(host.querySelector('input')).toBeNull();
});
test('sandbox offers one hosted gateway action at server-owned quote and labels no real money',async()=>{
 await render({});expect(button().textContent).toContain('₹1');expect(text()).toContain('no real money collected');expect(host.querySelectorAll('button')).toHaveLength(1);expect(host.querySelector('input')).toBeNull();await act(async()=>button().click());expect(onPay).toHaveBeenCalledTimes(1);
});
test.each([{eligible:false},{amountPaise:99},{quoteMismatch:true},{config:{mode:'unexpected',booking:true}}])('ineligible or mismatched quote never opens online checkout',async(props)=>{
 await render(props);expect(button()).toBeNull();expect(onPay).not.toHaveBeenCalled();
});
test('matched enquiry disables otherwise eligible payment until removed',async()=>{
 await render({matched:true});expect(button().disabled).toBe(true);await act(async()=>button().click());expect(onPay).not.toHaveBeenCalled();expect(text()).toContain('Turn off matched-partner enquiry');
 await render({matched:false});expect(button().disabled).toBe(false);
});
test('production requires current policies, address and consent; no card-entry fields stored',async()=>{
 await render({config:production,address:'',acceptedPolicy:false});expect(button().disabled).toBe(true);expect(host.querySelectorAll('input')).toHaveLength(1);expect(host.querySelector('input').type).toBe('checkbox');
 await render({config:production,address:'Fictional address',acceptedPolicy:true,loading:true});expect(button().disabled).toBe(true);
 await render({config:production,address:'Fictional address',acceptedPolicy:true});expect(button().disabled).toBe(false);await act(async()=>button().click());expect(onPay).toHaveBeenCalledTimes(1);
 await render({config:{...production,policy_version:null},address:'Fictional address',acceptedPolicy:true});expect(button()).toBeNull();
});
