import React from 'react';
import {act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {toast} from 'sonner';
import BookingNotifications from './BookingNotifications';
jest.mock('axios',()=>({get:jest.fn(),post:jest.fn()}));
jest.mock('sonner',()=>({toast:{info:jest.fn()}}));
jest.mock('../context/AuthContext',()=>({API:'/api'}));
const row=(id,message,read=false)=>({id,message,read,at:'2026-12-26T00:00:00Z'});
const data=(items)=>({data:{items,unread_count:items.filter(x=>!x.read).length}});
let container,root;
beforeEach(()=>{
  global.IS_REACT_ACT_ENVIRONMENT=true;
  jest.useFakeTimers();jest.clearAllMocks();
  Object.defineProperty(document,'visibilityState',{configurable:true,value:'visible'});
  container=document.createElement('div');document.body.appendChild(container);root=createRoot(container);
});
afterEach(()=>{
  act(()=>root.unmount());container.remove();jest.useRealTimers();delete global.IS_REACT_ACT_ENVIRONMENT;
});
const render=async(key='provider:1')=>await act(async()=>{root.render(<BookingNotifications key={key} role={key.split(":")[0]}/>);});
const tick=async()=>await act(async()=>{jest.advanceTimersByTime(30000);});
const btn=()=>container.querySelector('[aria-label^="Notifications,"]');
test('baseline unread badge and fresh foreground ID alert once only',async()=>{
  axios.get.mockResolvedValueOnce(data([row('a','New order assigned to you')])).mockResolvedValue(data([row('b','New order assigned to you'),row('a','New order assigned to you')]));
  await render();
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 1 unread');
  expect(toast.info).not.toHaveBeenCalled();
  await tick();expect(toast.info).toHaveBeenCalledTimes(1);
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 2 unread');
  await tick();expect(toast.info).toHaveBeenCalledTimes(1);
});
test('marks own notification read through API and refreshes badge',async()=>{
  axios.get.mockResolvedValue(data([row('a','New order assigned to you')]));
  await render();
  await act(async()=>btn().click());
  const mark=[...container.querySelectorAll('button')].find(b=>b.textContent==='Mark read');
  axios.post.mockResolvedValue({data:{read:true}});axios.get.mockResolvedValue(data([row('a','New order assigned to you',true)]));
  await act(async()=>mark.click());
  expect(axios.post).toHaveBeenCalledWith('/api/notifications/a/read');
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 0 unread');
});
test('identity change clears prior inbox, unmount stops polling',async()=>{
  axios.get.mockResolvedValue(data([row('a','Old user order')]));
  await render();await act(async()=>btn().click());
  expect(container.textContent).toContain('Old user order');
  axios.get.mockResolvedValue(data([row('b','New user order')]));
  await render('provider:2');await act(async()=>btn().click());
  expect(container.textContent).not.toContain('Old user order');
  expect(container.textContent).toContain('New user order');
  await act(async()=>root.render(null));const calls=axios.get.mock.calls.length;
  await tick();expect(axios.get.mock.calls.length).toBe(calls);
});
test('hidden tab does not poll and error removes stale counts',async()=>{
  axios.get.mockResolvedValue(data([row('a','New order assigned to you')]));
  await render();const calls=axios.get.mock.calls.length;
  Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});
  await tick();expect(axios.get.mock.calls.length).toBe(calls);
  Object.defineProperty(document,'visibilityState',{configurable:true,value:'visible'});
  axios.get.mockRejectedValue(new Error('offline'));
  await tick();expect(btn().getAttribute('aria-label')).toBe('Notifications, 0 unread');
  await act(async()=>btn().click());expect(container.textContent).toContain('Notifications unavailable');
});
test('disappearing then reappearing observed ID does not alert again',async()=>{
  axios.get.mockResolvedValueOnce(data([])).mockResolvedValueOnce(data([row('a','New order assigned to you')])).mockResolvedValueOnce(data([])).mockResolvedValue(data([row('a','New order assigned to you')]));
  await render();await tick();await tick();await tick();
  expect(toast.info).toHaveBeenCalledTimes(1);
});

