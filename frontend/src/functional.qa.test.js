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
test('registration page includes a minimum password length', async () => {
  await render(<RegisterPage />);
  expect(div.querySelector('[data-testid="register-password-input"]').minLength).toBe(8);
});
