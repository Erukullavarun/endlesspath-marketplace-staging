import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {AuthProvider,useAuth} from './context/AuthContext';
import {LoginPage} from './pages/Auth';

jest.mock('axios',()=>({__esModule:true,default:{defaults:{headers:{common:{}}},get:jest.fn(),post:jest.fn()}}));
const mockNavigate=jest.fn();
jest.mock('react-router-dom',()=>({useNavigate:()=>mockNavigate,Link:({children,to})=><a href={to}>{children}</a>}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn()}}));
let div,root,ctx;
const Probe=()=>{ctx=useAuth();return <LoginPage/>;};
const ch='a'.repeat(43),mockUser={id:'fake',role:'customer',full_name:'Fixture QA'};
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;localStorage.clear();axios.get.mockReset();axios.post.mockReset();mockNavigate.mockReset();delete axios.defaults.headers.common.Authorization;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(enabled){axios.get.mockResolvedValue({data:{enabled}});await act(async()=>root.render(<AuthProvider><Probe/></AuthProvider>));}
function el(id){return div.querySelector(`[data-testid="${id}"]`)}
async function type(node,val){const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;await act(async()=>{setter.call(node,val);node.dispatchEvent(new Event('input',{bubbles:true}));});}
async function submit(){await act(async()=>div.querySelector('form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));}
async function choosePhone(){await type(el('phone-pilot-mobile'),'9000000000');await act(async()=>el('phone-pilot-consent').click());}
function ack(){return {data:{otp_required:true,challenge_id:ch,channel:'sms',expires_in:300,message:'If eligible'}}}

test('default-off capability leaves original password form and no phone tab',async()=>{await render(false);expect(el('phone-pilot-tab')).toBeNull();expect(el('login-email-input')).toBeTruthy();expect(axios.post).not.toHaveBeenCalled();});
test('explicit capability reveals phone-first test with consent and no automatic send',async()=>{await render(true);expect(el('phone-pilot-mobile')).toBeTruthy();expect(el('login-email-input')).toBeNull();expect(el('login-submit-btn').disabled).toBe(true);await type(el('phone-pilot-mobile'),'9000000000');expect(el('login-submit-btn').disabled).toBe(true);await submit();expect(axios.post).not.toHaveBeenCalled();});
test('switch password restores original email/password, no SMS',async()=>{await render(true);await act(async()=>el('password-tab').click());expect(el('login-email-input')).toBeTruthy();expect(el('login-password-input')).toBeTruthy();expect(axios.post).not.toHaveBeenCalled();});
test('one explicit test-send then user-entered OTP creates customer session only',async()=>{await render(true);await choosePhone();axios.post.mockResolvedValueOnce(ack());await submit();expect(axios.post).toHaveBeenCalledWith('/api/auth/phone-pilot/begin',{phone:'9000000000',consent:true});expect(localStorage.getItem('token')).toBeNull();expect(div.textContent).toContain('If this number is eligible');expect(el('login-otp-input')).toBeTruthy();axios.post.mockResolvedValueOnce({data:{access_token:'fictional-session',user:mockUser}});await type(el('login-otp-input'),'123456');await submit();expect(axios.post).toHaveBeenCalledWith('/api/auth/phone-pilot/verify',{challenge_id:ch,code:'123456'});expect(localStorage.getItem('token')).toBe('fictional-session');expect(mockNavigate).toHaveBeenCalledWith('/customer/dashboard');});
test('phone verification never accepts a provider response',async()=>{await render(true);await choosePhone();axios.post.mockResolvedValueOnce(ack());await submit();axios.post.mockResolvedValueOnce({data:{access_token:'wrong-role',user:{role:'provider'}}});await type(el('login-otp-input'),'123456');await submit();expect(localStorage.getItem('token')).toBeNull();expect(mockNavigate).not.toHaveBeenCalled();});
test('capability failure is fail closed',async()=>{axios.get.mockRejectedValueOnce(new Error('offline'));await act(async()=>root.render(<AuthProvider><Probe/></AuthProvider>));expect(el('phone-pilot-tab')).toBeNull();expect(el('login-email-input')).toBeTruthy();});
test('wrong manually entered code preserves no session; corrected code logs in',async()=>{
 await render(true);await choosePhone();axios.post.mockResolvedValueOnce(ack());await submit();
 axios.post.mockRejectedValueOnce({response:{status:400,data:{detail:'Fictional private transport error'}}});await type(el('login-otp-input'),'000000');await submit();
 expect(localStorage.getItem('token')).toBeNull();expect(mockNavigate).not.toHaveBeenCalled();expect(el('login-otp-input')).toBeTruthy();
 axios.post.mockResolvedValueOnce({data:{access_token:'synthetic-only',user:mockUser}});await type(el('login-otp-input'),'123456');await submit();
 expect(localStorage.getItem('token')).toBe('synthetic-only');expect(mockNavigate).toHaveBeenCalledWith('/customer/dashboard');
});
test('a pending consented send cannot be duplicated by repeated submit',async()=>{
 await render(true);await choosePhone();let resolve;axios.post.mockImplementationOnce(()=>new Promise(r=>{resolve=r;}));
 await submit();await submit();expect(axios.post).toHaveBeenCalledTimes(1);expect(el('login-submit-btn').disabled).toBe(true);
 await act(async()=>resolve(ack()));expect(el('login-otp-input')).toBeTruthy();expect(localStorage.getItem('token')).toBeNull();
});

const activation='1'.repeat(64),newActivation='2'.repeat(64),storageKey='endlesspath:phone-pilot-browser-seed-v1';
const browserCrypto=require('crypto').webcrypto;
const textEncoder=require('util').TextEncoder;
async function renderDirect(which=activation){
  axios.get.mockResolvedValue({data:{enabled:true,login_only:true,activation_id:which}});
  await act(async()=>root.render(<AuthProvider><Probe/></AuthProvider>));
}
async function remountDirect(which=activation){
  await act(async()=>root.unmount());
  root=createRoot(div);
  await renderDirect(which);
}
async function settle(predicate){
  for(let i=0;i<80;i++){if(predicate())return;await act(async()=>new Promise(resolve=>setTimeout(resolve,10)));}
  expect(predicate()).toBe(true);
}
async function enterPhone(phone='9000000000'){
  await type(el('phone-pilot-mobile'),phone);
  if(!el('phone-pilot-consent').checked)await act(async()=>el('phone-pilot-consent').click());
}
async function directBegin(phone='9000000000'){
  await enterPhone(phone);
  axios.post.mockResolvedValueOnce(ack());
  await submit();
  await settle(()=>Boolean(el('login-otp-input')));
  return axios.post.mock.calls[axios.post.mock.calls.length-1][1];
}

describe('direct pilot browser-bound retry',()=>{
  let previousCrypto,previousEncoder;
  beforeEach(()=>{
    previousCrypto=Object.getOwnPropertyDescriptor(window,'crypto');
    previousEncoder=global.TextEncoder;
    Object.defineProperty(window,'crypto',{configurable:true,value:browserCrypto});
    global.TextEncoder=textEncoder;
  });
  afterEach(()=>{
    if(previousCrypto)Object.defineProperty(window,'crypto',previousCrypto);
    else delete window.crypto;
    global.TextEncoder=previousEncoder;
  });
  test('same browser re-entry after restart preserves key and verification includes same client',async()=>{
    await renderDirect();
    const first=await directBegin();
    expect(first.activation_id).toBe(activation);
    expect(first.client_request_id).toMatch(/^[0-9a-f]{64}$/);
    const stored=localStorage.getItem(storageKey);
    expect(stored).not.toContain('9000000000');
    expect(stored).not.toContain(ch);
    expect(Object.keys(JSON.parse(stored)).sort()).toEqual(['activation','seed']);
    expect(el('login-otp-input')).toBeTruthy();
    await remountDirect();
    expect(axios.post).toHaveBeenCalledTimes(1); // Never auto-send on reload.
    const second=await directBegin('+9190000-00000');
    expect(second.client_request_id).toBe(first.client_request_id);
    axios.post.mockResolvedValueOnce({data:{access_token:'fictional-direct-session',user:mockUser}});
    await type(el('login-otp-input'),'123456');await submit();
    await settle(()=>localStorage.getItem('token')==='fictional-direct-session');
    expect(axios.post).toHaveBeenLastCalledWith('/api/auth/phone-pilot/verify',{challenge_id:ch,code:'123456',activation_id:activation,client_request_id:first.client_request_id});
  });
  test('network failure then manual retry preserves key with no automatic request',async()=>{
    await renderDirect();await enterPhone();
    axios.post.mockRejectedValueOnce(new Error('simulated lost network response'));
    await submit();await settle(()=>!el('login-submit-btn').disabled);
    expect(axios.post).toHaveBeenCalledTimes(1);
    const before=axios.post.mock.calls[0][1];
    axios.post.mockResolvedValueOnce(ack());await submit();await settle(()=>Boolean(el('login-otp-input')));
    const after=axios.post.mock.calls[1][1];
    expect(before.client_request_id).toBe(after.client_request_id);
    expect(before.activation_id).toBe(after.activation_id);
  });
  test('other input, new activation, or distinct browser seed derive different keys',async()=>{
    await renderDirect();const first=await directBegin();
    await remountDirect();const otherInput=await directBegin('8000000000');
    expect(first.client_request_id).not.toBe(otherInput.client_request_id);
    await remountDirect(newActivation);const otherRun=await directBegin();
    expect(first.client_request_id).not.toBe(otherRun.client_request_id);
    expect(otherRun.activation_id).toBe(newActivation);
    localStorage.removeItem(storageKey);
    await remountDirect(newActivation);const otherBrowser=await directBegin();
    expect(otherBrowser.client_request_id).not.toBe(otherRun.client_request_id);
  });
  test('partially upgraded login-only server cannot trigger unrecoverable SMS',async()=>{
    axios.get.mockResolvedValue({data:{enabled:true,login_only:true}});
    await act(async()=>root.render(<AuthProvider><Probe/></AuthProvider>));
    expect(el('phone-pilot-tab')).toBeNull();
    expect(el('login-email-input')).toBeTruthy();
    expect(axios.post).not.toHaveBeenCalled();
  });
  test('parallel clicks during browser crypto and network pending make one begin',async()=>{
    await renderDirect();await enterPhone();
    let finish;axios.post.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
    await submit();await submit();await settle(()=>axios.post.mock.calls.length===1);
    expect(el('login-submit-btn').disabled).toBe(true);
    await act(async()=>finish(ack()));
    await settle(()=>Boolean(el('login-otp-input')));
    expect(axios.post).toHaveBeenCalledTimes(1);
  });
});