test('logout event immediately invalidates in-flight response and stops polling',async()=>{
  let respond;
  axios.get.mockReturnValueOnce(new Promise(resolve=>{respond=resolve;}));
  await render();
  await act(async()=>window.dispatchEvent(new Event('endlesspath:logout')));
  await act(async()=>respond(data([row('late','Late old-user order')])));
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 0 unread');
  expect(toast.info).not.toHaveBeenCalled();
  const calls=axios.get.mock.calls.length;
  await tick();expect(axios.get.mock.calls.length).toBe(calls);
});
test('admin bell uses own inbox and opens admin bookings',async()=>{
  axios.get.mockResolvedValueOnce(data([])).mockResolvedValue(data([row('admin-order','New booking request received')]));
  await act(async()=>root.render(<BookingNotifications key="admin:1" role="admin"/>));
  await tick();
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 1 unread');
  expect(toast.info).toHaveBeenCalledWith('New booking request received');
  await act(async()=>btn().click());
  expect(container.textContent).toContain('New booking request received');
  expect(container.querySelector('a').getAttribute('href')).toBe('/admin/bookings');
  await act(async()=>window.dispatchEvent(new Event('endlesspath:logout')));
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 0 unread');
});

test('confirmed booking immediately refreshes committed inbox before the thirty-second poll and only alerts once',async()=>{
  axios.get.mockResolvedValueOnce(data([])).mockResolvedValue(data([row('new-booking','Booking request received')]));
  await render('customer:1');
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 0 unread');
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  expect(axios.get).toHaveBeenCalledTimes(2);
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 1 unread');
  expect(toast.info).toHaveBeenCalledTimes(1);
  expect(toast.info).toHaveBeenCalledWith('Booking request received');
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  await tick();
  expect(toast.info).toHaveBeenCalledTimes(1);
  await act(async()=>btn().click());
  expect(container.textContent).toContain('Booking request received');
});
test('booking confirmed signal cancels stale in-flight snapshot and late response cannot erase the new unread badge',async()=>{
  let stale;
  axios.get.mockResolvedValueOnce(data([])).mockReturnValueOnce(new Promise(resolve=>{stale=resolve;})).mockResolvedValue(data([row('new','Booking request received')]));
  await render('customer:1');await tick();
  const signal=axios.get.mock.calls[1][1].signal;
  expect(signal.aborted).toBe(false);
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  expect(signal.aborted).toBe(true);
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 1 unread');
  await act(async()=>stale(data([])));
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 1 unread');
  expect(toast.info).toHaveBeenCalledTimes(1);
});
test('booking confirmation while initial baseline is pending refreshes badge but does not replay historical alerts',async()=>{
  let initial;
  axios.get.mockReturnValueOnce(new Promise(resolve=>{initial=resolve;})).mockResolvedValue(data([row('existing','Historical update'),row('new','Booking request received')]));
  await render('customer:1');
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 2 unread');
  expect(toast.info).not.toHaveBeenCalled();
  await act(async()=>initial(data([])));
  expect(btn().getAttribute('aria-label')).toBe('Notifications, 2 unread');
});
test('booking signal after hidden/logout/unmount does not fetch or leak old identity',async()=>{
  axios.get.mockResolvedValue(data([]));await render();
  Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});
  const before=axios.get.mock.calls.length;
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  expect(axios.get.mock.calls.length).toBe(before);
  Object.defineProperty(document,'visibilityState',{configurable:true,value:'visible'});
  await act(async()=>window.dispatchEvent(new Event('endlesspath:logout')));
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  expect(axios.get.mock.calls.length).toBe(before);
  await act(async()=>root.render(null));
  await act(async()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed')));
  expect(axios.get.mock.calls.length).toBe(before);
});
