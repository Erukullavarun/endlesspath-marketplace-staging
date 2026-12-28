import React, { useState, useEffect, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { Search, Star, Clock, MapPin, UserRound, ArrowLeft, X, SearchX, Banknote, ClipboardList } from 'lucide-react';
import { toast } from 'sonner';
import { API, apiErrorMessage } from '../context/AuthContext';
import {newCashfreeCheckout,getCashfreeConfig,getCashfreeEligibility,disabledCashfree} from '../lib/cashfree';
import {bookingRequest,cashPricePaise,validCashCreated} from '../lib/cashRecords';
import { useAuth } from '../context/AuthContext';
import { Button } from '../components/ui/button';
import { CouponQuote } from '../components/CouponQuote';
import { OnlinePaymentChoices } from '../components/OnlinePaymentChoices';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogTrigger } from '../components/ui/dialog';
import { BookingProgress,ServiceDetailsStep,CartStep,CheckoutSummary,validRequestedSlot } from '../components/ServiceJourney';
import { SEARCH_LIMIT, formatServicePrice, hasServiceRating } from '../lib/catalogue';
import { useQaDispatch, dispatchIntent, unpaidRequestPayload, dispatchResultConfirmed } from '../lib/matchedDispatch';
import './marketplace.css';
import {categoryAvailability,categoryExamples} from '../lib/categoryAvailability';

