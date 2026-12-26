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
