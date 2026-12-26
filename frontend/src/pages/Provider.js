import {CashBookingRecord} from '../components/CashBookingRecord';
import {CommissionBreakdown,CommissionSummary} from '../components/CommissionProjection';
import React, { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { DollarSign, Briefcase, Star, TrendingUp, Plus } from 'lucide-react';
import { API, useAuth, apiErrorMessage } from '../context/AuthContext';
import {BookingTimeline,ProviderLocation,useBookingFeed,statusLabel} from '../components/BookingTracking';
import { toast } from 'sonner';
import { Button } from '../components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from '../components/ui/dialog';
import { Input } from '../components/ui/input';
import { Textarea } from '../components/ui/textarea';
import { BookingQueue, WorkspaceNav, WorkspaceCredit, scheduleLabel, paymentLabel, servicePriceLabel } from '../components/OperationsQueue';
import { approvedPartner, ownsProviderBooking, providerMayWork, providerMayTransition, providerHistoryRow } from '../lib/partnerAccess';
import { FinishServiceGesture } from '../components/FinishServiceGesture';
import { MatchedDispatchPanel } from '../components/MatchedDispatchPanel';
import { matchedBooking } from '../lib/matchedDispatch';

export const ProviderDashboard = () => {
  const { user } = useAuth();
  const [earnings, setEarnings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [earningsError,setEarningsError]=useState('');

  useEffect(() => {
    fetchEarnings();
  }, []);

  const fetchEarnings = async () => {
    setLoading(true);setEarningsError('');
    try {
      const response = await axios.get(`${API}/provider/earnings`);
      setEarnings(response.data);
    } catch (error) {
      setEarningsError('Unable to load provider figures. Please retry.');
      setEarnings(null);
    } finally {
      setLoading(false);
    }
  };

  if (user?.provider_status === 'pending') {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="glass-card p-6 max-w-md w-full mx-4 text-center"><WorkspaceNav role="provider" current="/provider/dashboard"/>
          <div className="w-16 h-16 rounded-full bg-yellow-500/20 flex items-center justify-center mx-auto mb-4">
            <TrendingUp className="text-yellow-400" size={32} />
          </div>
          <h2 className="text-2xl font-heading font-bold mb-4">Pending Approval</h2>
          <p className="text-slate-400">Your account is under review by our admin team. You'll be able to accept jobs once approved.</p>
        </div>
      </div>
    );
  }

  if (!approvedPartner(user)) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="glass-card p-6 max-w-md w-full mx-4 text-center"><WorkspaceNav role="provider" current="/provider/dashboard"/>
          <h2 className="text-2xl font-heading font-bold mb-4 text-red-400">Account Inactive</h2>
          <p className="text-slate-400">Work actions are unavailable. Contact support to review your account, or view your booking history.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">Provider Dashboard</h1>
        <WorkspaceNav role="provider" current="/provider/dashboard"/>
        {loading&&<p role="status" className="text-slate-400 mb-3">Loading provider figures…</p>}
        {earningsError&&<p role="alert" className="text-red-300 mb-4">{earningsError} <button onClick={fetchEarnings} className="underline">Retry</button></p>}

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-8">
          <div className="glass-card p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center">
                <DollarSign className="text-white" size={24} />
              </div>
            </div>
            <p className="text-2xl font-bold text-slate-300">—</p>
            <p className="text-slate-400 text-sm" data-testid="provider-payout-unavailable">Payouts not connected</p>
          </div>

          <div className="glass-card p-6">
            <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center mb-4">
              <Briefcase className="text-white" size={24} />
            </div>
            <p className="text-3xl font-bold gradient-text">{earnings?.completed_jobs ?? '—'}</p>
            <p className="text-slate-400 text-sm">Completed Jobs</p>
          </div>

          <div className="glass-card p-6">
            <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center mb-4">
              <Star className="text-white" size={24} />
            </div>
            <p className="text-3xl font-bold gradient-text">{typeof earnings?.rating==='number' && (earnings.total_reviews??0)>0 ? earnings.rating.toFixed(1) : '—'}</p>
            <p className="text-slate-400 text-sm">Average Rating</p>
          </div>

          <div className="glass-card p-6">
            <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center mb-4">
              <Star className="text-white" size={24} />
            </div>
            <p className="text-3xl font-bold gradient-text">{earnings?.total_reviews ?? '—'}</p>
            <p className="text-slate-400 text-sm">Total Reviews</p>
          </div>
        </div>

        {!earningsError&&!loading&&<CommissionSummary summary={earnings?.commission_projection} role="provider"/>}
        <div className="glass-card p-8 text-center">
          <h2 className="text-2xl font-heading font-bold mb-4">Welcome to Your Dashboard</h2>
          <p className="text-slate-400 mb-6">Manage your services and respond to booking requests</p>
          <div className="flex flex-wrap justify-center gap-3">
            <Button onClick={() => window.location.href = '/provider/services'} data-testid="manage-services-btn" className="btn-primary">
              Manage Services
            </Button>
            <Button onClick={() => window.location.href = '/provider/bookings'} data-testid="view-requests-btn" className="btn-secondary">
              View Requests & Schedule
            </Button>
          </div>
        </div>
        <WorkspaceCredit/>
      </div>
    </div>
  );
};

