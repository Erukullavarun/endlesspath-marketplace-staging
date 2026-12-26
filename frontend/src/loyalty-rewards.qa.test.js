import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {EliteRewards} from './components/EliteRewards';
jest.mock('axios',()=>({__esModule:true,default:{post:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api'}));
const issued={id:'milestone-1',status:'issued',amount_paise:1000,payout_transferred:false};
const enabled={enabled:true,qa_only:true,payout_enabled:false,block_size:6,progress:2,reward_amount_paise:1000,rewards:[issued]};
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);axios.post.mockReset();});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
const render=async(id='fictional')=>act(async()=>root.render(<EliteRewards customerId={id} key={id}/>));
test('non-Elite or unavailable authority hides reward UI entirely',async()=>{
 axios.post.mockResolvedValue({data:{enabled:false,payout_enabled:false}});
 await render();expect(div.querySelector('[data-testid="elite-rewards"]')).toBeNull();
 expect(div.textContent).toBe('');
});
test('fixed amount, complete progress and no payout claim; reveal is server-backed',async()=>{
 axios.post.mockResolvedValueOnce({data:enabled});
 await render();expect(div.textContent).toContain('2 / 6 toward your next reward');
 expect(div.textContent).toContain('₹10 guaranteed');
 expect(div.textContent).toContain('No entry fee, no random prize');
 const button=div.querySelector('[data-testid="loyalty-reveal-milestone-1"]');
 axios.post.mockResolvedValueOnce({data:{...issued,status:'payout_pending'}});
 await act(async()=>{button.click();button.click();});
 expect(axios.post.mock.calls.filter(([url])=>url.includes('/reveal'))).toHaveLength(1);
 expect(div.textContent).toContain('₹10 revealed');
 expect(div.textContent).toContain('Payout pending: no money transferred');
 expect(div.querySelector('[data-testid="loyalty-reveal-milestone-1"]')).toBeNull();
});
test('on hold exposes no reveal or cash transfer',async()=>{
 axios.post.mockResolvedValue({data:{...enabled,rewards:[{...issued,status:'on_hold'}]}});
 await render();expect(div.textContent).toContain('Reward on hold');
 expect(div.querySelector('[data-testid="loyalty-reveal-milestone-1"]')).toBeNull();
});
test('rejects late preceding customer response after account change',async()=>{
 let delayed;axios.post.mockImplementationOnce(()=>new Promise(resolve=>{delayed=resolve;}));
 await render('customer-a');
 axios.post.mockResolvedValueOnce({data:{enabled:false,payout_enabled:false}});
 await render('customer-b');
 await act(async()=>delayed({data:enabled}));
 expect(div.textContent).toBe('');
});
test('403 at attempted reveal removes Elite panel when authority changed',async()=>{
 axios.post.mockResolvedValueOnce({data:enabled});
 await render();
 axios.post.mockRejectedValueOnce({response:{status:403}});
 await act(async()=>div.querySelector('[data-testid="loyalty-reveal-milestone-1"]').click());
 expect(div.textContent).toBe('');
});
