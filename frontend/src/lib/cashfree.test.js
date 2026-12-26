import axios from 'axios';
import {newCashfreeCheckout,openCashfree,getCashfreeConfig,disabledCashfree} from './cashfree';
jest.mock('axios');
beforeEach(()=>{
 jest.resetAllMocks();sessionStorage.clear();
 Object.defineProperty(window,'crypto',{configurable:true,value:{randomUUID:()=> 'c21f4aa5-bfba-45b7-9a00-555be12e2f4a'}});
});
afterEach(()=>{delete window.Cashfree;});
test('booking checkout verifies status on backend',async()=>{
 const checkout=jest.fn().mockResolvedValue({});
 window.Cashfree=jest.fn(()=>({checkout}));
 axios.post.mockResolvedValueOnce({data:{order_id:'ep_0123456789abcdef0123456789abcdef',payment_session_id:'qa-session',mode:'sandbox'}}).mockResolvedValueOnce({data:{status:'paid',kind:'booking'}});
 expect(await newCashfreeCheckout({kind:'booking',service_id:'fictional'})).toEqual({status:'paid',kind:'booking'});
 expect(window.Cashfree).toHaveBeenCalledWith({mode:'sandbox'});
 expect(checkout).toHaveBeenCalledWith({paymentSessionId:'qa-session',redirectTarget:'_modal'});
 expect(axios.post.mock.calls[1][0]).toContain('/cashfree/checkout/ep_0123456789abcdef0123456789abcdef/confirm');
});
test('unconfirmed sandbox checkout remains pending',async()=>{
 window.Cashfree=()=>({checkout:jest.fn().mockResolvedValue({})});
 axios.post.mockResolvedValueOnce({data:{status:'pending'}});
 expect(await openCashfree({order_id:'ep_0123456789abcdef0123456789abcdef',payment_session_id:'qa-session',mode:'sandbox'})).toEqual({status:'pending'});
});
test('subscription uses same sandbox checkout',async()=>{
 window.Cashfree=()=>({checkout:jest.fn().mockResolvedValue({})});
 axios.post.mockResolvedValueOnce({data:{order_id:'ep_abcdef0123456789abcdef0123456789',payment_session_id:'qa-session',mode:'sandbox'}}).mockResolvedValueOnce({data:{status:'paid',kind:'subscription'}});
 expect(await newCashfreeCheckout({kind:'subscription',plan:'yearly'})).toEqual({status:'paid',kind:'subscription'});
 expect(axios.post.mock.calls[0][1]).toMatchObject({kind:'subscription',plan:'yearly'});
});

 test('production SDK requires a production-labelled live order and backend confirmation',async()=>{
  window.Cashfree=jest.fn(()=>({checkout:jest.fn().mockResolvedValue({})}));
  axios.post.mockResolvedValueOnce({data:{status:'paid',mode:'production'}});
  expect(await openCashfree({order_id:'epl_0123456789abcdef0123456789abcdef',payment_session_id:'fictional-live-session',mode:'production'},'production')).toEqual({status:'paid',mode:'production'});
  expect(window.Cashfree).toHaveBeenCalledWith({mode:'production'});
 });
 test('environment mismatch never opens SDK',async()=>{
  window.Cashfree=jest.fn();
  await expect(openCashfree({order_id:'ep_0123456789abcdef0123456789abcdef',payment_session_id:'test',mode:'production'},'production')).rejects.toThrow();
  await expect(openCashfree({order_id:'epl_0123456789abcdef0123456789abcdef',payment_session_id:'test',mode:'production'},'sandbox')).rejects.toThrow();
  expect(window.Cashfree).not.toHaveBeenCalled();
 });
 test('live subscription blocked before API call',async()=>{
  await expect(newCashfreeCheckout({kind:'subscription',plan:'monthly'},'production','fictional-user')).rejects.toThrow();
  expect(axios.post).not.toHaveBeenCalled();
 });

 test('misconfigured or wrong-origin live UI config disables checkout',async()=>{
  axios.get.mockResolvedValueOnce({data:{mode:'production',booking:true,subscription:true,public_origin:'https://fictional-other.example.com'}});
  expect(await getCashfreeConfig()).toEqual(disabledCashfree);
 });
 test('production retry keeps same request id and never opens on timeout',async()=>{
  const {TextEncoder}=require('util');global.TextEncoder=TextEncoder;
  const randomUUID=jest.fn().mockReturnValueOnce('c21f4aa5-bfba-45b7-9a00-555be12e2f4a').mockReturnValueOnce('11b33c21-cccc-4444-7777-111111111111');
  Object.defineProperty(window,'crypto',{configurable:true,value:{randomUUID,subtle:{digest:jest.fn().mockResolvedValue(new Uint8Array(32).buffer)}}});
  window.Cashfree=jest.fn(()=>({checkout:jest.fn().mockResolvedValue({})}));
  const data={kind:'booking',service_id:'fictional-service',service_address:'Fictional address'};
  axios.post.mockRejectedValueOnce(new Error('fictional timeout'));
  await expect(newCashfreeCheckout(data,'production','fictional-user')).rejects.toThrow();
  expect(window.Cashfree).not.toHaveBeenCalled();
  axios.post.mockResolvedValueOnce({data:{order_id:'epl_0123456789abcdef0123456789abcdef',payment_session_id:'fictional-live-session',mode:'production'}}).mockResolvedValueOnce({data:{status:'pending',mode:'production'}});
  expect((await newCashfreeCheckout(data,'production','fictional-user')).status).toBe('pending');
  expect(randomUUID).toHaveBeenCalledTimes(1);
  expect(axios.post.mock.calls[0][1].request_id).toBe(axios.post.mock.calls[1][1].request_id);
 });
