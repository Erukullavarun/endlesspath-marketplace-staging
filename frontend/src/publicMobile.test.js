import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {AuthProvider,useAuth} from './context/AuthContext';
import {getPublicRiskClient} from './lib/publicRiskClient';
import {canonicalMobile,freshNonce,validChallenge} from './lib/publicMobile';
import {LoginPage,RegisterPage} from './pages/Auth';
jest.mock('./lib/publicRiskClient',()=>({getPublicRiskClient:jest.fn()}));
jest.mock('axios',()=>({__esModule:true,default:{defaults:{headers:{common:{}}},get:jest.fn(),post:jest.fn()}}));
jest.mock('react-router-dom',()=>({useNavigate:()=>jest.fn(),Link:({children,to})=><a href={to}>{children}</a>}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn()}}));
Object.defineProperty(globalThis,'crypto',{configurable:true,value:require('crypto').webcrypto});
let el,root,context,client;
const Probe=()=>{context=useAuth();return null;};
const fakeUser={id:'fictional',role:'customer',full_name:'Fictional'};
const chall={challenge_id:'A'.repeat(43),expires_in:300};
beforeEach(()=>{
 global.IS_REACT_ACT_ENVIRONMENT=true;localStorage.clear();
 axios.get.mockReset();axios.post.mockReset();getPublicRiskClient.mockReset();
 client={ready:()=>true,configure:jest.fn(()=>true),acquire:jest.fn(async action=>'fictional-action-'+action)};
 el=document.createElement('div');document.body.appendChild(el);root=createRoot(el);
});
afterEach(async()=>{await act(async()=>root.unmount());el.remove();});
async function render(child){await act(async()=>root.render(<AuthProvider><Probe/>{child}</AuthProvider>));}
const enabled=()=>{getPublicRiskClient.mockReturnValue(client);axios.get.mockImplementation(async url=>({data:{enabled:url.endsWith('mobile-signup/capability')}}));};
test('no production risk client means no capability request, legacy registration closed',async()=>{
 getPublicRiskClient.mockReturnValue(null);await render(<RegisterPage/>);
 expect(el.textContent).toContain('Account registration is unavailable');expect(axios.get).not.toHaveBeenCalled();expect(axios.post).not.toHaveBeenCalled();
});
test('server false keeps public customer login hidden',async()=>{
 getPublicRiskClient.mockReturnValue(client);axios.get.mockResolvedValue({data:{enabled:false}});await render(<LoginPage/>);
 expect(el.querySelector('[data-testid="public-mobile-panel"]')).toBeNull();expect(el.querySelector('[data-testid="login-email-input"]')).not.toBeNull();
});
test('both ready selects public mobile-first customer login',async()=>{
 enabled();await render(<LoginPage/>);expect(el.querySelector('[data-testid="public-mobile-panel"]')).not.toBeNull();expect(localStorage.getItem('token')).toBeNull();
});
test('signup purpose-bound consent and proof, verified customer only',async()=>{
 enabled();await render(<RegisterPage/>);const nonce=freshNonce(),phone=canonicalMobile('9000003212');
 axios.post.mockResolvedValueOnce({data:chall});await act(async()=>context.publicBegin('signup',phone,nonce));
 expect(axios.post.mock.calls[0][0]).toBe('/api/auth/mobile-signup/begin');
 expect(axios.post.mock.calls[0][1]).toEqual({phone,client_nonce:nonce,consent:true,consent_version:'mobile-signup-sms-v1',risk_token:'fictional-action-signup-begin'});
 expect(localStorage.getItem('token')).toBeNull();
 axios.post.mockResolvedValueOnce({data:{verified:true,access_token:'fixture',user:fakeUser}});
 await act(async()=>context.publicVerify('signup',{phone,client_nonce:nonce,challenge_id:chall.challenge_id,code:'123456',full_name:'Fictional',email:'fixture@example.invalid'}));
 expect(client.acquire.mock.calls.map(x=>x[0])).toEqual(['signup-begin','signup-verify']);expect(localStorage.getItem('token')).toBe('fixture');
});
test('generic failure and wrong role never save session',async()=>{
 enabled();await render(<Probe/>);
 for(const data of [{verified:false},{verified:true,user:{role:'admin'},access_token:'wrong'},{verified:true,user:fakeUser}]){
  axios.post.mockResolvedValueOnce({data});await expect(context.publicVerify('signin',{})).rejects.toThrow('Unable to verify account');expect(localStorage.getItem('token')).toBeNull();
 }
});
test('failed proof no backend request, aborted response no session',async()=>{
 enabled();await render(<Probe/>);client.acquire.mockResolvedValueOnce('');await expect(context.publicBegin('signin','+919000003212',freshNonce())).rejects.toThrow();expect(axios.post).not.toHaveBeenCalled();
 const ctrl=new AbortController();axios.post.mockImplementationOnce(async()=>{ctrl.abort();return {data:{verified:true,access_token:'fixture',user:fakeUser}};});
 await expect(context.publicVerify('signin',{},ctrl.signal)).rejects.toThrow();expect(localStorage.getItem('token')).toBeNull();
});
test('strict phone normalization, nonce and opaque challenge',()=>{
 expect(canonicalMobile('90000 03212')).toBe('+919000003212');expect(canonicalMobile('1234567890')).toBeNull();expect(freshNonce()).toMatch(/^[0-9a-f]{64}$/);expect(freshNonce()).not.toBe(freshNonce());
 expect(validChallenge(chall)).toBe(true);expect(validChallenge({...chall,access_token:'unexpected'})).toBe(false);
});
