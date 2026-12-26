/* Mock UI tests only: no real booking, provider, payment or notification. */
import React,{act} from 'react';
import {createRoot} from 'react-dom/client';
import axios from 'axios';
import {toast} from 'sonner';
import {CashBookingRecord} from './components/CashBookingRecord';
import {paymentLabel} from './components/OperationsQueue';
import {bookingRequest,cashAction,cashPricePaise,validCashCreated,validCashResult} from './lib/cashRecords';

jest.mock('axios',()=>({__esModule:true,default:{patch:jest.fn()}}));
jest.mock('sonner',()=>({toast:{success:jest.fn(),error:jest.fn()}}));
jest.mock('./context/AuthContext',()=>({API:'/api',apiErrorMessage:(e,f)=>e?.response?.data?.detail||f}));
jest.mock('./components/ui/button',()=>({Button:({children,...p})=><button {...p}>{children}</button>}));

const base={id:'cash-qa',status:'completed',payment_mode:'cash',payment_status:'cash_due',cash_expected_amount_paise:12500,price:125};
const record=(status)=>({...base,payment_status:status});
const result=(status)=>({booking_id:base.id,payment_mode:'cash',payment_status:status,cash_expected_amount_paise:12500,cash_verified:false,payout_created:false});
let root,div,refresh;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;div=document.createElement('div');document.body.append(div);root=createRoot(div);refresh=jest.fn().mockResolvedValue();jest.clearAllMocks();axios.patch.mockReset();});
afterEach(async()=>{await act(async()=>root.unmount());div.remove();});
async function render(booking,role,props={}){await act(async()=>root.render(<CashBookingRecord booking={booking} role={role} refresh={refresh} {...props}/>));}
async function click(id){await act(async()=>div.querySelector(`[data-testid="${id}"]`).click());}

