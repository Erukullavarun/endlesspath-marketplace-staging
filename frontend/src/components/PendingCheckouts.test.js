import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {PendingCheckouts} from './PendingCheckouts';
import {confirmCashfree,openCashfree} from '../lib/cashfree';
jest.mock('axios');
jest.mock('../context/AuthContext',()=>({API:'/api',apiErrorMessage:(_,fallback)=>fallback}));
jest.mock('../lib/cashfree',()=>({confirmCashfree:jest.fn(),openCashfree:jest.fn()}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),info:jest.fn(),error:jest.fn()}}));
jest.mock('./ui/button',()=>({Button:({children,...props})=><button {...props}>{children}</button>}));
const order={order_id:'ep_0123456789abcdef0123456789abcdef',label:'Fictional service',amount_paise:100,mode:'sandbox',status:'created',has_session:true,can_check:true,can_resume:true};
let host,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;jest.resetAllMocks();host=document.createElement('div');document.body.appendChild(host);root=createRoot(host);});
afterEach(async()=>{await act(async()=>root.unmount());host.remove();});
const mount=async(props={})=>act(async()=>root.render(<PendingCheckouts {...props}/>));
const button=t=>[...host.querySelectorAll('button')].find(b=>b.textContent===t);
const click=async(t)=>act(async()=>button(t).click());
test('disabled checkout environment does not show fictional history error',async()=>{
 axios.get.mockRejectedValueOnce({response:{status:503,data:{detail:'Sandbox payments are not available in this environment'}}});
 await mount();expect(host.textContent).toBe('');
});
test('unavailable checkout history is visible and retry restores pending status',async()=>{
 axios.get.mockRejectedValueOnce(new Error('fictional outage')).mockResolvedValueOnce({data:[order]});
 await mount();expect(host.querySelector('[role=alert]').textContent).toContain('Do not start another payment');
 await click('Retry payment status');expect(host.textContent).toContain('Payment not confirmed yet');expect(host.textContent).toContain('sandbox, no real money');expect(button('Resume checkout').disabled).toBe(false);
});
test('check failure retains existing checkout and prevents stale resume until retry',async()=>{
 axios.get.mockResolvedValue({data:[order]});confirmCashfree.mockRejectedValueOnce(new Error('fictional timeout'));
 await mount();await click('Check status');expect(host.textContent).toContain('last loaded record');expect(button('Resume checkout').disabled).toBe(true);
 await click('Retry payment status');expect(button('Resume checkout').disabled).toBe(false);
 expect(openCashfree).not.toHaveBeenCalled();
});
test('confirmed existing paid checkout refreshes booking and does not reopen SDK',async()=>{
 axios.get.mockResolvedValueOnce({data:[order]}).mockResolvedValueOnce({data:[]});confirmCashfree.mockResolvedValueOnce({status:'paid'});const onPaid=jest.fn();
 await mount({onPaid});await click('Resume checkout');expect(confirmCashfree).toHaveBeenCalledWith(order.order_id);expect(onPaid).toHaveBeenCalledTimes(1);expect(openCashfree).not.toHaveBeenCalled();expect(axios.post).not.toHaveBeenCalled();expect(host.textContent).toBe('');
});
