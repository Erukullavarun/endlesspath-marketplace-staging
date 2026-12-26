// Cash is an in-person statement workflow, not gateway verification.
const MAX_CASH_PAISE=1_000_000_000;
const labels={
  cash_due:'Cash due after service (not paid)',
  cash_reported:'Partner reported cash (customer confirmation pending)',
  cash_acknowledged:'Customer acknowledged report (admin review pending)',
  cash_disputed:'Cash report disputed (support review required)',
  cash_reconciled_record:'Cash statements reconciled (not independently verified)',
  cash_cancelled:'Cash booking cancelled (no collection recorded)'
};
export const cashStatusLabel=status=>labels[status] || 'Cash status unavailable; contact support';
export const validCashAmount=value=>Number.isSafeInteger(value)&&value>0&&value<=MAX_CASH_PAISE;
export function cashPricePaise(price){
  if(typeof price!=='number'||!Number.isFinite(price))return null;
  const value=Math.round(price*100);
  return validCashAmount(value)&&Math.abs(price*100-value)<1e-7?value:null;
}
export const cashAmountLabel=amount=>validCashAmount(amount)?new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:2}).format(amount/100):'Amount unavailable';
export function bookingRequest(fields,method,consent){
  return {...fields,allow_partner_reassignment:method==='cash'?false:consent===true,...(method==='cash'?{payment_method:'cash'}:{})};
}
export function validCashCreated(data,expected){
  return !!data&&typeof data.id==='string'&&data.id.length>0&&data.payment_mode==='cash'&&data.payment_status==='cash_due'
    &&validCashAmount(data.cash_expected_amount_paise)&&data.cash_expected_amount_paise===expected;
}
export function cashAction(booking,role,intent){
  if(booking?.payment_mode!=='cash'||booking.status!=='completed'||!validCashAmount(booking.cash_expected_amount_paise)||typeof booking.id!=='string'||!booking.id)return null;
  const amount_paise=booking.cash_expected_amount_paise,id=encodeURIComponent(booking.id),payload={amount_paise};
  if(role==='provider'&&booking.payment_status==='cash_due'&&intent==='report')return {path:'/bookings/'+id+'/cash/report',payload,target:'cash_reported'};
  if(role==='customer'&&booking.payment_status==='cash_reported'&&['confirm','dispute'].includes(intent))return {path:'/bookings/'+id+'/cash/acknowledge',payload:{...payload,decision:intent},target:intent==='confirm'?'cash_acknowledged':'cash_disputed'};
  if(role==='admin'&&booking.payment_status==='cash_acknowledged'&&intent==='reconcile')return {path:'/admin/bookings/'+id+'/cash/reconcile',payload,target:'cash_reconciled_record'};
  return null;
}
export function validCashResult(data,booking,action){
  return !!data&&data.booking_id===booking.id&&data.payment_mode==='cash'&&data.payment_status===action.target
    &&data.cash_expected_amount_paise===booking.cash_expected_amount_paise&&data.cash_verified===false&&data.payout_created===false;
}
