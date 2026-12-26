import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { CreditCard, Calendar, Star, Package, TrendingUp, IndianRupee } from 'lucide-react';
import { API, useAuth, apiErrorMessage } from '../context/AuthContext';
import {newCashfreeCheckout,getCashfreeConfig,disabledCashfree} from '../lib/cashfree';
import {PendingCheckouts} from '../components/PendingCheckouts';
import {BookingTimeline,useBookingFeed,statusLabel} from '../components/BookingTracking';
import {CashBookingRecord} from '../components/CashBookingRecord';
import {EliteRewards} from '../components/EliteRewards';
import {partnerUnavailable} from '../lib/partnerAccess';
import {CustomerJobPin} from '../components/LiveBookingLocation';
import { dispatchStateLabel,bookingProviderLabel,matchedBooking } from '../lib/matchedDispatch';
import { toast } from 'sonner';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from '../components/ui/dialog';

export const CustomerDashboard = () => {
  const { user, refetchUser } = useAuth();
  const [membership, setMembership] = useState(null);
  const [membershipError,setMembershipError]=useState(false);
  const [bookingSnapshot, setBookingSnapshot] = useState(null);
  const [bookingsError, setBookingsError] = useState(false);
  const recentBookings = (bookingSnapshot || []).slice().sort((a,b) => String(b.created_at || '').localeCompare(String(a.created_at || ''))).slice(0,5);
  const completedBookings = bookingSnapshot?.filter(booking => booking.status === 'completed').length;
  const [paymentBusy,setPaymentBusy]=useState(false);
  const [checkoutVersion,setCheckoutVersion]=useState(0);
  const [paymentConfig,setPaymentConfig]=useState(disabledCashfree);
  useEffect(()=>{let active=true;getCashfreeConfig().then(c=>{if(active)setPaymentConfig(c);});return()=>{active=false;};},[]);

  useEffect(() => {
    fetchSubscription();
    fetchRecentBookings();
    const refreshMembership=()=>{if(document.visibilityState!=='hidden')fetchSubscription();};
    const timer=setInterval(refreshMembership,30000);
    document.addEventListener('visibilitychange',refreshMembership);
    return()=>{clearInterval(timer);document.removeEventListener('visibilitychange',refreshMembership);};
  }, []);

  const fetchSubscription = async () => {
    try {
      const response = await axios.get(`${API}/memberships`);
      if(!Array.isArray(response.data?.plans)||!response.data.plans.length)throw new Error("Invalid membership response");
      setMembership(response.data);setMembershipError(false);
    } catch (error) {
      setMembership(null);setMembershipError(true);
    }
  };

  const fetchRecentBookings = async () => {
    try {
      const response = await axios.get(`${API}/bookings/customer/me`);
      if (!Array.isArray(response.data)) throw new Error('Invalid booking response');
      setBookingSnapshot(response.data);
      setBookingsError(false);
    } catch (error) {
      setBookingSnapshot(null);
      setBookingsError(true);
    }
  };

  const initializePayment=async(plan)=>{
    if(paymentConfig.mode!=='sandbox'||!paymentConfig.subscription||!membership?.sandbox_checkout_enabled||membership.active)return;
    setPaymentBusy(true);
    try {const result=await newCashfreeCheckout({kind:'subscription',plan:plan.plan_type,expected_amount_paise:plan.amount_paise},'sandbox',user?.id);
      if(result.status==='paid'){toast.success('Sandbox membership confirmed (test only)');await fetchSubscription();await refetchUser();}
      else toast.info(result.status==='expired'?'Checkout expired. Start a new checkout.':result.status==='review'?'Sandbox record needs support review; do not pay again.':'Payment pending. Check your dashboard.');
    }catch(e){toast.error(apiErrorMessage(e,e?.message||'Sandbox checkout unavailable. Check your existing checkout.'));}
    finally{setPaymentBusy(false);setCheckoutVersion(n=>n+1);}
  };

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-4xl font-heading font-bold gradient-text mb-6">Dashboard</h1>
        <section aria-label="Account summary" className="glass-card p-5 mb-6">
          <p className="text-sm text-slate-400">Your account</p>
          <h2 className="text-xl font-semibold">{user?.full_name || 'Customer'}</h2>
          <div className="ep-account-links mt-4">
            <a href="/customer/bookings" data-testid="dashboard-my-bookings">Booking history</a>
            <a href="/services" data-testid="dashboard-find-service">Find a service</a>
            <a href="/account-deletion" data-testid="dashboard-account-settings">Account deletion</a>
          </div>
        </section>

        {membership?.active?.plan_type==='elite' && membership.current_plan==='elite' && !membershipError && <EliteRewards key={user?.id || "anonymous"} customerId={user?.id}/> }
        <p className="text-sm text-amber-300 mb-3">{paymentConfig.mode==='sandbox'?'Sandbox payments only. No real money collected.':paymentConfig.mode==='production'?'Online checkout is available only for approved physical services; digital subscriptions are not enabled.':'Online payments are not enabled.'}</p>
        <PendingCheckouts key={checkoutVersion} onPaid={async()=>{await fetchSubscription();await fetchRecentBookings();await refetchUser();}} />
        <div className="grid md:grid-cols-3 gap-6 mb-8">
          <div className="glass-card p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center">
                <CreditCard className="text-white" size={24} />
              </div>
              <span className="text-xs text-slate-400">Available</span>
            </div>
            <p className="text-3xl font-bold gradient-text">{user?.credits || 0}</p>
            <p className="text-slate-400 text-sm">Credits</p>
          </div>

          <div className="glass-card p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center">
                <Calendar className="text-white" size={24} />
              </div>
              <span className="text-xs text-slate-400">Booking history</span>
            </div>
            <p className="text-3xl font-bold gradient-text" data-testid="dashboard-total-bookings">{bookingSnapshot === null ? '—' : bookingSnapshot.length}{bookingSnapshot?.length === 100 ? '+' : ''}</p>
            <p className="text-slate-400 text-sm">Bookings</p>
            <p className="text-slate-400 text-sm mt-2" data-testid="dashboard-completed-bookings">{bookingSnapshot === null ? '—' : completedBookings} completed{bookingSnapshot?.length === 100 ? ' (loaded)' : ''}</p>
            {bookingsError && <p role="status" className="text-amber-200 text-sm mt-2">Booking totals unavailable</p>}
            {bookingSnapshot?.length === 100 && <p className="text-slate-400 text-xs mt-2">Showing the available 100 booking records.</p>}
          </div>

          <div className="glass-card p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center">
                <Package className="text-white" size={24} />
              </div>
              <span className="text-xs text-slate-400">Status</span>
            </div>
            <p className="text-xl font-bold text-white">
              {membershipError?'Unavailable':membership?.current_plan?membership.current_plan[0].toUpperCase()+membership.current_plan.slice(1):'Loading…'}
            </p>
            <p className="text-slate-400 text-sm">Membership</p>
          </div>
        </div>

        <section className="glass-card p-5 md:p-8 mb-8" data-testid="membership-plans" aria-label="Membership plans">
          <h2 className="text-2xl font-heading font-bold mb-2">Choose your membership</h2>
          <p className="text-sm text-slate-400 mb-5">Normal service booking and payment are available without a paid membership. Existing booking credits still apply to cash and enquiries. Paid plans are one-time, valid for six calendar months. No automatic renewal.</p>
          {membershipError?<p role="alert">Membership information unavailable. <button onClick={fetchSubscription} className="underline">Retry</button></p>:!membership?<p role="status">Loading membership options…</p>:<>
            {membership.active&&<div className="bg-emerald-900/20 border border-emerald-600 p-4 rounded-xl mb-5" data-testid="active-membership">
              <h3 className="font-bold capitalize">{membership.active.plan_type} test membership</h3>
              <p className="text-sm">Valid until {new Date(membership.active.end_date).toLocaleDateString()} · {membership.active.origin==='cashfree_sandbox'?'Sandbox payment confirmed':'Fictional QA fixture'} · No automatic renewal</p>
            </div>}
            <div className="grid md:grid-cols-3 gap-4">
              {membership.plans.map(plan=><article className="rounded-xl border border-slate-300/40 p-5" key={plan.plan_type} data-testid={'membership-'+plan.plan_type}>
                <h3 className="text-xl font-bold">{plan.name}</h3>
                <p className="text-3xl font-bold my-2">{plan.amount_paise===0?'Free':'₹'+plan.amount_paise/100}</p>
                <p className="text-sm min-h-[3rem]">{plan.duration_months===6?'One-time · six months':'No membership purchase required'}</p>
                <p className="text-sm mb-3">Normal service booking and payment</p>
                {plan.elite_rewards&&<p className="text-sm mb-3">Eligible for the six-service scratch reward while Elite is active; offer rules apply.</p>}
                {plan.plan_type==='basic'?<a className="btn-secondary block text-center" href="/services">Book a service</a>:<Button disabled={paymentBusy||!!membership.active||paymentConfig.mode!=='sandbox'||!paymentConfig.subscription||!membership.sandbox_checkout_enabled} onClick={()=>initializePayment(plan)} data-testid={'membership-buy-'+plan.plan_type} className="w-full btn-primary"> {membership.active?'Membership active':membership.sandbox_checkout_enabled&&paymentConfig.subscription?'Test checkout':'Paid checkout unavailable'}</Button>}
              </article>)}
            </div>
            <p className="text-xs text-slate-400 mt-4">Paid purchase is currently sandbox-only when enabled. No real charge, payout or automatic renewal.</p>
          </>}
        </section>

        <div className="glass-card p-6">
          <h2 className="text-2xl font-heading font-bold mb-6">Recent Bookings</h2>
          {bookingsError ? (
            <div className="text-center py-8">Booking history unavailable. <button type="button" className="text-violet-400 underline" onClick={fetchRecentBookings}>Retry</button></div>
          ) : bookingSnapshot === null ? (
            <p role="status" className="text-slate-400 text-center py-8">Loading bookings…</p>
          ) : recentBookings.length === 0 ? (
            <p className="text-slate-400 text-center py-8">No bookings yet</p>
          ) : (
            <div className="space-y-4">
              {recentBookings.map((booking) => (
                <div key={booking.id} data-testid={`booking-${booking.id}`} className="bg-slate-900/50 p-4 rounded-lg">
                  <div className="flex justify-between items-start">
                    <div>
                      <h3 className="font-medium mb-1">{booking.service_title}</h3>
                      <p className="text-sm text-slate-400">Provider: {bookingProviderLabel(booking)}</p>
                      {booking.provider_id&&partnerUnavailable(booking)&&<p className="text-amber-200 text-xs">Assigned partner currently unavailable. Contact support about this booking.</p>}
                      <p className="text-xs text-slate-500 mt-1">
                        {new Date(booking.scheduled_date).toLocaleString()}
                      </p>
                    </div>
                    <span className={`px-3 py-1 rounded-full text-xs font-medium ${
                      booking.status === 'completed' ? 'bg-green-500/20 text-green-400' :
                      booking.status === 'accepted' ? 'bg-blue-500/20 text-blue-400' :
                      booking.status === 'pending' ? 'bg-yellow-500/20 text-yellow-400' :
                      'bg-red-500/20 text-red-400'
                    }`}>
                      {dispatchStateLabel(booking)||booking.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

    </div>
  );
};

export const CustomerBookings = () => {
  const {bookings,loading,error,refresh:fetchBookings}=useBookingFeed('customer');

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-4xl font-heading font-bold gradient-text mb-8">My Bookings</h1>

        <PendingCheckouts onPaid={fetchBookings} />
        {error && <p role="alert" className="text-red-300">{error} <button onClick={fetchBookings}>Retry</button></p>}
        {loading ? (
          <div className="text-center py-20">
            <div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full mx-auto"></div>
          </div>
        ) : bookings.length === 0 ? (
          <div className="glass-card p-12 text-center">
            <p className="text-slate-400 text-lg">No bookings found</p>
          </div>
        ) : (
          <div className="space-y-4">
            {bookings.map((booking) => (
              <BookingCard key={booking.id} booking={booking} fetchBookings={fetchBookings} cashDisabled={loading||!!error} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

const BookingCard = ({ booking, fetchBookings, cashDisabled }) => {
  const [reviewOpen, setReviewOpen] = useState(false);
  const [rating, setRating] = useState(5);
  const [comment, setComment] = useState('');

  const submitReview = async () => {
    try {
      await axios.post(`${API}/reviews`, {
        booking_id: booking.id,
        rating,
        comment
      });
      toast.success('Review submitted successfully!');
      setReviewOpen(false);
      fetchBookings();
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to submit review');
    }
  };

  return (
    <div data-testid={`booking-card-${booking.id}`} className="glass-card p-6">
      <div className="flex justify-between items-start mb-4">
        <div>
          <h3 className="text-xl font-heading font-bold mb-1">{booking.service_title}</h3>
          <p className="text-slate-400 text-sm">Provider: {bookingProviderLabel(booking)}</p>
        </div>
        <span className={`px-3 py-1 rounded-full text-xs font-medium ${
          booking.status === 'completed' ? 'bg-green-500/20 text-green-400' :
          booking.status === 'accepted' ? 'bg-blue-500/20 text-blue-400' :
          booking.status === 'pending' ? 'bg-yellow-500/20 text-yellow-400' :
          'bg-red-500/20 text-red-400'
        }`}>
          {dispatchStateLabel(booking)||statusLabel(booking.status)}
        </span>
      </div>

      <div className="space-y-2 text-sm text-slate-300">
        <p><Calendar className="inline mr-2" size={16} />Scheduled: {new Date(booking.scheduled_date).toLocaleString()}</p>
        {booking.notes && <p className="text-slate-400">Notes: {booking.notes}</p>}
      </div>

      {matchedBooking(booking)&&booking.dispatch_state==='assigned'&&<p className="mt-2 text-xs text-violet-300" data-testid="dispatch-assigned-history">Partner assigned through matched QA request</p>}
      <BookingTimeline booking={booking} showLocation={!!booking.provider_id&&booking.assigned_provider_available===true&&!cashDisabled} showJobPin={!!booking.provider_id} />
      {booking.provider_id&&(partnerUnavailable(booking)?<p data-testid="assigned-partner-unavailable" role="status" className="text-amber-200 mt-3">Assigned partner currently unavailable. Contact support about this booking. No reassignment, cancellation or refund has been confirmed.</p>:!cashDisabled&&<CustomerJobPin booking={booking} refresh={fetchBookings} />)}
      <CashBookingRecord booking={booking} role="customer" refresh={fetchBookings} disabled={cashDisabled}/>
      {booking.status === 'completed' && (
        <div className="mt-4 pt-4 border-t border-slate-800">
          <Dialog open={reviewOpen} onOpenChange={setReviewOpen}>
            <DialogTrigger asChild>
              <Button data-testid={`review-btn-${booking.id}`} className="btn-secondary">
                <Star className="inline mr-2" size={16} />
                Leave Review
              </Button>
            </DialogTrigger>
            <DialogContent className="bg-slate-900 border-slate-800">
              <DialogHeader>
                <DialogTitle className="text-white">Rate Your Experience</DialogTitle>
              </DialogHeader>
              <div className="space-y-4 mt-4">
                <div>
                  <label className="text-slate-300 text-sm mb-2 block">Rating</label>
                  <div className="flex gap-2">
                    {[1, 2, 3, 4, 5].map((star) => (
                      <Star
                        key={star}
                        data-testid={`star-${star}`}
                        size={32}
                        className={`cursor-pointer ${star <= rating ? 'text-yellow-400 fill-yellow-400' : 'text-slate-600'}`}
                        onClick={() => setRating(star)}
                      />
                    ))}
                  </div>
                </div>
                <div>
                  <label className="text-slate-300 text-sm mb-2 block">Comment (Optional)</label>
                  <textarea
                    data-testid="review-comment-input"
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg px-4 py-3 text-slate-200"
                    rows="3"
                  />
                </div>
                <Button onClick={submitReview} data-testid="submit-review-btn" className="w-full btn-primary">
                  Submit Review
                </Button>
              </div>
            </DialogContent>
          </Dialog>
        </div>
      )}
    </div>
  );
};