test('cash booking payload keeps selected provider consent off, no client amount or payment flag',()=>{
 const fields={service_id:'s1',scheduled_date:'2027-01-20T08:00:00Z',notes:'fictional',service_address:'fictional'};
 expect(bookingRequest(fields,'cash',true)).toEqual({...fields,allow_partner_reassignment:false,payment_method:'cash'});
 expect(bookingRequest(fields,'enquiry',true)).toEqual({...fields,allow_partner_reassignment:true});
 expect(cashPricePaise(125.50)).toBe(12550);
 for(const value of [0,-1,12.345,Infinity,'125'])expect(cashPricePaise(value)).toBeNull();
 expect(validCashCreated({id:'x',payment_mode:'cash',payment_status:'cash_due',cash_expected_amount_paise:12500},12500)).toBe(true);
 expect(validCashCreated({id:'x',payment_status:'unpaid'},12500)).toBe(false);
 expect(validCashCreated({id:'x',payment_mode:'cash',payment_status:'cash_due',cash_expected_amount_paise:99999},12500)).toBe(false);
});
test('cash report only after completed booking and explicit second confirmation',async()=>{
 await render({...base,status:'accepted'},'provider');
 expect(div.querySelector('[data-testid="cash-choose-report-cash-qa"]')).toBeNull();
 expect(div.textContent).toContain('No upfront collection');
 await render(base,'provider');
 await click('cash-choose-report-cash-qa');
 expect(axios.patch).not.toHaveBeenCalled();
 expect(div.textContent).toContain('I received this exact cash amount in person');
 expect(div.textContent).toContain('not a payment receipt');
 axios.patch.mockResolvedValue({data:result('cash_reported')});
 await click('cash-submit-cash-qa');
 expect(axios.patch).toHaveBeenCalledTimes(1);
 expect(axios.patch).toHaveBeenCalledWith('/api/bookings/cash-qa/cash/report',{amount_paise:12500});
 expect(refresh).toHaveBeenCalledTimes(1);
 expect(toast.success).toHaveBeenCalledWith('Cash statement recorded. No payment verification or settlement occurred.');
});
test('customer explicitly acknowledges or disputes only an existing report',async()=>{
 await render(base,'customer');
 expect(div.querySelector('[data-testid="cash-choose-confirm-cash-qa"]')).toBeNull();
 await render(record('cash_reported'),'customer');
 await click('cash-choose-dispute-cash-qa');
 expect(axios.patch).not.toHaveBeenCalled();
 axios.patch.mockResolvedValue({data:result('cash_disputed')});
 await click('cash-submit-cash-qa');
 expect(axios.patch).toHaveBeenCalledWith('/api/bookings/cash-qa/cash/acknowledge',{amount_paise:12500,decision:'dispute'});
 await render(record('cash_disputed'),'customer');
 expect(div.textContent).toContain('No refund has been issued');
 expect(div.querySelector('[data-testid="cash-choose-confirm-cash-qa"]')).toBeNull();
});
test('admin reconciliation offered only after customer acknowledgement, never on due or dispute',async()=>{
 for(const status of ['cash_due','cash_reported','cash_disputed']){await render(record(status),'admin');expect(div.querySelector('[data-testid="cash-choose-reconcile-cash-qa"]')).toBeNull();}
 await render(record('cash_acknowledged'),'admin');
 await click('cash-choose-reconcile-cash-qa');
 expect(axios.patch).not.toHaveBeenCalled();
 axios.patch.mockResolvedValue({data:result('cash_reconciled_record')});
 await click('cash-submit-cash-qa');
 expect(axios.patch).toHaveBeenCalledWith('/api/admin/bookings/cash-qa/cash/reconcile',{amount_paise:12500});
 await render(record('cash_reconciled_record'),'admin');
 expect(div.textContent).toContain('not independent verification');
 expect(div.querySelector('[data-testid="cash-choose-reconcile-cash-qa"]')).toBeNull();
});
test('digital, invalid or stale state never exposes an active cash mutation',async()=>{
 await render({...base,payment_mode:'cashfree_production',payment_status:'paid'},'provider');
 expect(div.textContent).toBe('');
 await render({...base,cash_expected_amount_paise:'12500'},'provider');
 expect(div.textContent).toContain('Amount unavailable');
 expect(div.querySelector('[data-testid="cash-choose-report-cash-qa"]')).toBeNull();
 await render(base,'provider',{disabled:true});
 expect(div.querySelector('[data-testid="cash-choose-report-cash-qa"]').disabled).toBe(true);
 expect(axios.patch).not.toHaveBeenCalled();
});
test('duplicate UI submit locked while busy; unexpected result cannot claim success',async()=>{
 await render(base,'provider');await click('cash-choose-report-cash-qa');
 let resolve;
 axios.patch.mockImplementation(()=>new Promise(ok=>{resolve=ok;}));
 const submit=div.querySelector('[data-testid="cash-submit-cash-qa"]');
 await act(async()=>{submit.click();submit.click();});
 expect(axios.patch).toHaveBeenCalledTimes(1);
 await act(async()=>resolve({data:{...result('cash_reported'),cash_verified:true}}));
 expect(toast.success).not.toHaveBeenCalled();
 expect(toast.error).toHaveBeenCalled();
 expect(refresh).toHaveBeenCalledTimes(1);
});
test('payment labels and action helpers never claim cash is paid',()=>{
 expect(paymentLabel(record('cash_reconciled_record'))).toContain('not independently verified');
 expect(paymentLabel(record('cash_disputed'))).toContain('support review');
 expect(paymentLabel(record('cash_due'))).toContain('not paid');
 const action=cashAction(base,'provider','report');
 expect(validCashResult(result('cash_reported'),base,action)).toBe(true);
 expect(validCashResult({...result('cash_reported'),payment_status:'paid'},base,action)).toBe(false);
 expect(cashAction({...base,payment_mode:'cashfree_sandbox'},'provider','report')).toBeNull();
 expect(cashAction(record('cash_due'),'admin','reconcile')).toBeNull();
});
