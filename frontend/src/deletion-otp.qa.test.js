import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {AuthProvider} from './context/AuthContext';
import {AccountDeletionPage} from './pages/AccountDeletion';
import {getPublicRiskClient} from './lib/publicRiskClient';
jest.mock('axios',()=>({__esModule:true,default:{defaults:{headers:{common:{}}},get:jest.fn(),post:jest.fn()}}));
jest.mock('react-router-dom',()=>({useLocation:()=>({pathname:'/'}),useNavigate:()=>jest.fn(),Link:({to,children,...props})=><a href={to} {...props}>{children}</a>}));
jest.mock('./lib/publicRiskClient',()=>({getPublicRiskClient:jest.fn()}));
jest.mock('./lib/publicMobile',()=>({...jest.requireActual('./lib/publicMobile'),freshNonce:()=> 'b'.repeat(64)}));
const user={id:'fictional-phone-account',role:'customer',phone:'+919000003212',full_name:'Fictional user'};
const blank={status:'not_requested',deletion_completed:false,finalisation_available:false,known_blockers:[],verification_method:'sms',otp_available:true,risk:{provider:'turnstile',site_key:'fictional',hostname:'localhost'}};
let root,div,acquire;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;localStorage.clear();localStorage.setItem('token','fictional-token');axios.get.mockReset();axios.post.mockReset();acquire=jest.fn().mockResolvedValue('fictional-risk');getPublicRiskClient.mockReturnValue({configure:()=>true,acquire});div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(state){axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/auth/me')?user:state}));await act(async()=>root.render(<AuthProvider><AccountDeletionPage/></AuthProvider>));}
async function submit(){await act(async()=>div.querySelector('[data-testid="deletion-otp-form"]').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));}
test('unavailable phone re-verification does not offer password or send SMS',async()=>{await render({...blank,otp_available:false});expect(div.querySelector('[data-testid="deletion-password"]')).toBeNull();expect(div.textContent).toContain('SMS re-verification is currently unavailable');expect(axios.post).not.toHaveBeenCalled();});
test('new action-scoped OTP requests deletion without claiming completion',async()=>{await render(blank);axios.post.mockResolvedValueOnce({data:{challenge_id:'a'.repeat(43),expires_in:300}}).mockResolvedValueOnce({data:{...blank,status:'requested'}});expect(div.querySelector('[data-testid="deletion-password"]')).toBeNull();await act(async()=>div.querySelector('[data-testid="deletion-otp-confirm"]').click());await submit();expect(acquire.mock.calls[0][0]).toBe('deletion-request-begin');let body=axios.post.mock.calls[0][1];expect(body.action).toBe('request');expect(body.phone).toBe(user.phone);expect(body.consent).toBe(true);const input=div.querySelector('[data-testid="deletion-otp-code"]');const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;await act(async()=>{setter.call(input,'123456');input.dispatchEvent(new Event('input',{bubbles:true}));});await submit();expect(acquire.mock.calls[1][0]).toBe('deletion-request-verify');expect(axios.post.mock.calls[1][1]).toMatchObject({action:'request',challenge_id:'a'.repeat(43),code:'123456',confirmation:'REQUEST_ACCOUNT_DELETION'});expect(div.textContent).toContain('Request recorded (not deleted)');expect(localStorage.getItem('token')).toBe('fictional-token');});