export const ServicesPage = () => {
  const [services, setServices] = useState([]);
  const [categories, setCategories] = useState([]);
  const [params, setParams] = useSearchParams();
  const selectedCategory = params.get('category') || '';
  const searchQuery = (params.get('q') || '').slice(0, SEARCH_LIMIT);
  const [sort, setSort] = useState('default');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [categoryError, setCategoryError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [categoryAttempt, setCategoryAttempt] = useState(0);
  const { user,loading:authLoading,qaLoginOnly } = useAuth();
  const userId=user?.id;
  const dispatch=useQaDispatch(user?.role==='customer'?user:null);
  const updateFilter = (key, value, replace = false) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace });
  };
  const clearFilters = () => { setParams({}); setSort('default'); };

  const [paymentConfig,setPaymentConfig]=useState(disabledCashfree);
  useEffect(()=>{let active=true;setPaymentConfig(disabledCashfree);if(!authLoading)getCashfreeConfig().then(c=>{if(active)setPaymentConfig(c);});return()=>{active=false;};},[authLoading,userId]);
  useEffect(() => {
    const controller = new AbortController();
    setCategories([]);setCategoryError(false);
    if(authLoading)return()=>controller.abort();
    axios.get(`${API}/categories`, { signal: controller.signal }).then(response => {
      if (!controller.signal.aborted) setCategories(Array.isArray(response.data) ? response.data : []);
    }).catch(() => { if (!controller.signal.aborted) setCategoryError(true); });
    return () => controller.abort();
  }, [categoryAttempt,authLoading,userId]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    setServices([]);
    if(authLoading)return()=>controller.abort();
    const delay = setTimeout(async () => {
      try {
        const filters = {};
        if (selectedCategory) filters.category_id = selectedCategory;
        if (searchQuery.trim()) filters.search = searchQuery.trim();
        const response = await axios.get(`${API}/services`, { params: filters, signal: controller.signal });
        if (!controller.signal.aborted) setServices(Array.isArray(response.data) ? response.data : []);
      } catch (err) {
        if (!controller.signal.aborted) setError('Unable to load services. Please check your connection and try again.');
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 180);
    return () => { clearTimeout(delay); controller.abort(); };
  }, [selectedCategory, searchQuery, attempt,authLoading,userId]);

  const shown = [...services];
  const priceOrLast = service => typeof service.price === 'number' && Number.isFinite(service.price) && service.price >= 0 ? service.price : Infinity;
  if (sort === 'price-low') shown.sort((a,b) => priceOrLast(a)-priceOrLast(b));
  if (sort === 'price-high') shown.sort((a,b) => {
    const x=priceOrLast(a), y=priceOrLast(b); if(x===Infinity) return y===Infinity?0:1; if(y===Infinity) return -1; return y-x;
  });
  if (sort === 'rating') shown.sort((a,b) => (hasServiceRating(b) ? b.rating : -1) - (hasServiceRating(a) ? a.rating : -1));
  const category = categories.find(cat => cat.id === selectedCategory);
  const activeCategory = category?.name;
  const examples = categoryExamples(category);

  return <main className="market-page market-catalogue"><div className="market-container">
    <Link to="/" className="market-text-link market-back"><ArrowLeft size={16}/> Back to home</Link>
    <div className="market-catalogue-heading"><div><p className="market-eyebrow">Explore local services</p><h1>Browse services</h1><p>Compare the listed prices, estimated durations and providers.</p></div></div>
    <section className="market-filter-panel" aria-label="Service filters">
      <div className="market-field"><label htmlFor="service-search">Search services</label><div className="market-search"><Search aria-hidden="true" size={19}/><input id="service-search" type="search" data-testid="service-search-input" placeholder="Search services…" value={searchQuery} maxLength={SEARCH_LIMIT} onChange={e => updateFilter('q', e.target.value, true)} /></div></div>
      <div className="market-field"><label htmlFor="category-filter">Category</label><select id="category-filter" data-testid="category-filter" value={selectedCategory} onChange={e => updateFilter('category', e.target.value)}><option value="">All categories</option>{selectedCategory && !activeCategory && <option value={selectedCategory}>Selected category</option>}{categories.map(cat => <option key={cat.id} value={cat.id}>{cat.name} ({categoryAvailability(cat)})</option>)}</select></div>
      <div className="market-field"><label htmlFor="service-sort">Sort shown services</label><select id="service-sort" value={sort} onChange={e=>setSort(e.target.value)}><option value="default">Default order</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option><option value="rating">Highest rating</option></select></div>
      {(searchQuery || selectedCategory || sort !== 'default') && <button className="market-clear" type="button" onClick={clearFilters}><X size={15}/> Clear filters</button>}
    </section>
    {categoryError && <div className="market-inline-alert" role="alert">Categories are temporarily unavailable. <button type="button" onClick={() => setCategoryAttempt(n=>n+1)}>Retry categories</button></div>}
    {category && <aside className="market-filter-panel" aria-label="About selected category" data-testid="category-details"><div><strong>{category.name}</strong><p>{categoryAvailability(category)}</p>{examples.length>0&&<p className="text-sm">Examples of possible services (not listings): {examples.join(' · ')}</p>}</div></aside>}
    <section className="market-results" aria-busy={loading}>
      <div className="market-results-heading"><h2>{activeCategory || 'Service listings'}</h2>{!loading && !error && <p role="status">{shown.length} {shown.length === 1 ? 'result' : 'results'} shown</p>}</div>
      {loading ? <div role="status" className="market-status">Loading services…</div> : error ? <div role="alert" className="market-status"><p>{error}</p><button type="button" className="market-button market-button-outline" onClick={() => setAttempt(n=>n+1)}>Try again</button></div> : shown.length === 0 ? <div className="market-status"><SearchX size={32} strokeWidth={1.6} aria-hidden="true"/><h3>No services found</h3><p>{category && !searchQuery && category.service_count===0 ? "This category is listed for discovery, but no approved provider has published a service here yet." : "Try a different search or clear your filters."}</p><button type="button" className="market-button market-button-outline" onClick={clearFilters}>Clear filters</button></div> : <div className="market-service-grid">{shown.map(service => <ServiceCard key={service.id} service={service} user={user} qaLoginOnly={qaLoginOnly} paymentConfig={paymentConfig} matchedDispatchEnabled={dispatch.enabled} disableMatchedDispatch={dispatch.disable}/>)}</div>}
    </section>
  </div></main>;
};

