import React, { useState, useEffect, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { Search, Star, Clock, MapPin, UserRound, ArrowLeft, X, SearchX } from 'lucide-react';
import { toast } from 'sonner';
import { API, apiErrorMessage } from '../context/AuthContext';
import {newCashfreeCheckout,getCashfreeConfig,disabledCashfree} from '../lib/cashfree';
import {bookingRequest,cashPricePaise,validCashCreated} from '../lib/cashRecords';
import { useAuth } from '../context/AuthContext';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogTrigger } from '../components/ui/dialog';
import { Input } from '../components/ui/input';
import { Textarea } from '../components/ui/textarea';
import { SEARCH_LIMIT, formatServicePrice, hasServiceRating } from '../lib/catalogue';
import './marketplace.css';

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
  const { user } = useAuth();
  const updateFilter = (key, value, replace = false) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace });
  };
  const clearFilters = () => { setParams({}); setSort('default'); };

  const [paymentConfig,setPaymentConfig]=useState(disabledCashfree);
  useEffect(()=>{let active=true;getCashfreeConfig().then(c=>{if(active)setPaymentConfig(c);});return()=>{active=false;};},[]);
  useEffect(() => {
    const controller = new AbortController();
    setCategoryError(false);
    axios.get(`${API}/categories`, { signal: controller.signal }).then(response => {
      if (!controller.signal.aborted) setCategories(Array.isArray(response.data) ? response.data : []);
    }).catch(() => { if (!controller.signal.aborted) setCategoryError(true); });
    return () => controller.abort();
  }, [categoryAttempt]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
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
  }, [selectedCategory, searchQuery, attempt]);

  const shown = [...services];
  const priceOrLast = service => typeof service.price === 'number' && Number.isFinite(service.price) && service.price >= 0 ? service.price : Infinity;
  if (sort === 'price-low') shown.sort((a,b) => priceOrLast(a)-priceOrLast(b));
  if (sort === 'price-high') shown.sort((a,b) => {
    const x=priceOrLast(a), y=priceOrLast(b); if(x===Infinity) return y===Infinity?0:1; if(y===Infinity) return -1; return y-x;
  });
  if (sort === 'rating') shown.sort((a,b) => (hasServiceRating(b) ? b.rating : -1) - (hasServiceRating(a) ? a.rating : -1));
  const activeCategory = categories.find(cat => cat.id === selectedCategory)?.name;

  return <main className="market-page market-catalogue"><div className="market-container">
    <Link to="/" className="market-text-link market-back"><ArrowLeft size={16}/> Back to home</Link>
    <div className="market-catalogue-heading"><div><p className="market-eyebrow">Explore local services</p><h1>Browse services</h1><p>Compare the listed prices, estimated durations and providers.</p></div></div>
    <section className="market-filter-panel" aria-label="Service filters">
      <div className="market-field"><label htmlFor="service-search">Search services</label><div className="market-search"><Search aria-hidden="true" size={19}/><input id="service-search" type="search" data-testid="service-search-input" placeholder="Search services…" value={searchQuery} maxLength={SEARCH_LIMIT} onChange={e => updateFilter('q', e.target.value, true)} /></div></div>
      <div className="market-field"><label htmlFor="category-filter">Category</label><select id="category-filter" data-testid="category-filter" value={selectedCategory} onChange={e => updateFilter('category', e.target.value)}><option value="">All categories</option>{selectedCategory && !activeCategory && <option value={selectedCategory}>Selected category</option>}{categories.map(cat => <option key={cat.id} value={cat.id}>{cat.name}</option>)}</select></div>
      <div className="market-field"><label htmlFor="service-sort">Sort shown services</label><select id="service-sort" value={sort} onChange={e=>setSort(e.target.value)}><option value="default">Default order</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option><option value="rating">Highest rating</option></select></div>
      {(searchQuery || selectedCategory || sort !== 'default') && <button className="market-clear" type="button" onClick={clearFilters}><X size={15}/> Clear filters</button>}
    </section>
    {categoryError && <div className="market-inline-alert" role="alert">Categories are temporarily unavailable. <button type="button" onClick={() => setCategoryAttempt(n=>n+1)}>Retry categories</button></div>}
    <section className="market-results" aria-busy={loading}>
      <div className="market-results-heading"><h2>{activeCategory || 'Service listings'}</h2>{!loading && !error && <p role="status">{shown.length} {shown.length === 1 ? 'result' : 'results'} shown</p>}</div>
      {loading ? <div role="status" className="market-status">Loading services…</div> : error ? <div role="alert" className="market-status"><p>{error}</p><button type="button" className="market-button market-button-outline" onClick={() => setAttempt(n=>n+1)}>Try again</button></div> : shown.length === 0 ? <div className="market-status"><SearchX size={32} strokeWidth={1.6} aria-hidden="true"/><h3>No services found</h3><p>Try a different search or clear your filters.</p><button type="button" className="market-button market-button-outline" onClick={clearFilters}>Clear filters</button></div> : <div className="market-service-grid">{shown.map(service => <ServiceCard key={service.id} service={service} user={user} paymentConfig={paymentConfig}/>)}</div>}
    </section>
  </div></main>;
};

