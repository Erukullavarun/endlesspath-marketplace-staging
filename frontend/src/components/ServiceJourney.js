import React from 'react';
import { ArrowLeft, ArrowRight, Clock, MapPin, UserRound, Star, ShoppingBag, CalendarDays } from 'lucide-react';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Textarea } from './ui/textarea';
import {formatServicePrice,hasServiceRating} from '../lib/catalogue';
import {fromIstInput,toIstInput} from '../lib/matchedDispatch';
import {scheduleLabel} from './OperationsQueue';
import carWashImage from '../assets/car-wash-representative.webp';

const STEPS=[['details','Service'],['cart','Cart'],['checkout','Checkout']];
export function validRequestedSlot(value,now=Date.now()){
 const iso=fromIstInput(value);
 return iso&&new Date(iso).getTime()>now?iso:null;
}
export function isCarWashListing(service){
 return typeof service?.title==='string'&&/\bcar[ -]*(?:wash(?:ing)?|clean(?:ing)?)\b/i.test(service.title);
}
export function BookingProgress({step}){
 const current=STEPS.findIndex(([id])=>id===step);
 return <ol className="journey-steps" aria-label="Booking progress">{STEPS.map(([id,name],i)=><li key={id} aria-current={id===step?'step':undefined} className={i<=current?'journey-step-active':''}><span aria-hidden="true">{i+1}</span>{name}</li>)}</ol>;
}
export function ServiceDetailsStep({service,onAdd}){
 const duration=Number.isFinite(service.duration_minutes)&&service.duration_minutes>0?`${service.duration_minutes} min`:'Duration not listed';
 return <section data-testid="service-detail-step" className="journey-body">
  {isCarWashListing(service)&&<figure className="journey-photo" data-testid="representative-car-wash"><img src={carWashImage} alt="Representative car washing scene: a car being hand washed with foam" width="840" height="560" decoding="async"/><figcaption>Representative service image, not a photo of this partner.</figcaption></figure>}
  <div className="journey-detail-header"><div><span className="market-service-category">{service.category_name}</span><p className="journey-price-label">Listed service price</p><strong className="journey-price">{formatServicePrice(service.price)}</strong></div><span className="journey-duration"><Clock size={16} aria-hidden="true"/>{duration}</span></div>
  <div className="journey-info-card"><h3>About the service</h3><p className="journey-wrap">{service.description||'No additional service description provided.'}</p></div>
  <div className="journey-info-card"><h3>Service partner</h3><p><UserRound size={17} aria-hidden="true"/> <span className="journey-wrap">{service.provider_name||'Provider not listed'}</span></p><p><MapPin size={17} aria-hidden="true"/> <span className="journey-wrap">{service.location||'Service area not listed'}</span></p><p>{hasServiceRating(service)?<><Star size={16} aria-hidden="true"/><span>{service.rating.toFixed(1)} · {service.reviews_count} {service.reviews_count===1?'review':'reviews'}</span></>:<span>No ratings yet</span>}</p></div>
  <div className="journey-action-footer"><Button type="button" data-testid="add-to-cart-btn" className="market-button market-button-primary w-full" onClick={onAdd}><ShoppingBag size={18} aria-hidden="true"/> Add to cart</Button></div>
 </section>;
}
export function CartStep({service,scheduledDate,setScheduledDate,address,setAddress,notes,setNotes,onBack,onContinue}){
 const valid=!!validRequestedSlot(scheduledDate);
 return <section data-testid="service-cart-step" className="journey-body">
  <div className="journey-cart-item"><div><p className="journey-kicker">1 service in cart</p><h3 className="journey-wrap">{service.title}</h3><p className="journey-subtle journey-wrap">{service.provider_name||'Provider not listed'}</p></div><strong>{formatServicePrice(service.price)}</strong></div>
  <div className="journey-info-card"><h3><CalendarDays size={18} aria-hidden="true"/> Request a time slot</h3><p className="journey-subtle">India time (IST). The partner confirms availability after your request.</p>
   <label htmlFor={`booking-date-${service.id}`} className="market-booking-label">Preferred date and time (IST)</label>
   <Input type="datetime-local" id={`booking-date-${service.id}`} data-testid="booking-date-input" value={scheduledDate} min={toIstInput(new Date().toISOString())} onChange={e=>setScheduledDate(e.target.value)} className="market-dialog-input" aria-describedby={`slot-help-${service.id}`}/>
   <p id={`slot-help-${service.id}`} className="journey-subtle" role={scheduledDate&&!valid?'alert':undefined}>{!valid?'Choose a future date and time to continue.':'Your request uses the selected India time.'}</p>
  </div>
  <div className="journey-info-card"><h3><MapPin size={18} aria-hidden="true"/> Service location</h3><label htmlFor={`booking-address-${service.id}`} className="market-booking-label">Service address (optional)</label>
   <Textarea id={`booking-address-${service.id}`} data-testid="booking-address-input" value={address} onChange={e=>setAddress(e.target.value)} maxLength={500} rows="3" className="market-dialog-input" placeholder="House / flat, street, area, landmark"/>
   <p className="journey-subtle">Add the exact address for your assigned partner. A live online checkout requires an address.</p>
   <label htmlFor={`booking-notes-${service.id}`} className="market-booking-label">Notes (optional)</label><Textarea id={`booking-notes-${service.id}`} data-testid="booking-notes-input" value={notes} onChange={e=>setNotes(e.target.value)} className="market-dialog-input" rows="2" maxLength={2000} placeholder="Any specific service instructions?"/>
  </div>
  <div className="journey-actions journey-action-footer"><Button type="button" data-testid="cart-back-btn" onClick={onBack} className="market-button market-button-outline"><ArrowLeft size={17} aria-hidden="true"/> Back</Button><Button type="button" data-testid="continue-checkout-btn" disabled={!valid} onClick={onContinue} className="market-button market-button-primary">Continue to checkout <ArrowRight size={17} aria-hidden="true"/></Button></div>
 </section>;
}
export function CheckoutSummary({service,scheduledDate,address,notes,onEdit,loading=false,user,qaLoginOnly=false,bookingCreditsRequired}){
 const iso=fromIstInput(scheduledDate);
 return <section className="journey-body" data-testid="service-checkout-step">
  <div className="journey-info-card"><div className="journey-checkout-title"><h3>Review your booking</h3><Button type="button" data-testid="edit-cart-btn" disabled={loading} className="market-button market-button-outline" onClick={onEdit}>Edit cart</Button></div>
   <dl className="journey-summary"><div><dt>Service</dt><dd>{service.title}</dd></div><div><dt>Listed provider</dt><dd>{service.provider_name||'Not listed'}</dd></div><div><dt>Requested slot</dt><dd data-testid="checkout-slot">{iso?scheduleLabel(iso):'Not selected'}</dd></div><div><dt>Service address</dt><dd data-testid="checkout-address">{address.trim()?address:'Not provided'}</dd></div>{notes.trim()&&<div><dt>Notes</dt><dd>{notes}</dd></div>}<div className="journey-summary-total"><dt>Listed service total</dt><dd>{formatServicePrice(service.price)}</dd></div></dl>
  </div>
  <p data-testid="checkout-credit-disclosure" className="journey-subtle">{bookingCreditsRequired===true||(bookingCreditsRequired!==false&&qaLoginOnly)?<>Preview enquiries and cash requests may use one booking credit; online payment is separate.{Number.isSafeInteger(user?.credits)&&user.credits>=0?` Available booking credits: ${user.credits}.`:''}{qaLoginOnly?' QA accounts normally start with five request credits.':''}</>:bookingCreditsRequired===false?'No booking credit or subscription is required. The listed service price remains payable.':'The server checks booking eligibility. The listed service price remains payable.'}</p>
 </section>;
}
