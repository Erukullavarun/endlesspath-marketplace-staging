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
    if(!['sandbox','production'].includes(config?.mode)||config.mode==='production'&&config.public_origin!==window.location.origin){
      return typeof config?.booking_credits_required==='boolean'?{...disabledCashfree,booking_credits_required:config.booking_credits_required}:disabledCashfree;
    }
    return {...config,booking:config.booking===true,subscription:config.mode==='sandbox'&&config.subscription===true};
  }catch{return disabledCashfree;}
}
export async function getCashfreeEligibility(serviceId,mode){
  try{
    const {data}=await axios.get(`${API}/cashfree/eligibility/${encodeURIComponent(serviceId)}`);
    if(data?.allowed===true&&data.mode===mode&&Number.isSafeInteger(data.amount_paise)&&data.amount_paise>=100){
      return {allowed:true,amount_paise:data.amount_paise};
    }
  }catch{}
  return {allowed:false,amount_paise:null};
}
export const confirmCashfree=async id=>(await axios.post(`${API}/cashfree/checkout/${encodeURIComponent(id)}/confirm`)).data;
const validOrderId=(id,mode)=>typeof id==='string'&&(mode==='sandbox'?/^ep_[a-f0-9]{32}$/:/^epl_[a-f0-9]{32}$/).test(id);
const terminalResult=status=>['paid','review','expired'].includes(status);
export async function openCashfree(order,expectedMode=order?.mode){
  const mode=order?.mode;
  if(!['sandbox','production'].includes(mode)||mode!==expectedMode||!validOrderId(order?.order_id,mode)){
    throw new Error('Checkout environment could not be verified. No payment opened.');
  }
  // The server may have reconciled a same-key retry already. Never reopen SDK.
  if(terminalResult(order.status))return order;
  if(typeof order.payment_session_id!=='string'||!order.payment_session_id){
    throw new Error('Checkout session is unavailable. Check existing payment status before retrying.');
  }
  try{
    const Cashfree=await load();
    await Cashfree({mode}).checkout({paymentSessionId:order.payment_session_id,redirectTarget:'_modal'});
  }catch{
    // Closing or an SDK error is not evidence of payment failure or success.
    // The signed webhook / authoritative server Get Order is still decisive.
  }
  try{return await confirmCashfree(order.order_id);}
  catch{throw new Error('Payment outcome not confirmed. Check your existing checkout before trying again.');}
}
// Same logical sandbox or live retry uses the original UUID, never raw
// private address/notes/member details in session storage. Modes cannot mix.
async function checkoutRetryKey(data,scope,mode){
  if(!scope||!window.crypto?.subtle||!window.crypto?.randomUUID)throw new Error('Secure checkout unavailable');
  const raw=new TextEncoder().encode(JSON.stringify({mode,scope,data}));
  const digest=Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256',raw)),b=>b.toString(16).padStart(2,'0')).join('');
  return 'ep-payment-'+mode+'-'+digest;
}
export async function newCashfreeCheckout(data,mode='sandbox',scope=''){
  if(!['sandbox','production'].includes(mode)||mode==='production'&&data.kind!=='booking')
    throw new Error('Checkout unavailable for this purchase');
  const retryKey=await checkoutRetryKey(data,scope,mode);
  let requestId=sessionStorage.getItem(retryKey);
  if(!requestId){requestId=window.crypto.randomUUID();sessionStorage.setItem(retryKey,requestId);}
  const response=await axios.post(`${API}/cashfree/checkout`,{...data,request_id:requestId});
  const result=await openCashfree(response.data,mode);
  if(['paid','expired'].includes(result.status))sessionStorage.removeItem(retryKey);
  return result;
}
