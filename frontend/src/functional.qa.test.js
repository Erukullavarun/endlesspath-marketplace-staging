/* Local UI tests with mocked API: no real accounts or external requests. */
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import axios from 'axios';
import { API, AuthProvider, useAuth } from './context/AuthContext';
import { LoginPage, RegisterPage } from './pages/Auth';

jest.mock('axios', () => ({
  __esModule: true,
  default: {defaults: {headers: {common: {}}}, get: jest.fn(), post: jest.fn()}
}));
jest.mock('react-router-dom', () => ({
  useNavigate: () => jest.fn(),
  Link: ({children, to}) => <a href={to}>{children}</a>
}));
jest.mock('sonner', () => ({toast: {success: jest.fn(), error: jest.fn()}}));
// These tests exercise page state, not Radix's separate component internals.
jest.mock('./components/ui/button',()=>({Button:({children,...props})=><button {...props}>{children}</button>}));
jest.mock('./components/ui/input',()=>({Input:props=><input {...props}/>}));
jest.mock('./components/ui/textarea',()=>({Textarea:props=><textarea {...props}/>}));
jest.mock('./components/ui/dialog',()=>({
 Dialog:({children})=><div>{children}</div>,DialogTrigger:({children})=><div>{children}</div>,
 DialogContent:()=>null,DialogHeader:({children})=><div>{children}</div>,DialogTitle:({children})=><h2>{children}</h2>
}));


let div, root, context;
const Probe = () => { context = useAuth(); return <span>{context.user?.full_name || 'Guest'}</span>; };
const fakeUser = {id: 'demo', full_name:'Fictional QA User', role:'customer'};
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.clear();
  axios.get.mockReset();
  axios.post.mockReset();
  delete axios.defaults.headers.common.Authorization;
  div = document.createElement('div');
  document.body.appendChild(div);
  root = createRoot(div);
});
afterEach(async () => { await act(async () => root.unmount()); div.remove(); });
async function render(node) { await act(async () => root.render(<AuthProvider>{node}</AuthProvider>)); }

test('API uses a valid same-origin fallback when no backend URL configured', () => {
  expect(API).toBe('/api');
});
test('guest session settles to logged-out state', async () => {
  await render(<Probe />); expect(context.loading).toBe(false); expect(div.textContent).toContain('Guest');
});
test('login stores session and updates user, logout removes it', async () => {
  axios.post.mockResolvedValueOnce({data:{access_token:'fictional-test-token',user:fakeUser}});
  axios.get.mockResolvedValue({data:fakeUser});
  await render(<Probe />);
  await act(async () => { await context.login('qa@example.com','fictional-password'); });
  expect(div.textContent).toContain(fakeUser.full_name);
  expect(localStorage.getItem('token')).toBe('fictional-test-token');
  expect(axios.defaults.headers.common.Authorization).toBe('Bearer fictional-test-token');
  await act(async () => context.logout());
  expect(localStorage.getItem('token')).toBeNull(); expect(context.user).toBeNull();
});
test('restores saved session using profile API', async () => {
  localStorage.setItem('token','fictional-test-token'); axios.get.mockResolvedValue({data:fakeUser});
  await render(<Probe />);
  expect(axios.get).toHaveBeenCalled(); expect(context.loading).toBe(false);
  expect(div.textContent).toContain(fakeUser.full_name);
});
test('login page exposes required email and password controls', async () => {
  await render(<LoginPage />);
  expect(div.querySelector('[data-testid="login-email-input"]').required).toBe(true);
  expect(div.querySelector('[data-testid="login-password-input"]').required).toBe(true);
});
test('legacy registration is unavailable when public mobile is closed', async () => {
  await render(<RegisterPage />);
  expect(div.textContent).toContain('Account registration is unavailable');
  expect(div.querySelector('form')).toBeNull();
  expect(axios.post).not.toHaveBeenCalled();
});

test('OTP challenge does not save token before verified code', async () => {
  axios.post.mockResolvedValueOnce({data:{otp_required:true,challenge_id:'fictional-challenge',channel:'email',destination:'qa***@example.com'}});
  await render(<Probe />);
  await act(async()=>{const result=await context.login('qa@example.com','fictional-password');expect(result.otp_required).toBe(true);});
  expect(localStorage.getItem('token')).toBeNull();
  expect(context.user).toBeNull();
});

test('OTP confirmation issues session and sends challenge and code only', async () => {
  axios.post.mockResolvedValueOnce({data:{access_token:'fictional-verified-token',user:fakeUser}});
  await render(<Probe />);
  await act(async()=>{await context.confirmOtp('fictional-challenge','123456');});
  expect(axios.post).toHaveBeenCalledWith('/api/auth/otp/verify',{challenge_id:'fictional-challenge',code:'123456'});
  expect(localStorage.getItem('token')).toBe('fictional-verified-token');
  expect(context.user.role).toBe('customer');
});

test('rejected OTP keeps user signed out', async () => {
  axios.post.mockRejectedValueOnce(new Error('invalid fictional code'));
  await render(<Probe />);
  await act(async()=>{await expect(context.confirmOtp('fictional-challenge','000000')).rejects.toThrow();});
  expect(localStorage.getItem('token')).toBeNull();
  expect(context.user).toBeNull();
});

test('admin fetch error offers retry rather than fabricated zero totals', async () => {
  const {AdminDashboard}=require('./pages/Admin');
  axios.get.mockRejectedValueOnce(new Error('fictional network outage'));
  await render(<AdminDashboard />);
  expect(div.querySelector('[role="alert"]').textContent).toContain('Unable to load dashboard');
  expect(div.textContent).not.toContain('Total Users');
});

