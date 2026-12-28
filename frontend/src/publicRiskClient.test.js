import {TurnstileClient,getPublicRiskClient,requestBinding} from './lib/publicRiskClient';
const crypto=require('crypto');
const {TextEncoder}=require('util');
Object.defineProperty(globalThis,'crypto',{configurable:true,value:crypto.webcrypto});
globalThis.TextEncoder=TextEncoder;
const PHONE='+919000003212',NONCE='a'.repeat(64),CH='A'.repeat(43),SITE='0x'+'S'.repeat(30);
const begin={phone:PHONE,client_nonce:NONCE},verify={...begin,challenge_id:CH};
let previousShow;
beforeEach(()=>{previousShow=window.HTMLDialogElement?.prototype.showModal;if(window.HTMLDialogElement)window.HTMLDialogElement.prototype.showModal=function(){this.setAttribute('open','');};});
afterEach(()=>{delete window.turnstile;document.querySelectorAll('dialog').forEach(x=>x.remove());if(window.HTMLDialogElement)window.HTMLDialogElement.prototype.showModal=previousShow;});
test('real default build has no widget and no request',()=>{
 expect(getPublicRiskClient()).toBeNull();expect(document.querySelector('script[src*="challenges.cloudflare.com"]')).toBeNull();
});
test('binding matches server JSON serialization, changes by action nonce challenge',async()=>{
 const expected=crypto.createHash('sha256').update(JSON.stringify(['signup-begin',NONCE,PHONE,''])).digest('hex');
 expect(await requestBinding('signup-begin',begin)).toBe(expected);
 expect(await requestBinding('signin-begin',begin)).not.toBe(expected);
 expect(await requestBinding('signup-verify',verify)).not.toBe(expected);
 await expect(requestBinding('signup-verify',begin)).rejects.toThrow();await expect(requestBinding('signup-begin',{...begin,phone:'9000003212'})).rejects.toThrow();
});
test('wrong hostname dummy key and insecure context cannot configure',()=>{
 const c=new TurnstileClient();expect(c.configure({provider:'turnstile',site_key:SITE,hostname:window.location.hostname})).toBe(false);
 jest.spyOn(c,'ready').mockReturnValue(true);
 expect(c.configure({provider:'turnstile',site_key:'1x00000000000000000000AA',hostname:window.location.hostname})).toBe(false);
 expect(c.configure({provider:'turnstile',site_key:SITE,hostname:'evil.example'})).toBe(false);
 expect(c.configure({provider:'turnstile',site_key:SITE,hostname:window.location.hostname})).toBe(true);
});
test('widget action and cData explicit, no auto retry; only callback yields token and removes widget',async()=>{
 const c=new TurnstileClient();jest.spyOn(c,'ready').mockReturnValue(true);
 expect(c.configure({provider:'turnstile',site_key:SITE,hostname:window.location.hostname})).toBe(true);
 const remove=jest.fn();let params;window.turnstile={remove,render:jest.fn((node,p)=>{params=p;setTimeout(()=>p.callback('fictional-provider-response'),0);return 'fixture-widget';})};
 const result=await c.acquire('signup-begin',begin);
 expect(result).toBe('fictional-provider-response');expect(params.action).toBe('signup-begin');expect(params.cData).toBe(await requestBinding('signup-begin',begin));
 expect(params.cData).not.toContain(PHONE);expect(params.retry).toBe('never');expect(remove).toHaveBeenCalledWith('fixture-widget');expect(document.querySelector('dialog')).toBeNull();
});
test('widget failure and abort never yield proof, cleanup and no overlapping request',async()=>{
 const c=new TurnstileClient();jest.spyOn(c,'ready').mockReturnValue(true);c.configure({provider:'turnstile',site_key:SITE,hostname:window.location.hostname});
 const remove=jest.fn();window.turnstile={remove,render:jest.fn((node,p)=>{setTimeout(()=>p['error-callback'](),0);return 'fixture-error';})};
 await expect(c.acquire('signin-verify',verify)).rejects.toThrow();expect(remove).toHaveBeenCalledWith('fixture-error');
 const controller=new AbortController();window.turnstile.render=jest.fn(()=>{setTimeout(()=>controller.abort(),0);return 'fixture-abort';});
 const request=c.acquire('signin-verify',verify,controller.signal);await expect(c.acquire('signin-verify',verify)).rejects.toThrow();
 await expect(request).rejects.toThrow();expect(remove).toHaveBeenCalledWith('fixture-abort');expect(document.querySelector('dialog')).toBeNull();
});
