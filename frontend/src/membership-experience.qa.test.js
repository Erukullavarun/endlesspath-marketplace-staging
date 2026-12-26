/** Fictional server fixtures only: no payments, live accounts or real membership activation. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {MemoryRouter,useLocation,useNavigate} from 'react-router-dom';
import {MembershipProvider,validatedMembership} from './context/MembershipContext';
import {HomePage,AboutPage} from './pages/Home';
import {Navbar} from './components/Layout';
import {MembershipBadge,MembershipExperience} from './components/MembershipExperience';
let mockUser;
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:mockUser})}));
jest.mock('react-router-dom',()=>{
  const React=require('react'),Router=React.createContext(null);
  const MemoryRouter=({children,initialEntries})=>{const [path,setPath]=React.useState(initialEntries[0]);const [pathname,hash='']=path.split('#');return <Router.Provider value={{location:{pathname,hash:hash?'#'+hash:''},navigate:setPath}}>{children}</Router.Provider>};
  return {MemoryRouter,useLocation:()=>React.useContext(Router).location,useNavigate:()=>React.useContext(Router).navigate,Link:({to,children,...p})=><a href={to} {...p}>{children}</a>};
});
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),post:jest.fn()}}));
const plans=[
 {plan_type:'basic',name:'Basic',amount_paise:0,duration_months:null},
 {plan_type:'advance',name:'Advance',amount_paise:29900,duration_months:6},
 {plan_type:'elite',name:'Elite',amount_paise:59900,duration_months:6}
];
const start=new Date(Date.now()-1000).toISOString(),end=new Date(Date.now()+86400000).toISOString();
const basic=()=>({plans,active:null,current_plan:'basic',sandbox_checkout_enabled:false,live_checkout_enabled:false,auto_renew:false});
const active=(plan,origin='cashfree_sandbox')=>({...basic(),active:{plan_type:plan,origin,start_date:start,end_date:end},current_plan:plan});
let host,root,nav,seq=0;
function Probe(){nav=useNavigate();const l=useLocation();return <><span data-testid="qa-route">{l.pathname+l.hash}</span><MembershipBadge/><MembershipExperience/><div id="membership-plans"/></>}
const byId=id=>host.querySelector('[data-testid="'+id+'"]');
const click=async id=>act(async()=>byId(id).click());
async function render(initial='/'){await act(async()=>root.render(<MemoryRouter initialEntries={[initial]}><MembershipProvider><Probe/></MembershipProvider></MemoryRouter>));}
async function refresh(){await act(async()=>document.dispatchEvent(new Event('visibilitychange')));}
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;mockUser={id:'fictional-'+(++seq),role:'customer'};sessionStorage.clear();axios.get.mockReset();axios.post.mockReset();host=document.createElement('div');document.body.append(host);root=createRoot(host);Object.defineProperty(document,'visibilityState',{configurable:true,value:'visible'});});
afterEach(async()=>{await act(async()=>root.unmount());host.remove();delete document.visibilityState;});
test('validated server plan names/prices remain unchanged and basic has no entitlement',()=>{expect(validatedMembership(basic()).current_plan).toBe('basic');expect(validatedMembership({...basic(),plans:plans.map(p=>p.plan_type==='advance'?{...p,name:'Gold'}:p)})).toBeNull();expect(validatedMembership({...basic(),current_plan:'elite'})).toBeNull();});
test('active requires matching current plan, verified test provenance, and valid time interval',()=>{expect(validatedMembership(active('advance')).active.plan_type).toBe('advance');expect(validatedMembership(active('elite','fictional_qa_fixture')).current_plan).toBe('elite');expect(validatedMembership(active('elite','quote'))).toBeNull();expect(validatedMembership({...active('elite'),active:{...active('elite').active,end_date:'2020-01-01T00:00:00Z'}})).toBeNull();});
test('basic app opens nonmodal tray once with exact plan comparison and no badge or payment',async()=>{axios.get.mockResolvedValue({data:basic()});await render();expect(byId('membership-intro')).not.toBeNull();expect(host.querySelector('[role="dialog"]')).toBeNull();expect(byId('membership-intro-basic').textContent).toContain('Free');expect(byId('membership-intro-advance').textContent).toContain('₹299');expect(byId('membership-intro-elite').textContent).toContain('₹599');expect(byId('membership-intro-elite').textContent).toContain('6 months');expect(byId('active-membership-badge')).toBeNull();expect(axios.post).not.toHaveBeenCalled();expect(axios.get).toHaveBeenCalledTimes(1);await click('membership-continue-basic');expect(byId('membership-intro')).toBeNull();await act(async()=>nav('/customer/dashboard'));await refresh();expect(byId('membership-intro')).toBeNull();});
test('compare links to existing dashboard membership anchor, dismissal persists across page mounts',async()=>{axios.get.mockResolvedValue({data:basic()});await render();await click('membership-compare');expect(byId('qa-route').textContent).toBe('/customer/dashboard#membership-plans');expect(byId('membership-intro')).toBeNull();await act(async()=>root.unmount());root=createRoot(host);await render('/customer/dashboard');expect(byId('membership-intro')).toBeNull();expect(axios.post).not.toHaveBeenCalled();});
test.each([['advance','cashfree_sandbox','Test membership'],['elite','fictional_qa_fixture','QA fixture']])('active %s renders distinct badge with truthful provenance and no tray',async(plan,origin,label)=>{axios.get.mockResolvedValue({data:active(plan,origin)});await render('/customer/dashboard');expect(byId('membership-intro')).toBeNull();const badge=byId('active-membership-badge');expect(badge.getAttribute('data-plan')).toBe(plan);expect(badge.textContent).toContain(label);expect(badge.getAttribute('href')).toBe('/customer/dashboard#membership-plans');});
test('unavailable or ambiguous membership cannot surface a paid badge or promotional prompt',async()=>{axios.get.mockResolvedValue({data:active('elite','unconfirmed_payment')});await render();expect(byId('membership-intro')).toBeNull();expect(byId('active-membership-badge')).toBeNull();axios.get.mockRejectedValue(new Error('offline'));await refresh();expect(byId('active-membership-badge')).toBeNull();expect(axios.post).not.toHaveBeenCalled();});
test('server refresh removes previously active badge on error and confirms no fake activation from Basic quote',async()=>{axios.get.mockResolvedValue({data:active('advance')});await render();expect(byId('active-membership-badge')).not.toBeNull();axios.get.mockRejectedValueOnce(new Error('offline'));await refresh();expect(byId('active-membership-badge')).toBeNull();axios.get.mockResolvedValue({data:basic()});await refresh();expect(byId('active-membership-badge')).toBeNull();expect(byId('membership-intro')).not.toBeNull();});
test('provider and guest do not fetch or show customer membership experience',async()=>{mockUser={id:'fictional-provider',role:'provider'};await render();expect(axios.get).not.toHaveBeenCalled();expect(byId('membership-intro')).toBeNull();expect(byId('active-membership-badge')).toBeNull();mockUser=null;await render();expect(axios.get).not.toHaveBeenCalled();});
test('sensitive or deep-link screens do not auto-open then home entry opens once; Escape dismisses',async()=>{axios.get.mockResolvedValue({data:basic()});await render('/account-deletion');expect(byId('membership-intro')).toBeNull();await act(async()=>nav('/'));expect(byId('membership-intro')).not.toBeNull();await act(async()=>window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'})));expect(byId('membership-intro')).toBeNull();});

test('public homepage/About have no footer but legal routes and support remain reachable in header/About',async()=>{
 mockUser=null;axios.get.mockResolvedValue({data:[]});
 await act(async()=>root.render(<MemoryRouter initialEntries={['/']}><MembershipProvider><Navbar/><HomePage/></MembershipProvider></MemoryRouter>));
 expect(host.querySelector('footer')).toBeNull();expect(byId('mobile-privacy-link').getAttribute('href')).toBe('/privacy');expect(byId('mobile-account-deletion-link').getAttribute('href')).toBe('/account-deletion');expect(byId('mobile-support-link').getAttribute('href')).toBe('/about');
 await act(async()=>root.render(<MemoryRouter initialEntries={['/about']}><MembershipProvider><Navbar/><AboutPage/></MembershipProvider></MemoryRouter>));
 expect(host.querySelector('footer')).toBeNull();expect(host.querySelector('a[href^="mailto:"]')).not.toBeNull();expect(host.querySelector('a[href^="tel:"]')).not.toBeNull();
});
