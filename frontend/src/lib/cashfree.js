import axios from 'axios';
import {API} from '../context/AuthContext';
let sdk;
const load=()=>{
  if(window.Cashfree)return Promise.resolve(window.Cashfree);
  if(!sdk)sdk=new Promise((resolve,reject)=>{
    const script=document.createElement('script');
    script.src='https://sdk.cashfree.com/js/v3/cashfree.js';
    script.async=true;
    script.onload=()=>window.Cashfree?resolve(window.Cashfree):reject(new Error('Checkout unavailable'));
    script.onerror=()=>{script.remove();reject(new Error('Checkout unavailable'));};
    document.head.appendChild(script);
  }).catch(e=>{sdk=undefined;throw e;});
  return sdk;
};
export const confirmCashfree=async id=>(await axios.post(`${API}/cashfree/checkout/${id}/confirm`)).data;
export async function openCashfree(order){
  const Cashfree=await load();
  await Cashfree({mode:'sandbox'}).checkout({paymentSessionId:order.payment_session_id,redirectTarget:'_modal'});
  return confirmCashfree(order.order_id);
}
export async function newCashfreeCheckout(data){
  const r=await axios.post(`${API}/cashfree/checkout`,{...data,request_id:window.crypto.randomUUID()});
  return openCashfree(r.data);
}
