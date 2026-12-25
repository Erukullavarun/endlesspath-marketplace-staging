import axios from 'axios';
import {newCashfreeCheckout,openCashfree} from './cashfree';
jest.mock('axios');
beforeEach(()=>{
 jest.resetAllMocks();
 Object.defineProperty(window,'crypto',{configurable:true,value:{randomUUID:()=> 'c21f4aa5-bfba-45b7-9a00-555be12e2f4a'}});
});
afterEach(()=>{delete window.Cashfree;});
test('booking checkout verifies status on backend',async()=>{
 const checkout=jest.fn().mockResolvedValue({});
 window.Cashfree=jest.fn(()=>({checkout}));
 axios.post.mockResolvedValueOnce({data:{order_id:'qa-order',payment_session_id:'qa-session'}}).mockResolvedValueOnce({data:{status:'paid',kind:'booking'}});
 expect(await newCashfreeCheckout({kind:'booking',service_id:'fictional'})).toEqual({status:'paid',kind:'booking'});
 expect(window.Cashfree).toHaveBeenCalledWith({mode:'sandbox'});
 expect(checkout).toHaveBeenCalledWith({paymentSessionId:'qa-session',redirectTarget:'_modal'});
 expect(axios.post.mock.calls[1][0]).toContain('/cashfree/checkout/qa-order/confirm');
});
test('unconfirmed sandbox checkout remains pending',async()=>{
 window.Cashfree=()=>({checkout:jest.fn().mockResolvedValue({})});
 axios.post.mockResolvedValueOnce({data:{status:'pending'}});
 expect(await openCashfree({order_id:'qa-order',payment_session_id:'qa-session'})).toEqual({status:'pending'});
});
test('subscription uses same sandbox checkout',async()=>{
 window.Cashfree=()=>({checkout:jest.fn().mockResolvedValue({})});
 axios.post.mockResolvedValueOnce({data:{order_id:'qa-sub',payment_session_id:'qa-session'}}).mockResolvedValueOnce({data:{status:'paid',kind:'subscription'}});
 expect(await newCashfreeCheckout({kind:'subscription',plan:'yearly'})).toEqual({status:'paid',kind:'subscription'});
 expect(axios.post.mock.calls[0][1]).toMatchObject({kind:'subscription',plan:'yearly'});
});
