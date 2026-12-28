export const MOBILE_CONSENT='mobile-signup-sms-v1';
const ACTIONS=['signup-begin','signup-verify','signin-begin','signin-verify'];
export function canonicalMobile(raw){
 const value=typeof raw==='string'?raw.replace(/[\s-]/g,''):'';
 return /^\+91[6-9]\d{9}$/.test(value)?value:/^[6-9]\d{9}$/.test(value)?'+91'+value:null;
}
export function freshNonce(){
 if(!globalThis.crypto?.getRandomValues)throw new Error('Secure verification unavailable');
 return Array.from(globalThis.crypto.getRandomValues(new Uint8Array(32)),x=>x.toString(16).padStart(2,'0')).join('');
}
export function validChallenge(data){return typeof data?.challenge_id==='string'&&/^[A-Za-z0-9_-]{43}$/.test(data.challenge_id)&&Number.isInteger(data.expires_in)&&data.expires_in>0&&data.expires_in<=300&&!data.access_token;}
export async function riskProof(client,action,data,signal){
 if(!ACTIONS.includes(action)||client?.ready?.()!==true||typeof client.acquire!=='function')throw new Error('Verification unavailable');
 const token=await client.acquire(action,data,signal);
 if(typeof token!=='string'||!token.length||token.length>2048)throw new Error('Verification unavailable');
 return token;
}
