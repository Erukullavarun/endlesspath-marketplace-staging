/* Mocked privacy/deletion interface checks; no real account or deletion. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {AuthProvider,useAuth} from './context/AuthContext';
import {PrivacyPage} from './pages/Privacy';
import {AccountDeletionPage,AdminAccountDeletionRequestsPage} from './pages/AccountDeletion';
jest.mock('axios',()=>({__esModule:true,default:{defaults:{headers:{common:{}}},get:jest.fn(),post:jest.fn()}}));
jest.mock('react-router-dom',()=>({Link:({children,to,...props})=><a href={to} {...props}>{children}</a>}));
const first={id:'fictional-a',full_name:'Fictional A',role:'customer'};
const second={id:'fictional-b',full_name:'Fictional B',role:'provider'};
const blank={status:'not_requested',deletion_completed:false,finalisation_available:false,known_blockers:[]};
const pending={...blank,status:'requested',known_blockers:['active_booking']};
let root,div;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;localStorage.clear();axios.get.mockReset();axios.post.mockReset();delete axios.defaults.headers.common.Authorization;div=document.createElement('div');document.body.append(div);root=createRoot(div);});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(node){await act(async()=>root.render(<AuthProvider>{node}</AuthProvider>));}
async function click(id){await act(async()=>div.querySelector(`[data-testid="${id}"]`).click());}
const SwitchAccount=()=>{const auth=useAuth();return <button data-testid="switch-account" onClick={async()=>{auth.logout();await auth.login('fictional-b@example.test','Fictional password');}}>Switch fictional account</button>;};
test('public privacy page identifies draft status and request-only account path',async()=>{
 await render(<PrivacyPage/>);
 expect(div.querySelector('[data-testid="privacy-review-draft"]').textContent).toContain('Not an approved production privacy policy');
 expect(div.querySelector('[data-testid="privacy-deletion-link"]').getAttribute('href')).toBe('/account-deletion');
 expect(div.textContent).toContain('does not yet complete deletion');
 expect(div.textContent).toContain('30-day inbox window');
 expect(axios.get).not.toHaveBeenCalled();
});
test('public deletion path links to privacy draft without leaking any account lookup',async()=>{
 await render(<AccountDeletionPage/>);
 expect(div.querySelector('[data-testid="deletion-privacy-link"]').getAttribute('href')).toBe('/privacy');
 expect(div.querySelector('[data-testid="delete-account-sign-in"]').getAttribute('href')).toBe('/login?next=account-deletion');
 expect(axios.get).not.toHaveBeenCalled();
});
test('late prior-account deletion lookup never renders for newly signed-in account',async()=>{
 localStorage.setItem('token','fictional-a-token');
 let oldResolve, switched=false;
 axios.get.mockImplementation(url=>{
   if(url.endsWith('/auth/me'))return Promise.resolve({data:first});
   if(!switched)return new Promise(resolve=>{oldResolve=resolve;});
   return Promise.resolve({data:blank});
 });
 axios.post.mockImplementation(async()=>{switched=true;return {data:{user:second,access_token:'fictional-b-token'}};});
 await render(<><SwitchAccount/><AccountDeletionPage/></>);
 expect(oldResolve).toBeDefined();
 await click('switch-account');
 expect(div.textContent).toContain('No request recorded');
 await act(async()=>oldResolve({data:pending}));
 expect(div.textContent).toContain('No request recorded');
 expect(div.textContent).not.toContain('Request recorded (not deleted)');
 expect(div.textContent).not.toContain('Open booking(s)');
});
test('late prior-account submission cannot populate another account or retain password',async()=>{
 localStorage.setItem('token','fictional-a-token');
 let resolveSubmission;
 axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/auth/me')?first:blank}));
 axios.post.mockImplementation(url=>url.endsWith('/auth/login')?Promise.resolve({data:{user:second,access_token:'fictional-b-token'}}):new Promise(resolve=>{resolveSubmission=resolve;}));
 await render(<><SwitchAccount/><AccountDeletionPage/></>);
 const password=div.querySelector('[data-testid="deletion-password"]');
 const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
 await act(async()=>{setter.call(password,'Fictional-password');password.dispatchEvent(new Event('input',{bubbles:true}));});
 await click('deletion-confirm');
 await act(async()=>div.querySelector('form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
 expect(resolveSubmission).toBeDefined();expect(div.querySelector('[data-testid="deletion-password"]').value).toBe('');
 await click('switch-account');
 expect(div.textContent).toContain('No request recorded');
 await act(async()=>resolveSubmission({data:pending}));
 expect(div.textContent).toContain('No request recorded');
 expect(div.textContent).not.toContain('Request recorded (not deleted)');
 expect(div.querySelector('[data-testid="deletion-password"]').value).toBe('');
});
test('admin inventory is explicit read-only and flags incomplete scope',async()=>{
 const account='fictional-request';
 axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/inventory')?
 {account_id:account,counts:{account:1,booking_records:2,notification_acknowledgements:1},customer_review_scope_truncated:true,related_booking_scope_truncated:false,unclassified_collection_count:1,deletion_completed:false,finalisation_available:false}:
 {total:1,requests:[{account_id:account,role:'customer',requested_at:'2026-12-26',known_blockers:[],deletion_completed:false}]}}));
 await render(<AdminAccountDeletionRequestsPage/>);
 expect(div.textContent).toContain('This screen cannot delete accounts or data');
 expect(div.querySelector('[data-testid="deletion-inventory"]')).toBeNull();
 await click('inventory-review-'+account);
 expect(axios.get).toHaveBeenCalledWith('/api/admin/account-deletion/requests/'+account+'/inventory');
 expect(div.querySelector('[data-testid="deletion-inventory"]').textContent).toContain('booking records: 2');
 expect(div.textContent).toContain('Inventory is incomplete');
 expect(div.textContent).toContain('no data was deleted');
 expect(axios.post).not.toHaveBeenCalled();
});
