import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {AdminAddService} from './AdminAddService';
jest.mock('axios',()=>({get:jest.fn(),post:jest.fn()}));
jest.mock('../context/AuthContext',()=>({API:'/api',apiErrorMessage:(_e,fallback)=>fallback}));
const defaultOptions={providers:[{id:'provider-1',name:'Fictional approved shop'}],categories:[{id:'cat-1',name:'Fictional cleaning'}],max_price_paise:1000000000,fictional_qa:false};
let node,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;node=document.createElement('div');document.body.appendChild(node);root=createRoot(node);jest.clearAllMocks();});
afterEach(()=>{act(()=>root.unmount());node.remove();delete global.IS_REACT_ACT_ENVIRONMENT;});
const render=async()=>await act(async()=>root.render(<AdminAddService/>));
const T=name=>node.querySelector('[data-testid="'+name+'"]');
test('ordinary admin form has blank price, mandatory approved provider and unpublished draft default',async()=>{
  axios.get.mockResolvedValue({data:defaultOptions});await render();
  expect(T('admin-service-price').value).toBe('');
  expect(T('admin-service-provider').value).toBe('');
  expect(T('admin-service-category').value).toBe('');
  expect(T('admin-service-provider').textContent).toContain('Fictional approved shop');
  expect(T('admin-service-publish').checked).toBe(false);
  expect(T('admin-service-submit').disabled).toBe(true);
  expect(T('admin-service-qa-price')).toBeNull();
  expect(axios.post).not.toHaveBeenCalled();
});
test('only explicit fictional QA capability defaults to one rupee; publishing still explicit',async()=>{
  axios.get.mockResolvedValue({data:{...defaultOptions,fictional_qa:true,qa_default_price_paise:100}});await render();
  expect(T('admin-service-price').value).toBe('1');
  expect(T('admin-service-qa-price').textContent).toContain('No real payment');
  expect(T('admin-service-publish').checked).toBe(false);
  expect(T('admin-service-submit').disabled).toBe(true);
  expect(axios.post).not.toHaveBeenCalled();
});
test('missing or failed options gracefully displays retry rather than a fake default or crash',async()=>{
  axios.get.mockReturnValue(undefined);await render();
  expect(node.querySelector('[role="alert"]').textContent).toContain('Unable to load eligible');
  expect(T('admin-service-price')).toBeNull();
  expect(axios.post).not.toHaveBeenCalled();
});