const ServiceCard = ({ service, user, paymentConfig }) => {
  const [bookingOpen, setBookingOpen] = useState(false);
  const [allowPartnerReassignment,setAllowPartnerReassignment]=useState(false);
  const [bookingMethod,setBookingMethod]=useState('enquiry');
  const cashAmount=cashPricePaise(service.price);
  const bookingBusy=useRef(false);
  const changeBookingOpen=open=>{setAllowPartnerReassignment(false);setBookingMethod('enquiry');setBookingOpen(open);};
  const [scheduledDate, setScheduledDate] = useState('');
  const [notes, setNotes] = useState('');
  const [address, setAddress] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const [paymentEligible,setPaymentEligible]=useState(false);
  const [acceptPolicy,setAcceptPolicy]=useState(false);
  useEffect(()=>{
    let active=true;setPaymentEligible(false);setAcceptPolicy(false);
    if(bookingOpen&&paymentConfig.mode==='production'&&paymentConfig.booking&&user?.role==='customer'){
      axios.get(`${API}/cashfree/eligibility/${encodeURIComponent(service.id)}`).then(r=>{if(active)setPaymentEligible(r.data.allowed===true);}).catch(()=>{});
    }
    return()=>{active=false;};
  },[bookingOpen,paymentConfig.mode,paymentConfig.booking,paymentConfig.policy_version,user?.id,user?.role,service.id]);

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

    if (!scheduledDate) {
      toast.error('Please select a date and time');
      return;
    }

    if(bookingBusy.current)return;
    if(bookingMethod==="cash"&&cashAmount===null){toast.error("Cash is unavailable for this price.");return;}
    bookingBusy.current=true;setLoading(true);
    try {
      const response=await axios.post(`${API}/bookings`, bookingRequest({
        service_id: service.id, scheduled_date: new Date(scheduledDate).toISOString(), notes, service_address: address
      },bookingMethod,allowPartnerReassignment));
      if(bookingMethod==="cash"&&!validCashCreated(response.data,cashAmount)){
        toast.error("Cash booking response or amount could not be confirmed. Check My Bookings before trying again.");
        changeBookingOpen(false);navigate("/customer/bookings");return;
      }
      toast.success(bookingMethod==="cash"?"Cash booking requested. No upfront payment collected.":"Booking created successfully!");
      changeBookingOpen(false);
      navigate('/customer/bookings');
    } catch (error) {
      toast.error(apiErrorMessage(error, 'Booking failed'));
    } finally {
      bookingBusy.current=false;setLoading(false);
    }
  };

  const handlePaidBooking=async()=>{
    if(!user){navigate('/login');return;}
    if(user.role!=='customer'){toast.error('Customer access required');return;}
    if(!scheduledDate||new Date(scheduledDate)<=new Date()){toast.error('Select a future booking time');return;}
    if(bookingBusy.current)return;
    bookingBusy.current=true;setLoading(true);
    try{
      const live=paymentConfig.mode==='production';
      if(!paymentConfig.booking||(live&&(!paymentEligible||!acceptPolicy||!address.trim()||!paymentConfig.policy_version)))throw new Error('Review the current payment terms and enter the service address first');
      const result=await newCashfreeCheckout({kind:'booking',service_id:service.id,scheduled_date:new Date(scheduledDate).toISOString(),notes,service_address:address,...(live?{accepted_policy_version:paymentConfig.policy_version}:{})},paymentConfig.mode,user.id);
      toast.info(result.status==='paid'?(live?'Payment confirmed; booking request created':'Sandbox payment confirmed; booking created'):result.status==='review'?'Payment verified; booking needs support review. Do not pay again.':result.status==='expired'?'Checkout expired. Check payment status before starting again.':'Payment pending. Check My Bookings.');
      changeBookingOpen(false);navigate('/customer/bookings');
    }catch(e){toast.error(apiErrorMessage(e,'Checkout unavailable'));}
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
          <DialogContent className="market-booking-dialog">
            <DialogHeader>
              <DialogTitle>Book Service</DialogTitle>
              <DialogDescription>Request {service.title} for a date and time that suits you.</DialogDescription>
            </DialogHeader>
            <div className="space-y-4 mt-4">
              <div>
                <label htmlFor={`booking-date-${service.id}`} className="market-booking-label">Scheduled Date &amp; Time</label>
                <Input
                  type="datetime-local"
                  id={`booking-date-${service.id}`}
                  data-testid="booking-date-input"
                  value={scheduledDate}
                  onChange={(e) => setScheduledDate(e.target.value)}
                  className="market-dialog-input"
                />
              </div>
              <div>
                <label htmlFor={`booking-address-${service.id}`} className="market-booking-label">Service address (optional)</label>
                <Input id={`booking-address-${service.id}`} data-testid="booking-address-input" value={address} onChange={e=>setAddress(e.target.value)} maxLength={500} className="market-dialog-input" />
              </div>
              <fieldset className="market-booking-note space-y-2"><legend className="font-semibold">Booking payment choice</legend>
                <label className="flex items-start gap-2"><input type="radio" name={`booking-method-${service.id}`} data-testid="booking-method-enquiry" checked={bookingMethod==='enquiry'} disabled={loading} onChange={()=>setBookingMethod('enquiry')}/><span>Standard booking enquiry (no payment collected)</span></label>
                <label className="flex items-start gap-2"><input type="radio" name={`booking-method-${service.id}`} data-testid="booking-method-cash" checked={bookingMethod==='cash'} disabled={loading||cashAmount===null} onChange={()=>{setBookingMethod('cash');setAllowPartnerReassignment(false);}}/><span>Pay in cash to the selected partner after service{cashAmount!==null?` · ${formatServicePrice(service.price)}`:''}</span></label>
                {bookingMethod==='cash'?<p data-testid="cash-booking-explanation">No upfront payment in the app. The server confirms the booked amount. Cash is recorded only after service; this request keeps the selected partner (no admin reassignment).</p>:<p>Listed price {formatServicePrice(service.price)}. This enquiry does not collect payment.</p>}
              </fieldset>
              <div>
                <label htmlFor={`booking-notes-${service.id}`} className="market-booking-label">Notes (optional)</label>
                <Textarea
                  id={`booking-notes-${service.id}`}
                  data-testid="booking-notes-input"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="market-dialog-input"
                  rows="3"
                />
              </div>
              {bookingMethod==='enquiry'&&<div className="market-booking-note"><label className="flex items-start gap-2"><input type="checkbox" className="mt-1 shrink-0" data-testid="allow-partner-reassignment" checked={allowPartnerReassignment} disabled={loading} onChange={e=>setAllowPartnerReassignment(e.target.checked)}/><span>Allow Endless Path to assign another provider for this exact service at the same price.</span></label><p className="mt-2 text-xs">Optional, for the unpaid booking enquiry only. Leave this unchecked to request the listed provider. It does not apply to any paid checkout or cash booking.</p></div>}
              <Button
                onClick={handleBooking}
                data-testid="confirm-booking-btn"
                disabled={loading}
                className="market-button market-button-primary w-full"
              >
                {loading ? 'Booking...' : bookingMethod==='cash'?'Request cash booking':'Send booking enquiry'}
              </Button>
              <p className="market-booking-note">Card / UPI: separate secure Cashfree checkout, only when available.</p>
              {paymentConfig.booking&&paymentConfig.mode==='sandbox'&&<><Button disabled={loading||service.price<1} onClick={handlePaidBooking} className="market-button market-button-outline w-full" data-testid="cashfree-booking-btn">Card / UPI · {formatServicePrice(service.price)} (sandbox test)</Button><p className="market-sandbox-note">Test checkout only; no money collected.</p></>}
              {paymentConfig.booking&&paymentConfig.mode==='production'&&paymentEligible&&<>
                <div className="market-booking-note"><label><input type="checkbox" checked={acceptPolicy} onChange={e=>setAcceptPolicy(e.target.checked)}/> I have read the <a href={paymentConfig.terms_url} target="_blank" rel="noreferrer" className="underline">booking terms</a> and <a href={paymentConfig.refund_policy_url} target="_blank" rel="noreferrer" className="underline">refund policy</a>.</label></div>
                <Button disabled={loading||service.price<1||!acceptPolicy||!address.trim()} onClick={handlePaidBooking} className="market-button market-button-outline w-full" data-testid="cashfree-booking-btn">Card / UPI · Pay {formatServicePrice(service.price)} securely</Button>
                <p className="market-booking-note">Payment is confirmed by Cashfree before a booking request is created. Provider acceptance is separate. Contact support for paid booking issues; do not pay twice.</p>
              </>}
              {(!paymentConfig.booking||!['sandbox','production'].includes(paymentConfig.mode)||(paymentConfig.mode==='production'&&!paymentEligible))&&<p className="market-booking-note" data-testid="digital-unavailable">Card / UPI is not enabled for this service or account. Use an enquiry or eligible cash booking.</p>}
            </div>
          </DialogContent>
        </Dialog>
      </div>
    </article>
  );
};