const ServiceCard = ({ service, user, qaLoginOnly=false, paymentConfig, matchedDispatchEnabled=false, disableMatchedDispatch=()=>{} }) => {
  const [bookingOpen, setBookingOpen] = useState(false);
  const [step,setStep]=useState('details');
  const dialogRef=useRef(null),titleRef=useRef(null);
  const [allowPartnerReassignment,setAllowPartnerReassignment]=useState(false);
  const [bookingMethod,setBookingMethod]=useState('enquiry');
  const [couponCode,setCouponCode]=useState('');
  const couponHold=Boolean(couponCode.trim());
  const cashAmount=cashPricePaise(service.price);
  const [allowMatchedDispatch,setAllowMatchedDispatch]=useState(false);
  const [matchedNotice,setMatchedNotice]=useState('');
  const matchedIntent=useRef(null);
  const bookingBusy=useRef(false);
  const changeBookingOpen=open=>{setStep('details');setScheduledDate('');setAddress('');setNotes('');setCouponCode('');setAllowPartnerReassignment(false);setBookingMethod('enquiry');setAllowMatchedDispatch(false);setMatchedNotice('');setBookingOpen(open);};
  const [scheduledDate, setScheduledDate] = useState('');
  const [notes, setNotes] = useState('');
  const [address, setAddress] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const [paymentEligible,setPaymentEligible]=useState(false);
  const [quoteMismatch,setQuoteMismatch]=useState(false);
  const [acceptPolicy,setAcceptPolicy]=useState(false);
  useEffect(()=>{if(bookingOpen){dialogRef.current?.scrollTo?.({top:0});titleRef.current?.focus({preventScroll:true});}},[bookingOpen,step]);
  useEffect(()=>{
    let active=true;setPaymentEligible(false);setQuoteMismatch(false);setAcceptPolicy(false);
    if(bookingOpen&&step==='checkout'&&['sandbox','production'].includes(paymentConfig.mode)&&paymentConfig.booking&&user?.role==='customer'){
      getCashfreeEligibility(service.id,paymentConfig.mode).then(r=>{
        if(active){setPaymentEligible(r.allowed&&r.amount_paise===cashAmount);setQuoteMismatch(r.allowed&&r.amount_paise!==cashAmount);}
      });
    }
    return()=>{active=false;};
  },[bookingOpen,step,paymentConfig.mode,paymentConfig.booking,paymentConfig.policy_version,user?.id,user?.role,service.id,cashAmount]);

  const addToCart=()=>{
    if(!user){changeBookingOpen(false);navigate('/login');return;}
    if(user.role!=='customer'){toast.error('Only customers can book services');return;}
    setStep('cart');
  };
  const continueCheckout=()=>{if(validRequestedSlot(scheduledDate))setStep('checkout');};
  const bookingConfirmed=()=>window.dispatchEvent(new Event('endlesspath:booking-confirmed'));
  const handleBooking = async () => {
    if (!user) {
      toast.error('Please login to book services');
      navigate('/login');
      return;
    }

    if (user.role !== 'customer') {
      toast.error('Only customers can book services');
      return;
    }

    const requestedSlot=validRequestedSlot(scheduledDate);
    if (!requestedSlot) {
      toast.error('Select a future date and time in India time');
      return;
    }

    if(couponHold){toast.error('Remove the quote-only coupon to continue at the full listed price.');return;}
    if(bookingBusy.current)return;
    if(bookingMethod==="cash"&&cashAmount===null){toast.error("Cash is unavailable for this price.");return;}
    const useMatch=allowMatchedDispatch===true;
    if(useMatch&&(bookingMethod!=='enquiry'||!matchedDispatchEnabled)){setMatchedNotice('Matched dispatch is unavailable. Check My Bookings; no selected-provider request was sent.');return;}
    bookingBusy.current=true;setLoading(true);setMatchedNotice('');
    try {
      const fields={service_id:service.id,scheduled_date:requestedSlot,notes,service_address:address};
      if(useMatch)matchedIntent.current=dispatchIntent(matchedIntent.current,user.id,fields);
      const payload=useMatch?unpaidRequestPayload(fields,{matched:true,enabled:matchedDispatchEnabled,manual:false,key:matchedIntent.current.key}):bookingRequest(fields,bookingMethod,allowPartnerReassignment);
      const {data}=await axios.post(`${API}/bookings`,payload);
      if(useMatch&&!dispatchResultConfirmed(data))throw Error('Dispatch response could not be confirmed');
      if(bookingMethod==='cash'&&!validCashCreated(data,cashAmount)){toast.error('Cash booking response or amount could not be confirmed. Check My Bookings.');changeBookingOpen(false);navigate('/customer/bookings');return;}
      if(!useMatch&&bookingMethod!=='cash'&&!(typeof data?.id==='string'&&data.id.trim())){toast.error('Booking response could not be confirmed. Check My Bookings before retrying.');changeBookingOpen(false);navigate('/customer/bookings');return;}
      bookingConfirmed();
      toast.success(bookingMethod==='cash'?'Cash booking requested. No upfront payment collected.':useMatch?'QA request recorded. Check My Bookings for the current matching status.':'Booking created successfully!');
      if(useMatch)matchedIntent.current=null;
      changeBookingOpen(false);
      navigate('/customer/bookings');
    } catch (error) {
      if(useMatch){
        setMatchedNotice('Matched request was not confirmed. Check My Bookings before retrying; the same unchanged request reuses its key in this session. No selected-provider request was sent automatically.');
        if([401,403,503].includes(error?.response?.status))disableMatchedDispatch();
      }
      toast.error(apiErrorMessage(error,useMatch?'Unable to confirm the QA dispatch request':'Booking failed'));
    } finally {
      bookingBusy.current=false;setLoading(false);
    }
  };

  const handlePaidBooking=async()=>{
    if(!user){navigate('/login');return;}
    if(user.role!=='customer'){toast.error('Customer access required');return;}
    if(allowMatchedDispatch){toast.error('Turn off QA matched dispatch before starting any paid checkout.');return;}
    const requestedSlot=validRequestedSlot(scheduledDate);
    if(!requestedSlot){toast.error('Select a future booking time');return;}
    if(couponHold){toast.error('Remove the quote-only coupon to continue at the full listed price.');return;}
    if(bookingBusy.current)return;
    bookingBusy.current=true;setLoading(true);
    try{
      const live=paymentConfig.mode==='production';
      if(!paymentConfig.booking||!paymentEligible||cashAmount===null||cashAmount<100)throw new Error('Checkout is unavailable; refresh the listed price.');
      if(live&&(!acceptPolicy||!address.trim()||!paymentConfig.policy_version))throw new Error('Review the current payment terms and enter the service address first');
      const result=await newCashfreeCheckout({kind:'booking',service_id:service.id,scheduled_date:requestedSlot,notes,service_address:address,expected_amount_paise:cashAmount,...(live?{accepted_policy_version:paymentConfig.policy_version}:{})},paymentConfig.mode,user.id);
      if(result.status==='paid'&&result.kind==='booking'&&typeof result.reference_id==='string'&&result.reference_id.trim())bookingConfirmed();
      toast.info(result.status==='paid'?(live?'Payment confirmed; booking request created':'Sandbox payment confirmed; booking created'):result.status==='review'?(live?'Payment record needs support review. Do not pay again.':'Sandbox record needs support review. No real money collected.'):result.status==='expired'?'Checkout expired. Check payment status before starting again.':'Payment pending. Check My Bookings.');
      changeBookingOpen(false);navigate('/customer/bookings');
    }catch(e){toast.error(apiErrorMessage(e,e?.message||'Checkout unavailable. Check existing payments before retrying.'));changeBookingOpen(false);navigate('/customer/bookings');}
    finally{bookingBusy.current=false;setLoading(false);}
  };
  return (
    <article data-testid={`service-card-${service.id}`} className="market-service-card">
      <div className="market-service-top"><span className="market-service-category">{service.category_name}</span>{hasServiceRating(service) ? <span className="market-rating"><Star size={14} fill="currentColor" aria-hidden="true"/> {service.rating.toFixed(1)} <span>({service.reviews_count} {service.reviews_count === 1 ? 'review' : 'reviews'})</span></span> : <span className="market-new-rating">No ratings yet</span>}</div>
      <h3>{service.title}</h3>
      <p className="market-service-description">{service.description}</p>
      <div className="market-service-details"><span><Clock size={16} aria-hidden="true"/>{Number.isFinite(service.duration_minutes)&&service.duration_minutes>0 ? `${service.duration_minutes} min` : 'Duration not listed'}</span><span><MapPin size={16} aria-hidden="true"/>{service.location || 'Location not listed'}</span><span><UserRound size={16} aria-hidden="true"/>By {service.provider_name || 'Provider not listed'}</span></div>
      <div className="market-service-bottom"><div className="market-price"><span>Listed price</span><strong>{formatServicePrice(service.price)}</strong></div>
        <Dialog open={bookingOpen} onOpenChange={open=>{if(!bookingBusy.current)changeBookingOpen(open);}}>
          <DialogTrigger asChild>
            <Button data-testid={`book-service-btn-${service.id}`} className="market-button market-button-primary">
              Book Now
            </Button>
          </DialogTrigger>
          <DialogContent ref={dialogRef} className="market-booking-dialog market-journey-dialog" onOpenAutoFocus={event=>{event.preventDefault();titleRef.current?.focus();}}>
            <DialogHeader className="journey-header">
              <DialogTitle ref={titleRef} tabIndex={-1}>{step==='details'?service.title:step==='cart'?'Your cart':'Checkout'}</DialogTitle>
              <DialogDescription>{step==='details'?'Service details':step==='cart'?'Review your selected service and request a slot.':'Review your details and choose how to book.'}</DialogDescription>
            </DialogHeader>
            <BookingProgress step={step}/>
            {step==='details'&&<ServiceDetailsStep service={service} onAdd={addToCart}/>}
            {step==='cart'&&<CartStep service={service} scheduledDate={scheduledDate} setScheduledDate={setScheduledDate} address={address} setAddress={setAddress} notes={notes} setNotes={setNotes} onBack={()=>setStep('details')} onContinue={continueCheckout}/>}
            {step==='checkout'&&<div className="space-y-4 mt-2" data-testid="checkout-payment-options">
              <CheckoutSummary service={service} scheduledDate={scheduledDate} address={address} notes={notes} user={user} qaLoginOnly={qaLoginOnly} bookingCreditsRequired={paymentConfig.booking_credits_required} loading={loading} onEdit={()=>setStep('cart')}/>
              {bookingOpen&&user?.role==='customer'&&<CouponQuote key={user.id+':'+service.id} userId={user.id} serviceId={service.id} listedPaise={cashAmount} code={couponCode} onCode={setCouponCode} disabled={loading}/>}
              <fieldset className="payment-method-fieldset"><legend>Choose how to book</legend>
                <label className={'payment-method-row'+(bookingMethod==='enquiry'?' is-selected':'')}><input type="radio" name={`booking-method-${service.id}`} data-testid="booking-method-enquiry" checked={bookingMethod==='enquiry'} disabled={loading} onChange={()=>setBookingMethod('enquiry')}/><ClipboardList size={20} aria-hidden="true"/><span className="payment-method-copy"><strong>Standard booking enquiry</strong><small>No payment collected</small></span><span className="payment-method-amount">₹0 now</span></label>
                <label className={'payment-method-row'+(bookingMethod==='cash'?' is-selected':'')}><input type="radio" name={`booking-method-${service.id}`} data-testid="booking-method-cash" checked={bookingMethod==='cash'} disabled={loading||cashAmount===null||allowMatchedDispatch} onChange={()=>{setBookingMethod('cash');setAllowPartnerReassignment(false);}}/><Banknote size={20} aria-hidden="true"/><span className="payment-method-copy"><strong>Cash after service</strong><small>Pay in cash to the selected partner after service</small></span>{cashAmount!==null&&<span className="payment-method-amount">{formatServicePrice(service.price)}</span>}</label>
                {bookingMethod==='cash'?<p data-testid="cash-booking-explanation">No upfront payment in the app. The server confirms the booked amount. Cash is recorded only after service; this request keeps the selected partner (no admin reassignment).</p>:<p>Listed price {formatServicePrice(service.price)}. This enquiry does not collect payment.</p>}
              </fieldset>
              {bookingMethod==='enquiry'&&<div className="market-booking-note"><label className="flex items-start gap-2"><input type="checkbox" className="mt-1 shrink-0" data-testid="allow-partner-reassignment" checked={allowPartnerReassignment} disabled={loading||allowMatchedDispatch} onChange={e=>setAllowPartnerReassignment(e.target.checked)}/><span>Allow Endless Path to assign another provider for this exact service at the same price.</span></label><p className="mt-2 text-xs">Optional, for the unpaid booking enquiry only. Leave this unchecked to request the listed provider. It does not apply to any paid checkout or cash booking.</p></div>}
              {bookingMethod==='enquiry'&&matchedDispatchEnabled&&<div className="market-booking-note" data-testid="dispatch-customer-choice"><p className="font-semibold text-xs text-amber-800">Matched partners · QA only</p><label className="flex items-start gap-2"><input type="checkbox" className="mt-1 shrink-0" data-testid="allow-matched-dispatch" checked={allowMatchedDispatch} disabled={loading} onChange={e=>{setAllowMatchedDispatch(e.target.checked);if(e.target.checked)setAllowPartnerReassignment(false);}}/><span>Search for an eligible partner for the exact listed service, price and zone instead of requesting only this provider.</span></label><p className="mt-2 text-xs">Unpaid enquiry only. Offers expire; a partner is not guaranteed. A booking credit may be used only after one partner accepts (or an eligible subscription applies). No live notifications or paid checkout. Leave unchecked for the current provider request. This cannot be combined with manual reassignment.</p></div>}
              {allowMatchedDispatch&&!matchedDispatchEnabled&&<div className="market-booking-note">Matched dispatch is unavailable. Check My Bookings before continuing. <button type="button" className="underline" disabled={loading} onClick={()=>setAllowMatchedDispatch(false)}>Switch to selected-provider request</button></div>}
              {matchedNotice&&<div role="alert" className="market-booking-note" data-testid="dispatch-request-error">{matchedNotice} <Link to="/customer/bookings" className="underline">My Bookings</Link></div>}
              <Button
                onClick={handleBooking}
                data-testid="confirm-booking-btn"
                disabled={loading||couponHold||(allowMatchedDispatch&&!matchedDispatchEnabled)}
                className="market-button market-button-primary w-full"
              >
                {loading ? 'Booking...' : bookingMethod==='cash'?'Request cash booking':allowMatchedDispatch?'Send matched QA enquiry':'Send booking enquiry'}
              </Button>
              <OnlinePaymentChoices config={paymentConfig} eligible={paymentEligible} amountPaise={cashAmount} priceLabel={formatServicePrice(service.price)} quoteMismatch={quoteMismatch} loading={loading||couponHold} matched={allowMatchedDispatch} address={address} acceptedPolicy={acceptPolicy} onAcceptPolicy={setAcceptPolicy} onPay={handlePaidBooking} />
            </div>}
          </DialogContent>
        </Dialog>
      </div>
    </article>
  );
};
