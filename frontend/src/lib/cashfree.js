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
export const disabledCashfree={mode:'disabled',booking:false,subscription:false};
export async function getCashfreeConfig(){
  try{
    const config=(await axios.get(`${API}/cashfree/config`)).data;
    if(!['sandbox','production'].includes(config?.mode)||config.mode==='production'&&config.public_origin!==window.location.origin)return disabledCashfree;
    // Never assume checkout is active if a config field is missing. Server is authoritative.
    return {...config,booking:config.booking===true,subscription:config.mode==='sandbox'&&config.subscription===true};
  }catch{return disabledCashfree;}
}
export const confirmCashfree=async id=>(await axios.post(`${API}/cashfree/checkout/${encodeURIComponent(id)}/confirm`)).data;
export async function openCashfree(order,expectedMode=order?.mode){
  const mode=order?.mode;
  if(!['sandbox','production'].includes(mode)||mode!==expectedMode||!order.payment_session_id||!order.order_id||
     !(mode==='sandbox'?/^ep_[a-f0-9]{32}$/:/^epl_[a-f0-9]{32}$/).test(order.order_id)){
    throw new Error('Checkout environment could not be verified. No payment opened.');
  }
  const Cashfree=await load();
  await Cashfree({mode}).checkout({paymentSessionId:order.payment_session_id,redirectTarget:'_modal'});
  return confirmCashfree(order.order_id);
}
// Production retries with the same unchanged booking details keep the same UUID.
// Store a digest, not private address/notes/member details, in session storage.
async function liveRetryKey(data,scope){
  if(!scope||!window.crypto?.subtle||!window.crypto?.randomUUID)throw new Error('Secure checkout unavailable');
  const raw=new TextEncoder().encode(JSON.stringify({scope,data}));
  const digest=Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256',raw)),b=>b.toString(16).padStart(2,'0')).join('');
  return 'ep-live-payment-'+digest;
}
export async function newCashfreeCheckout(data,mode='sandbox',scope=''){
  if(!['sandbox','production'].includes(mode)||mode==='production'&&data.kind!=='booking')
    throw new Error('Checkout unavailable for this purchase');
  const retryKey=mode==='production'?await liveRetryKey(data,scope):null;
  let requestId=retryKey?sessionStorage.getItem(retryKey):null;
  if(!requestId){requestId=window.crypto.randomUUID();if(retryKey)sessionStorage.setItem(retryKey,requestId);}
  const response=await axios.post(`${API}/cashfree/checkout`,{...data,request_id:requestId});
  const result=await openCashfree(response.data,mode);
  if(retryKey&&['paid','expired'].includes(result.status))sessionStorage.removeItem(retryKey);
  return result;
}
