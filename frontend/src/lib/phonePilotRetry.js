// The private pilot's recovery key is browser-bound and activation-scoped.
// Persist only an opaque activation ID and random browser seed, never phone, OTP,
// account identity or challenge. Same input derives same key after reload/restart;
// a different mobile, activation or browser derives a distinct key.
const STORAGE_KEY='endlesspath:phone-pilot-browser-seed-v1';
const HEX64=/^[a-f0-9]{64}$/;
const hex=bytes=>Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
const unhex=value=>Uint8Array.from(value.match(/../g),x=>parseInt(x,16));
const canonicalPhone=value=>{
  const cleaned=String(value??'').replace(/[\s-]/g,'');
  return /^[6-9][0-9]{9}$/.test(cleaned)?'+91'+cleaned:cleaned;
};
export function isPilotActivation(value){return typeof value==='string'&&HEX64.test(value);}
function getSeed(activation){
  let value;
  try{
    value=JSON.parse(localStorage.getItem(STORAGE_KEY)||'null');
    if(value?.activation===activation&&typeof value.seed==='string'&&HEX64.test(value.seed))return value.seed;
    const seed=hex(window.crypto.getRandomValues(new Uint8Array(32)));
    localStorage.setItem(STORAGE_KEY,JSON.stringify({activation,seed}));
    const saved=JSON.parse(localStorage.getItem(STORAGE_KEY)||'null');
    if(saved?.activation!==activation||typeof saved.seed!=='string'||!HEX64.test(saved.seed))throw new Error('Storage unavailable');
    return saved.seed;
  }catch{throw new Error('This browser cannot safely retain the verification request. Use a supported browser.');}
}
export function clearPilotBrowserSeed(){try{localStorage.removeItem(STORAGE_KEY);}catch{}}
export async function pilotClientRequestId(activation,phone){
  if(!isPilotActivation(activation)||!window.crypto?.getRandomValues||!window.crypto?.subtle)throw new Error('Secure verification is unavailable on this browser.');
  // Serialize first seed creation across same-origin tabs when the browser offers Web Locks.
  const seed=typeof navigator!=='undefined'&&navigator.locks?.request
    ? await navigator.locks.request(STORAGE_KEY,()=>getSeed(activation))
    : getSeed(activation);
  const key=await window.crypto.subtle.importKey('raw',unhex(seed),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const input=new TextEncoder().encode('endlesspath-phone-retry-v1:'+activation+':'+canonicalPhone(phone));
  return hex(new Uint8Array(await window.crypto.subtle.sign('HMAC',key,input)));
}
