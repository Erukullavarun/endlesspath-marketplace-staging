import axios from 'axios';
import {newCashfreeCheckout,openCashfree,getCashfreeConfig,disabledCashfree} from './cashfree';
jest.mock('axios');
beforeEach(()=>{
 jest.resetAllMocks();sessionStorage.clear();
 const {TextEncoder}=require('util');global.TextEncoder=TextEncoder;
 Object.defineProperty(window,'crypto',{configurable:true,value:{randomUUID:()=> 'c21f4aa5-bfba-45b7-9a00-555be12e2f4a',subtle:{digest:jest.fn().mockResolvedValue(new Uint8Array(32).buffer)}}});
});
afterEach(()=>{delete window.Cashfree;});
test('booking checkout verifies status on backend',async()=>{
 const checkout=jest.fn().mockResolvedValue({});
 window.Cashfree=jest.fn(()=>({checkout}));
 axios.post.mockResolvedValueOnce({data:{order_id:'ep_0123456789abcdef0123456789abcdef',payment_session_id:'qa-session',mode:'sandbox'}}).mockResolvedValueOnce({data:{status:'paid',kind:'booking'}});
 expect(await newCashfreeCheckout({kind:'booking',service_id:'fictional'},'sandbox','fixture-user')).toEqual({status:'paid',kind:'booking'});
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
 expect(await newCashfreeCheckout({kind:'subscription',plan:'yearly'},'sandbox','fixture-user')).toEqual({status:'paid',kind:'subscription'});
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

test('sandbox ambiguous creation retry uses identical scoped UUID',async()=>{
 const data={kind:'booking',service_id:'fixture',expected_amount_paise:100};
 const randomUUID=jest.fn().mockReturnValueOnce('c21f4aa5-bfba-45b7-9a00-555be12e2f4a');
 Object.defineProperty(window,'crypto',{configurable:true,value:{randomUUID,subtle:{digest:jest.fn().mockResolvedValue(new Uint8Array(32).buffer)}}});
 window.Cashfree=jest.fn(()=>({checkout:jest.fn().mockResolvedValue({})}));
 axios.post.mockRejectedValueOnce(new Error('lost checkout response'));
 await expect(newCashfreeCheckout(data,'sandbox','fixture-user')).rejects.toThrow();
 axios.post.mockResolvedValueOnce({data:{order_id:'ep_0123456789abcdef0123456789abcdef',payment_session_id:'test-session',mode:'sandbox'}}).mockResolvedValueOnce({data:{status:'pending'}});
 expect((await newCashfreeCheckout(data,'sandbox','fixture-user')).status).toBe('pending');
 expect(randomUUID).toHaveBeenCalledTimes(1);
 expect(axios.post.mock.calls[0][1].request_id).toBe(axios.post.mock.calls[1][1].request_id);
});
test('failed SDK callback checks authoritative order and does not claim false failure',async()=>{
 window.Cashfree=jest.fn(()=>({checkout:jest.fn().mockRejectedValue(new Error('closed'))}));
 axios.post.mockResolvedValueOnce({data:{status:'paid',mode:'sandbox'}});
 expect((await openCashfree({order_id:'ep_0123456789abcdef0123456789abcdef',payment_session_id:'session',mode:'sandbox'})).status).toBe('paid');
 expect(axios.post).toHaveBeenCalledTimes(1);
});
test('previously verified same-order terminal state never reopens SDK',async()=>{
 window.Cashfree=jest.fn();
 const terminal={order_id:'ep_0123456789abcdef0123456789abcdef',mode:'sandbox',status:'review'};
 expect(await openCashfree(terminal,'sandbox')).toEqual(terminal);
 expect(window.Cashfree).not.toHaveBeenCalled();
});
test('server quote requires matching mode and valid integer amount',async()=>{
 const {getCashfreeEligibility}=require('./cashfree');
 axios.get.mockResolvedValueOnce({data:{allowed:true,mode:'sandbox',amount_paise:100}});
 expect(await getCashfreeEligibility('fixture','sandbox')).toEqual({allowed:true,amount_paise:100});
 axios.get.mockResolvedValueOnce({data:{allowed:true,mode:'production',amount_paise:100}});
 expect((await getCashfreeEligibility('fixture','sandbox')).allowed).toBe(false);
 axios.get.mockResolvedValueOnce({data:{allowed:true,mode:'sandbox',amount_paise:99}});
 expect((await getCashfreeEligibility('fixture','sandbox')).allowed).toBe(false);
});
test('cash-only configuration retains explicit no-credit capability even with online checkout disabled',async()=>{
 axios.get.mockResolvedValueOnce({data:{mode:'disabled',booking:false,subscription:false,booking_credits_required:false}});
 expect(await getCashfreeConfig()).toEqual({...disabledCashfree,booking_credits_required:false});
});