export const ProviderServices = () => {
  const {user}=useAuth();
  const canEdit=approvedPartner(user);
  const [services, setServices] = useState([]);
  const [categories, setCategories] = useState([]);
  const [catalogueLoading,setCatalogueLoading]=useState(true);
  const [catalogueError,setCatalogueError]=useState('');
  const [categoriesError,setCategoriesError]=useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [formData, setFormData] = useState({
    title: '',
    description: '',
    category_id: '',
    price: 0,
    duration_minutes: 60,
    location: 'Vijayawada'
  });

  useEffect(() => {
    fetchServices();
    fetchCategories();
  }, []);

  const fetchServices = async () => {
    setCatalogueLoading(true);setCatalogueError('');
    try {
      const response = await axios.get(`${API}/services/provider/me`);
      setServices(response.data);
    } catch (error) {
      setCatalogueError('Unable to retrieve your services. Please try again.');
    } finally {setCatalogueLoading(false);}
  };

  const fetchCategories = async () => {
    setCategoriesError('');
    try {
      const response = await axios.get(`${API}/categories`);
      setCategories(response.data);
    } catch (error) {
      setCategoriesError('Categories unavailable. Try again before creating a service.');
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    if(!canEdit)return;
    try {
      if (editing) await axios.put(`${API}/services/${editing}`, formData);
      else await axios.post(`${API}/services`, formData);
      toast.success(editing?'Service updated':'Service created successfully!');
      setEditing(null);
      setCreateOpen(false);
      fetchServices();
      setFormData({ title: '', description: '', category_id: '', price: 0, duration_minutes: 60, location: 'Vijayawada' });
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to save service');
    }
  };

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex justify-between items-center mb-8">
          <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text">My Services</h1>
          {canEdit&&<Dialog open={createOpen&&canEdit} onOpenChange={open=>{if(!canEdit)return;setCreateOpen(open);if(!open){setEditing(null);setFormData({title:'',description:'',category_id:'',price:0,duration_minutes:60,location:'Vijayawada'});}}}>
            <DialogTrigger asChild>
              <Button data-testid="add-service-btn" className="btn-primary">
                <Plus className="mr-2" size={20} /> Add Service
              </Button>
            </DialogTrigger>
            <DialogContent className="bg-slate-900 border-slate-800 max-w-2xl">
              <DialogHeader>
                <DialogTitle className="text-white">{editing?'Edit Service':'Create New Service'}</DialogTitle>
              </DialogHeader>
              <form onSubmit={handleCreate} className="space-y-4 mt-4">
                {categoriesError && <div role="alert" className="text-amber-300"><p>{categoriesError}</p><button type="button" onClick={fetchCategories} className="underline">Retry categories</button></div>}
                <div>
                  <label className="text-slate-300 text-sm mb-2 block">Service Title</label>
                  <Input
                    data-testid="service-title-input"
                    value={formData.title}
                    onChange={(e) => setFormData({...formData, title: e.target.value})}
                    className="bg-slate-950 border-slate-800 text-white"
                    required
                  />
                </div>
                <div>
                  <label className="text-slate-300 text-sm mb-2 block">Description</label>
                  <Textarea
                    data-testid="service-description-input"
                    value={formData.description}
                    onChange={(e) => setFormData({...formData, description: e.target.value})}
                    className="bg-slate-950 border-slate-800 text-white"
                    required
                  />
                </div>
                <div>
                  <label className="text-slate-300 text-sm mb-2 block">Category</label>
                  <select
                    data-testid="service-category-select"
                    value={formData.category_id}
                    onChange={(e) => setFormData({...formData, category_id: e.target.value})}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg px-4 py-3 text-slate-200"
                    required
                  >
                    <option value="">Select category</option>
                    {categories.map((cat) => (
                      <option key={cat.id} value={cat.id}>{cat.name}</option>
                    ))}
                  </select>
                </div>
                {formData.category_id && (categories.find(c=>c.id===formData.category_id)?.sub_services || []).length>0 && <p className="text-slate-400 text-xs" data-testid="provider-category-examples">Possible service types: {categories.find(c=>c.id===formData.category_id).sub_services.join(' · ')}. Publish only services you actually offer.</p>}
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="text-slate-300 text-sm mb-2 block">Price (₹)</label>
                    <Input
                      type="number"
                      data-testid="service-price-input"
                      value={formData.price}
                      onChange={(e) => setFormData({...formData, price: parseFloat(e.target.value)})}
                      className="bg-slate-950 border-slate-800 text-white"
                      required
                    />
                  </div>
                  <div>
                    <label className="text-slate-300 text-sm mb-2 block">Duration (minutes)</label>
                    <Input
                      type="number"
                      data-testid="service-duration-input"
                      value={formData.duration_minutes}
                      onChange={(e) => setFormData({...formData, duration_minutes: parseInt(e.target.value)})}
                      className="bg-slate-950 border-slate-800 text-white"
                      required
                    />
                  </div>
                </div>
                <div>
                  <label className="text-slate-300 text-sm mb-2 block">Location</label>
                  <Input
                    data-testid="service-location-input"
                    value={formData.location}
                    onChange={(e) => setFormData({...formData, location: e.target.value})}
                    className="bg-slate-950 border-slate-800 text-white"
                    required
                  />
                </div>
                <Button type="submit" data-testid="create-service-btn" className="w-full btn-primary">
                  {editing?'Save Changes':'Create Service'}
                </Button>
              </form>
            </DialogContent>
          </Dialog>}
        </div>

        <WorkspaceNav role="provider" current="/provider/services"/>
        {!canEdit&&<p role="status" className="text-amber-200 mb-4">Your services are read-only. Contact support to review your partner approval.</p>}
        {catalogueLoading ? <div className="glass-card p-12 text-center" role="status">Loading your services…</div> :
        catalogueError ? <div role="alert" className="glass-card p-12 text-center"><p>{catalogueError}</p><Button className="btn-secondary mt-3" onClick={fetchServices}>Retry</Button></div> :
        services.length === 0 ? (
          <div className="glass-card p-12 text-center">
            <p className="text-slate-400 text-lg">{canEdit?'No services yet. Create your first service!':'No services to display.'}</p>
          </div>
        ) : (
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
            {services.map((service) => (
              <div key={service.id} data-testid={`service-${service.id}`} className="glass-card p-6">
                <h3 className="font-heading font-bold text-lg mb-2">{service.title}</h3>
                <p className="text-slate-400 text-sm mb-4 line-clamp-2">{service.description}</p>
                <div className="space-y-2 text-sm">
                  <p className="text-slate-300">Category: {service.category_name}</p>
                  <p className="text-violet-400 font-medium">₹{service.price}</p>
                  <p className="text-slate-400">{service.duration_minutes} mins</p>
                  {service.rating > 0 && (
                    <div className="flex items-center gap-1">
                      <Star size={16} className="text-yellow-400 fill-yellow-400" />
                      <span>{service.rating.toFixed(1)} ({service.reviews_count} reviews)</span>
                    </div>
                  )}
                </div>
                <p className="text-xs text-slate-400 mt-3">{service.is_active===false?'Paused':'Published'}</p>
                {canEdit&&<div className="flex gap-2 mt-3">
                  <Button className="btn-secondary" onClick={()=>{if(!canEdit)return;setEditing(service.id);setFormData({title:service.title,description:service.description,category_id:service.category_id,price:service.price,duration_minutes:service.duration_minutes,location:service.location});setCreateOpen(true);}}>Edit</Button>
                  <Button className="btn-secondary" onClick={async()=>{if(!canEdit)return;try{await axios.patch(`${API}/services/${service.id}/visibility`,{is_active:service.is_active===false});await fetchServices();toast.success('Listing visibility updated');}catch(e){toast.error('Could not update listing');}}}>{service.is_active===false?'Publish':'Pause'}</Button>
                </div>}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const ProviderBookings = () => {
  const {user}=useAuth();
  const {bookings,loading,error,refresh:fetchBookings}=useBookingFeed('provider');
  // A matched offer is not a booking record. Defensively display matched details only for the assigned account.
  const [updating,setUpdating]=useState(false);
  const inflight=useRef(false);
  const current=useRef();current.current={bookings,user,loading,error};
  const ownRows=bookings.filter(b=>ownsProviderBooking(b,user)&&(!matchedBooking(b)||(["assigned","cancelled"].includes(b.dispatch_state)&&b.provider_id===user?.id)));
  const safeRows=ownRows.map(b=>providerHistoryRow(b,user,loading||!!error));

  const updateStatus = async (bookingId, status) => {
    const latest=current.current;
    if(inflight.current || latest.loading || latest.error || !providerMayTransition(latest.bookings.find(b=>b.id===bookingId),latest.user,status)) return false;
    inflight.current=true;setUpdating(true);
    try {
      const response=await axios.patch(`${API}/bookings/${bookingId}/status`, { status });
      if(status==='completed'&&response.data?.status!=='updated'){
        toast.error('The server did not confirm completion. Refresh and check the booking.');
        await fetchBookings();return false;
      }
      toast.success('Status updated successfully!');
      await fetchBookings();return true;
    } catch (error) {
      toast.error(apiErrorMessage(error,'Unable to update booking status'));
      await fetchBookings();
      return false;
    }finally{inflight.current=false;setUpdating(false);}
  };

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">Booking Requests & Schedule</h1>
        <WorkspaceNav role="provider" current="/provider/bookings"/>
        <MatchedDispatchPanel user={user} onAssigned={fetchBookings}/>
        <div className="mb-4 flex justify-between items-center gap-2"><p className="text-sm text-slate-300">Your requested and assigned jobs. Refreshes while open.</p><Button className="btn-secondary" data-testid="provider-booking-refresh" onClick={fetchBookings} disabled={loading||updating}>Refresh</Button></div>
        {error && <p role="alert" className="text-red-300 mb-4">{error} {safeRows.length?'Loaded records may be stale; status actions are disabled.':''} <button className="underline" onClick={fetchBookings}>Retry</button></p>}

        {loading ? (
          <div className="text-center py-20">
            <div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full mx-auto"></div>
          </div>
        ) : error&&!bookings.length?null:(
          <BookingQueue bookings={safeRows} scope="provider" renderBooking={(booking)=>{
            const allowed=providerMayWork(booking,user)&&!error&&!loading;
            return (
              <div key={booking.id} data-testid={`booking-${booking.id}`} className="glass-card p-4 md:p-6">
                <div className="flex flex-wrap justify-between items-start gap-3 mb-4">
                  <div>
                    <h3 className="text-xl font-heading font-bold mb-1">{booking.service_title}</h3>
                    {allowed&&booking.customer_name&&<p className="text-slate-400 text-sm">Customer: {booking.customer_name}</p>}
                  </div>
                  <span className={`px-3 py-1 rounded-full text-xs font-medium ${
                    booking.status === 'completed' ? 'bg-green-500/20 text-green-400' :
                    booking.status === 'accepted' ? 'bg-blue-500/20 text-blue-400' :
                    booking.status === 'pending' ? 'bg-yellow-500/20 text-yellow-400' :
                    'bg-red-500/20 text-red-400'
                  }`}>
                    {statusLabel(booking.status) || 'Unknown booking status'}
                  </span>
                </div>

                <p className="text-slate-300 text-sm mb-4">
                  Scheduled: {scheduleLabel(booking.scheduled_date)}
                </p>
                {allowed&&booking.notes && <p className="text-slate-400 text-sm mb-4">Notes: {booking.notes}</p>}

                <p className="text-sm text-slate-300 mb-2">{servicePriceLabel(booking.price)}</p>
                <p className="text-sm text-amber-200" data-testid="provider-booking-payment">Payment: {paymentLabel(booking)}</p>
                <BookingTimeline booking={booking} showPayment={false} showJobPin={allowed}/>
                {!allowed&&['pending','accepted','on_the_way','in_progress'].includes(booking.status)&&<p data-testid="provider-work-restricted" role="status" className="text-amber-200 my-3">Work actions unavailable. Contact support about this booking. Customer information is restricted.</p>}
                <CommissionBreakdown booking={booking} stale={loading||!!error}/>
                <CashBookingRecord booking={booking} role="provider" refresh={fetchBookings} disabled={loading||updating||!!error}/>
                {allowed&&<ProviderLocation booking={booking} refresh={fetchBookings} />}
                {allowed&&booking.status === 'pending' && (
                  <div className="flex gap-3">
                    <Button
                      disabled={updating||!!error}
                      onClick={() => updateStatus(booking.id, 'accepted')}
                      data-testid={`accept-${booking.id}`}
                      className="btn-primary flex-1"
                    >
                      Accept
                    </Button>
                    <Button
                      disabled={updating||!!error}
                      onClick={() => updateStatus(booking.id, 'rejected')}
                      data-testid={`reject-${booking.id}`}
                      className="btn-secondary flex-1"
                    >
                      Reject
                    </Button>
                  </div>
                )}

                {allowed&&['accepted','on_the_way'].includes(booking.status) && (
                  <Button disabled={updating||!!error} onClick={()=>updateStatus(booking.id, {accepted:'on_the_way', on_the_way:'in_progress'}[booking.status])}
                    data-testid={`advance-${booking.id}`} className="btn-primary w-full mt-3">
                    {{accepted:'Begin travel / On the way',on_the_way:'Arrived / Start service'}[booking.status]}
                  </Button>
                )}
                {allowed&&booking.status==='in_progress'&&<FinishServiceGesture booking={booking} disabled={updating||!!error} onFinish={()=>updateStatus(booking.id,'completed')}/>}
              </div>
            );}}/>
        )}
        <WorkspaceCredit/>
      </div>
    </div>
  );
};
