// Real Cloudflare Turnstile widget, activated only after explicit build gate
// and server-provided public capability. No dummy keys or local proof bypass.
const URL='https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
const ACTIONS=new Set(['signup-begin','signup-verify','signin-begin','signin-verify','deletion-request-begin','deletion-request-verify','deletion-withdraw-begin','deletion-withdraw-verify']);
const KEY=/^0x[A-Za-z0-9_-]{16,126}$/;
let scriptPromise;
function widgetScript(){
 if(window.turnstile?.render && window.turnstile?.remove)return Promise.resolve(window.turnstile);
 if(scriptPromise)return scriptPromise;
 scriptPromise=new Promise((resolve,reject)=>{
  const node=document.createElement('script');node.src=URL;node.async=true;node.defer=true;
  let done=false;
  const finish=(error)=>{if(done)return;done=true;clearTimeout(timer);node.onload=null;node.onerror=null;
   if(error||!window.turnstile?.render||!window.turnstile?.remove){node.remove();scriptPromise=null;reject(new Error('Security check unavailable'));}
   else resolve(window.turnstile);
  };
  const timer=setTimeout(()=>finish(true),15000);
  node.onload=()=>finish(false);node.onerror=()=>finish(true);document.head.appendChild(node);
 });
 return scriptPromise;
}
export async function requestBinding(action,data){
 if(!ACTIONS.has(action)||!data||!/^\+91[6-9]\d{9}$/.test(data.phone||'')||!/^([a-f0-9]{64})$/.test(data.client_nonce||''))throw new Error('Invalid verification request');
 const ch=data.challenge_id||'';
 if(action.endsWith('-begin')?Boolean(ch):!(/^[A-Za-z0-9_-]{43}$/.test(ch)))throw new Error('Invalid verification request');
 const bytes=new TextEncoder().encode(JSON.stringify([action,data.client_nonce,data.phone,ch]));
 if(!globalThis.crypto?.subtle)throw new Error('Secure verification unavailable');
 return Array.from(new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
}
export class TurnstileClient{
 constructor(){this.config=null;this.busy=false;}
 ready(){return window.isSecureContext===true&&window.location.protocol==='https:'&&Boolean(globalThis.crypto?.subtle);}
 configure(config){
  if(!this.ready()||!config||config.provider!=='turnstile'||!KEY.test(config.site_key||'')||config.hostname!==window.location.hostname)return false;
  this.config={siteKey:config.site_key,hostname:config.hostname};return true;
 }
 async acquire(action,data,signal){
  if(!this.config||!this.ready()||this.busy||signal?.aborted)throw new Error('Security check unavailable');
  this.busy=true;
  try {
   const binding=await requestBinding(action,data);
   const api=await widgetScript();
   if(signal?.aborted||window.location.hostname!==this.config.hostname)throw new Error('Security check unavailable');
   return await new Promise((resolve,reject)=>{
    let id,done=false;
    const dialog=document.createElement('dialog');dialog.setAttribute('aria-label','Security verification');
    const title=document.createElement('h2');title.textContent='Verify this request';title.className='text-lg font-semibold';
    const slot=document.createElement('div');slot.setAttribute('aria-live','polite');
    const close=document.createElement('button');close.type='button';close.textContent='Cancel';close.className='btn-secondary';
    dialog.className='glass-card p-4';dialog.append(title,slot,close);document.body.appendChild(dialog);
    const finish=(token)=>{
     if(done)return;done=true;clearTimeout(timer);signal?.removeEventListener('abort',abort);
     try{if(id!==undefined)api.remove(id);}catch{}
     dialog.remove();
     if(typeof token==='string'&&token.length>0&&token.length<=2048&&!signal?.aborted)resolve(token);
     else reject(new Error('Security check unavailable'));
    };
    const abort=()=>finish(null),timer=setTimeout(abort,120000);
    signal?.addEventListener('abort',abort,{once:true});
    close.addEventListener('click',abort);dialog.addEventListener('cancel',e=>{e.preventDefault();abort();});
    try {
     if(signal?.aborted){abort();return;}
     if(typeof dialog.showModal!=='function'){abort();return;}
     dialog.showModal();close.focus();
     id=api.render(slot,{sitekey:this.config.siteKey,action,cData:binding,theme:'auto',size:'flexible',
      retry:'never','refresh-expired':'never','refresh-timeout':'never','response-field':false,
      callback:token=>finish(token),'error-callback':()=>{abort();return true;},'expired-callback':abort,'timeout-callback':abort,'unsupported-callback':abort});
     if(done&&id!==undefined)try{api.remove(id);}catch{}
    }catch{abort();}
   });
  }finally{this.busy=false;}
 }
}
export function getPublicRiskClient(){
 if(process.env.REACT_APP_PUBLIC_MOBILE_TURNSTILE_ENABLED!=='1')return null;
 const client=new TurnstileClient();
 return client.ready()?client:null;
}
