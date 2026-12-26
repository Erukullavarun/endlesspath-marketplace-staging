/* Fictional API responses only. The backend contract has separate integration tests. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';

import {HomePage} from './pages/Home';
import {ServicesPage} from './pages/Services';
import {AdminCategories} from './pages/Admin';
import {categoryAvailability,categoryExamples} from './lib/categoryAvailability';
let mockPath='/';
jest.mock('react-router-dom',()=>({Link:({children,to,...props})=><a href={to} {...props}>{children}</a>,useNavigate:()=>jest.fn(),useLocation:()=>({pathname:mockPath.split('?')[0]}),useSearchParams:()=>[new URLSearchParams(mockPath.split('?')[1]||''),jest.fn()]}));
jest.mock('axios',()=>({__esModule:true,default:{get:jest.fn(),post:jest.fn(),patch:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',useAuth:()=>({user:null,loading:false,qaLoginOnly:false}),apiErrorMessage:(e,f)=>f}));
jest.mock('./lib/cashfree',()=>({disabledCashfree:{},getCashfreeConfig:()=>Promise.resolve({})}));
jest.mock('./lib/matchedDispatch',()=>({useQaDispatch:()=>({enabled:false})}));
jest.mock('./components/ui/input',()=>({Input:p=><input {...p}/>}));
jest.mock('./components/ui/textarea',()=>({Textarea:p=><textarea {...p}/>}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));
jest.mock('./components/ui/dialog',()=>({Dialog:({children})=><div>{children}</div>,DialogTrigger:({children})=><div>{children}</div>,DialogContent:()=>null,DialogHeader:({children})=><div>{children}</div>,DialogTitle:({children})=><h2>{children}</h2>,DialogDescription:({children})=><p>{children}</p>}));
const cats=[{id:'pipe',name:'Plumbing & Water',description:'Repair and fittings',icon:'droplets',service_count:0,sub_services:['Tap repair']},{id:'fixture',name:'Fictional fixture',description:'QA only',icon:'home',service_count:1}];
let div,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.appendChild(div);root=createRoot(div);axios.get.mockReset();axios.post.mockReset();axios.get.mockImplementation(url=>Promise.resolve({data:url.endsWith('/categories')?cats:[]}));});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
const render=async(node,path='/')=>{mockPath=path;await act(async()=>root.render(node));};
test('availability only uses truthful API counts; examples are scoped labels',()=>{
 expect(categoryAvailability(cats[0])).toBe('No listings yet');
 expect(categoryAvailability(cats[1])).toBe('1 listed service');
 expect(categoryAvailability({})).toBe('Availability not confirmed');
 expect(categoryExamples(cats[0])).toEqual(['Tap repair']);
});
test('home displays both category titles with actual availability and links',async()=>{
 await render(<HomePage/>);
 expect(div.textContent).toContain('Plumbing & Water');
 expect(div.textContent).toContain('No listings yet');
 expect(div.textContent).toContain('1 listed service');
 expect(div.querySelector('a[href="/services?category=pipe"]')).not.toBeNull();
});
test('empty category remains searchable, examples do not masquerade as a service',async()=>{
 await render(<ServicesPage/>,'/services?category=pipe');
 await act(async()=>{await new Promise(r=>setTimeout(r,220));});
 expect(div.textContent).toContain('Examples of possible services (not listings): Tap repair');
 expect(div.textContent).toContain('no approved provider has published a service');
 expect(div.querySelector('[data-testid="category-filter"]').value).toBe('pipe');
 expect(axios.get).toHaveBeenCalledWith('/api/services',expect.objectContaining({params:{category_id:'pipe'}}));
 expect(div.querySelectorAll('[data-testid^="service-card-"]')).toHaveLength(0);
});
test('admin preset requires explicit confirmation, reports counts then refreshes',async()=>{
 await render(<AdminCategories/>);
 const button=div.querySelector('[data-testid="category-preset-install"]');
 expect(button.disabled).toBe(true);
 axios.post.mockResolvedValue({data:{added:17,existing:1,preset_total:18}});
 await act(async()=>div.querySelector('[data-testid="category-preset-confirm"]').click());
 expect(button.disabled).toBe(false);
 await act(async()=>button.click());
 expect(axios.post).toHaveBeenCalledWith('/api/admin/categories/home-service-preset');
 expect(div.querySelector('[data-testid="category-preset-result"]').textContent).toContain('17 added; 1 already present');
 expect(button.disabled).toBe(true);
 expect(axios.get.mock.calls.filter(([url])=>url==='/api/categories')).toHaveLength(2);
});