test('provider catalogue error offers retry rather than misleading empty state', async () => {
  const {ProviderServices}=require('./pages/Provider');
  axios.get.mockImplementation(url=>url.includes('/services/provider/me')?Promise.reject(new Error('fictional network outage')):Promise.resolve({data:[]}));
  await render(<ProviderServices />);
  expect(div.querySelector('[role="alert"]').textContent).toContain('Unable to retrieve your services');
  expect(div.textContent).not.toContain('No services yet');
});

test('customer dashboard counts all returned bookings and completed jobs while listing the latest five', async () => {
  const {CustomerDashboard}=require('./pages/Customer');
  const bookings=Array.from({length:8},(_,i)=>({id:'fictional-'+i,service_title:'Fictional service '+i,provider_name:'Fictional provider',status:i<3?'completed':'pending',scheduled_date:'2026-12-01T00:00:00Z',created_at:'2026-12-0'+(i+1)+'T00:00:00Z'}));
  localStorage.setItem('token','fictional-test-token');
  axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/auth/me')?fakeUser:url.endsWith('/bookings/customer/me')?bookings:url.endsWith('/cashfree/checkouts')?[]:url.endsWith('/cashfree/config')?{mode:'disabled'}:null}));
  await render(<CustomerDashboard/>);
  expect(div.querySelector('[data-testid="dashboard-total-bookings"]').textContent).toBe('8');
  expect(div.querySelector('[data-testid="dashboard-completed-bookings"]').textContent).toContain('3 completed');
  expect(div.querySelectorAll('[data-testid^="booking-fictional-"]').length).toBe(5);
  expect(div.querySelector('[data-testid="booking-fictional-7"]')).not.toBeNull();
  expect(div.querySelector('[data-testid="booking-fictional-0"]')).toBeNull();
  expect(div.querySelector('a[href="/customer/bookings"]')).not.toBeNull();
});

test('failed customer booking fetch reports unavailable rather than fabricating a zero count', async () => {
  const {CustomerDashboard}=require('./pages/Customer');
  axios.get.mockImplementation(url=>url.endsWith('/bookings/customer/me')?Promise.reject(new Error('Fictional outage')):Promise.resolve({data:url.endsWith('/cashfree/checkouts')?[]:url.endsWith('/cashfree/config')?{mode:'disabled'}:null}));
  await render(<CustomerDashboard/>);
  expect(div.textContent).toContain('Booking totals unavailable');
  expect(div.textContent).toContain('Booking history unavailable');
  expect(div.querySelector('[data-testid="dashboard-total-bookings"]').textContent).toBe('—');
  expect(div.textContent).not.toContain('No bookings yet');
});

const membershipPlans=[
 {plan_type:'basic',name:'Basic',amount_paise:0,duration_months:null,normal_booking:true,elite_rewards:false},
 {plan_type:'advance',name:'Advance',amount_paise:29900,duration_months:6,normal_booking:true,elite_rewards:false},
 {plan_type:'elite',name:'Elite',amount_paise:59900,duration_months:6,normal_booking:true,elite_rewards:true}
];
function mockMembership(active=null,enabled=false){
 const membership={plans:membershipPlans,active,current_plan:active?.plan_type||'basic',sandbox_checkout_enabled:enabled,live_checkout_enabled:false,auto_renew:false};
 localStorage.setItem('token','fictional-test-token');
 axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/auth/me')?fakeUser:url.endsWith('/bookings/customer/me')||url.endsWith('/cashfree/checkouts')?[]:url.endsWith('/cashfree/config')?{mode:'sandbox',booking:true,subscription:enabled}:url.endsWith('/memberships')?membership:null}));
}
test('authoritative membership cards display Free, 299, 599 six months and disable real checkout',async()=>{
 const {CustomerDashboard}=require('./pages/Customer');mockMembership();
 await render(<CustomerDashboard/>);
 expect(div.querySelector('[data-testid="membership-basic"]').textContent).toContain('Free');
 expect(div.querySelector('[data-testid="membership-basic"] a').getAttribute('href')).toBe('/services');
 expect(div.querySelector('[data-testid="membership-advance"]').textContent).toContain('₹299');
 expect(div.querySelector('[data-testid="membership-elite"]').textContent).toContain('₹599');
 expect(div.querySelector('[data-testid="membership-elite"]').textContent).toContain('six-service scratch reward');
 expect(div.querySelector('[data-testid="membership-advance"]').textContent).not.toContain('scratch reward');
 expect(div.querySelector('[data-testid="membership-buy-advance"]').disabled).toBe(true);
 expect(div.querySelector('[data-testid="membership-buy-elite"]').disabled).toBe(true);
 expect(div.textContent).not.toContain('Unlimited bookings');
 expect(axios.post).not.toHaveBeenCalled();
});
test('server verified test membership displays validity without auto-renew or repeat purchase',async()=>{
 const {CustomerDashboard}=require('./pages/Customer');mockMembership({plan_type:'elite',origin:'cashfree_sandbox',start_date:'2026-12-26T00:00:00Z',end_date:'2027-06-26T00:00:00Z'},true);
 await render(<CustomerDashboard/>);
 expect(div.querySelector('[data-testid="active-membership"]').textContent).toContain('Sandbox payment confirmed');
 expect(div.querySelector('[data-testid="active-membership"]').textContent).toContain('No automatic renewal');
 expect(div.querySelector('[data-testid="membership-buy-elite"]').disabled).toBe(true);
 expect(div.querySelector('[data-testid="membership-buy-advance"]').disabled).toBe(true);
 expect(axios.post).toHaveBeenCalledTimes(1);
 expect(axios.post.mock.calls[0][0]).toBe('/api/loyalty/milestones/sync');
});
