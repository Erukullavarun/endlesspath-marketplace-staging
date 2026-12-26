/* Mocked UI journey. No network or real accounts. */
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import axios from 'axios';
import { AuthProvider } from './context/AuthContext';
import { AccountDeletionPage, AdminAccountDeletionRequestsPage } from './pages/AccountDeletion';
import { Navbar } from './components/Layout';

jest.mock('axios', ()=>({__esModule:true,default:{defaults:{headers:{common:{}}},get:jest.fn(),post:jest.fn()}}));
jest.mock('react-router-dom',()=>({useLocation:()=>({pathname:'/'}),useNavigate:()=>jest.fn(),Link:({children,to,...props})=><a href={to} {...props}>{children}</a>}));
let root,div;
const user={id:'fictional-account',full_name:'Fictional Test User',role:'customer'};
const blank={status:'not_requested',deletion_completed:false,finalisation_available:false,known_blockers:[]};
const pending={...blank,status:'requested',known_blockers:['active_booking']};
const withdrawn={...blank,status:'withdrawn'};
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;localStorage.clear();axios.get.mockReset();axios.post.mockReset();delete axios.defaults.headers.common.Authorization;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(node){await act(async()=>root.render(<AuthProvider>{node}</AuthProvider>));}
function signedIn(data){localStorage.setItem('token','fictional-token');axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/auth/me')?user:data}));}
async function confirmForm(){
  const password=div.querySelector('[data-testid="deletion-password"]');
  const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
  await act(async()=>{setter.call(password,'Fictional-password');password.dispatchEvent(new Event('input',{bubbles:true}));});
  await act(async()=>div.querySelector('[data-testid="deletion-confirm"]').click());
  expect(div.querySelector('[data-testid="deletion-submit"]').disabled).toBe(false);
  await act(async()=>div.querySelector('form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
}

test('public deletion page exposes a functional sign-in entry, not account lookup',async()=>{
 await render(<AccountDeletionPage/>);
 expect(div.querySelector('[data-testid="delete-account-sign-in"]').getAttribute('href')).toBe('/login?next=account-deletion');
 expect(div.textContent).toContain('Deletion processing is not yet available');
 expect(axios.get).not.toHaveBeenCalled();
});
test('mobile and desktop navigation both discover the deletion page',async()=>{
 await render(<Navbar/>);
 expect(div.querySelector('[data-testid="mobile-account-deletion-link"]').href).toContain('/account-deletion');
 expect(div.querySelector('[data-testid="nav-account-deletion"]').href).toContain('/account-deletion');
});
test('authenticated form sends only verified intent and password, not target identity',async()=>{
 signedIn(blank);axios.post.mockResolvedValue({data:pending});await render(<AccountDeletionPage/>);
 expect(div.textContent).toContain('No request recorded');
 expect(div.querySelector('[data-testid="deletion-submit"]').disabled).toBe(true);
 await confirmForm();
 expect(axios.post).toHaveBeenCalledWith('/api/auth/account-deletion',{password:'Fictional-password',confirmation:'REQUEST_ACCOUNT_DELETION'});
 expect(div.querySelector('[data-testid="deletion-status"]').textContent).toContain('Request recorded (not deleted)');
 expect(div.textContent).toContain('Open booking(s) still need resolution.');
 expect(localStorage.getItem('token')).toBe('fictional-token');
 expect(div.querySelector('[data-testid="deletion-password"]').value).toBe('');
});
test('withdrawal sends scoped confirmation and retains account',async()=>{
 signedIn(pending);axios.post.mockResolvedValue({data:withdrawn});await render(<AccountDeletionPage/>);
 await confirmForm();
 expect(axios.post).toHaveBeenCalledWith('/api/auth/account-deletion/withdraw',{password:'Fictional-password',confirmation:'WITHDRAW_ACCOUNT_DELETION'});
 expect(div.textContent).toContain('Request withdrawn');
 expect(localStorage.getItem('token')).toBe('fictional-token');
});
test('failed identity verification does not claim request success',async()=>{
 signedIn(blank);axios.post.mockRejectedValue({response:{status:403,data:{detail:'Unable to verify your identity.'}}});await render(<AccountDeletionPage/>);
 await confirmForm();
 expect(div.querySelector('[role="alert"]').textContent).toContain('Unable to verify your identity');
 expect(div.textContent).toContain('No request recorded');
 expect(div.textContent).not.toContain('Request recorded (not deleted)');
});
test('admin queue shows blockers and not completion',async()=>{
 axios.get.mockResolvedValue({data:{total:1,requests:[{account_id:'mock-id',role:'customer',requested_at:'2026-12-26',known_blockers:['unresolved_checkout'],deletion_completed:false}]}});
 await render(<AdminAccountDeletionRequestsPage/>);
 expect(div.querySelector('[data-testid="deletion-admin-total"]').textContent).toBe('1 pending request(s)');
 expect(div.textContent).toContain('Checkout(s) are not yet reconciled');
 expect(div.textContent).toContain('This screen cannot delete accounts or data');
});
