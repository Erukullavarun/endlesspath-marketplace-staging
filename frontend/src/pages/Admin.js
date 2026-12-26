import {CouponAdmin} from '../components/CouponAdmin';
import {AdminAddService} from '../components/AdminAddService';
import {CashBookingRecord} from '../components/CashBookingRecord';
import {CommissionBreakdown,CommissionSummary} from '../components/CommissionProjection';
import React, { useState, useEffect, useRef, useCallback } from 'react';
import axios from 'axios';
import { Users, Briefcase, DollarSign, TrendingUp, Check, X } from 'lucide-react';
import { API } from '../context/AuthContext';
import { toast } from 'sonner';
import { Button } from '../components/ui/button';
import { BookingQueue, ProviderQueue, WorkspaceNav, WorkspaceCredit, scheduleLabel, bookingStatusLabel, paymentLabel, servicePriceLabel } from '../components/OperationsQueue';
import { PartnerAssignmentControl, canAssignPartner } from '../components/PartnerAssignment';
import { dispatchStateLabel,bookingProviderLabel } from '../lib/matchedDispatch';

export const AdminDashboard = () => {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [statsError,setStatsError]=useState('');

  useEffect(() => {
    fetchStats();
  }, []);

  const fetchStats = async () => {
    setLoading(true);setStatsError('');
    try {
      const response = await axios.get(`${API}/admin/stats`);
      setStats(response.data);
    } catch (error) {
      setStatsError('Unable to load dashboard figures. Please retry.');
    } finally {
      setLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full"></div>
      </div>
    );
  }

  if (statsError) return <div role="alert" className="glass-card p-12 max-w-xl mx-auto my-12 text-center"><p>{statsError}</p><Button onClick={fetchStats} className="btn-secondary mt-4">Retry</Button></div>;
  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">Admin Dashboard</h1>
        <WorkspaceNav role="admin" current="/admin/dashboard"/>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-8">
          <div className="glass-card p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center">
                <Users className="text-white" size={24} />
              </div>
            </div>
            <p className="text-3xl font-bold gradient-text">{stats?.total_users ?? '—'}</p>
            <p className="text-slate-400 text-sm">Total Users</p>
          </div>

          <div className="glass-card p-6">
            <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center mb-4">
              <Briefcase className="text-white" size={24} />
            </div>
            <p className="text-3xl font-bold gradient-text">{stats?.total_bookings ?? '—'}</p>
            <p className="text-slate-400 text-sm">Total Bookings</p>
          </div>

          <div className="glass-card p-6">
            <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center mb-4">
              <TrendingUp className="text-white" size={24} />
            </div>
            <p className="text-3xl font-bold gradient-text">{stats?.total_providers ?? '—'}</p>
            <p className="text-slate-400 text-sm">Total Providers</p>
          </div>

          <div className="glass-card p-6">
            <div className="w-12 h-12 rounded-full bg-gradient-to-r from-violet-500 to-cyan-500 flex items-center justify-center mb-4">
              <DollarSign className="text-white" size={24} />
            </div>
            <p className="text-2xl font-bold text-slate-300">—</p>
            <p className="text-slate-400 text-sm">Live revenue not available</p>
            {stats?.payment_mode==='sandbox' && stats.sandbox_payment_total!=null && <p className="mt-2 text-xs text-amber-300" data-testid="sandbox-revenue-notice">Sandbox test total: ₹{stats.sandbox_payment_total} (not real money)</p>}
            {stats?.payment_mode==='production'&&<div className="mt-2 text-xs text-slate-300">Confirmed gross customer payments: ₹{stats.production_gross_confirmed ?? 0} (not settled or net revenue). Support reviews: {stats.production_paid_review_count ?? 0}; amount mismatches: {stats.production_payment_mismatch_count ?? 0}.</div>}
          </div>
        </div>

        <CommissionSummary summary={stats?.commission_projection} role="admin"/>
        <div className="glass-card p-8">
          <h2 className="text-2xl font-heading font-bold mb-6">Quick Actions</h2>
          <div className="grid md:grid-cols-3 gap-4">
            <Button onClick={()=>document.getElementById('admin-add-service')?.scrollIntoView({block:'start'})} data-testid="manage-add-service-btn" className="btn-primary">Add Service</Button>
            <Button
              onClick={() => window.location.href = '/admin/providers'}
              data-testid="manage-providers-btn"
              className="btn-primary"
            >
              Manage Providers
              {stats?.pending_approvals > 0 && (
                <span className="ml-2 bg-red-500 text-white text-xs px-2 py-1 rounded-full">
                  {stats.pending_approvals}
                </span>
              )}
            </Button>
            <Button
              onClick={() => window.location.href = '/admin/users'}
              data-testid="manage-users-btn"
              className="btn-secondary"
            >
              Manage Users
            </Button>
            <Button onClick={() => window.location.href = '/admin/bookings'} data-testid="manage-bookings-btn" className="btn-secondary">Booking records</Button>
            <Button onClick={() => window.location.href = '/admin/account-deletion'} data-testid="manage-deletion-requests-btn" className="btn-secondary">Account deletion requests</Button>
            <Button
              onClick={() => window.location.href = '/admin/categories'}
              data-testid="manage-categories-btn"
              className="btn-secondary"
            >
              Manage Categories
            </Button>
          </div>
        </div>
        <AdminAddService/>
        <CouponAdmin/>
        <WorkspaceCredit/>
      </div>
    </div>
  );
};

export const AdminProviders = () => {
  const [providers, setProviders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError,setLoadError]=useState('');
  const [updating,setUpdating]=useState(false);
  const [refreshing,setRefreshing]=useState(false);
  const submitting=useRef(false),fetching=useRef(false);

  useEffect(() => {
    fetchProviders();
  }, []);

  const fetchProviders = async () => {
    if(fetching.current)return;
    fetching.current=true;setRefreshing(true);setLoadError('');
    try {
      const response = await axios.get(`${API}/admin/providers`);
      if(!Array.isArray(response.data))throw Error('Invalid provider records');
      setProviders(response.data);
    } catch (error) {
      setLoadError('Unable to load provider approvals. Please retry.');
    } finally {
      fetching.current=false;setRefreshing(false);setLoading(false);
    }
  };

  const updateStatus = async (userId, status) => {
    if(submitting.current || fetching.current || loading || loadError) return;
    submitting.current=true;setUpdating(true);
    try {
      await axios.patch(`${API}/admin/providers/${userId}/status`, null, {
        params: { status }
      });
      toast.success('Provider status updated!');
      await fetchProviders();
    } catch (error) {
      toast.error('Unable to update provider status');
    } finally {submitting.current=false;setUpdating(false);}
  };

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">Provider Management</h1>
        <WorkspaceNav role="admin" current="/admin/providers"/>
        <div className="flex justify-between items-center gap-2 mb-3"><p className="text-sm text-slate-400">Review the approval queue and manage existing provider status.</p><Button onClick={fetchProviders} disabled={loading||refreshing||updating} className="btn-secondary" data-testid="provider-approval-refresh">{refreshing?'Refreshing…':'Refresh'}</Button></div>
        {loadError&&<p role="alert" className="text-red-300 mb-4">{loadError} {providers.length>0?'Previously loaded records may be stale; approval actions are disabled.':''} <button className="underline" onClick={fetchProviders} disabled={loading||refreshing||updating}>Retry</button></p>}

        {loading ? (
          <div className="text-center py-20">
            <div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full mx-auto"></div>
          </div>
        ) : loadError&&!providers.length ? null : (
          <ProviderQueue providers={providers} renderProvider={(provider)=>( 
              <div key={provider.user_id} data-testid={`provider-${provider.user_id}`} className="glass-card p-4 md:p-6">
                <div className="flex flex-wrap justify-between items-start gap-3 mb-4">
                  <div>
                    <h3 className="text-xl font-heading font-bold mb-1">{provider.full_name}</h3>
                    <p className="text-slate-400 text-sm break-all">{provider.email}</p>
                    <p className="text-slate-400 text-sm">{provider.phone}</p>
                  </div>
                  <span className={`px-3 py-1 rounded-full text-xs font-medium ${
                    provider.status === 'approved' ? 'bg-green-500/20 text-green-400' :
                    provider.status === 'pending' ? 'bg-yellow-500/20 text-yellow-400' :
                    provider.status === 'rejected' ? 'bg-red-500/20 text-red-400' :
                    'bg-gray-500/20 text-gray-400'
                  }`}>
                    {provider.status || 'Unknown'}
                  </span>
                </div>

                <div className="grid md:grid-cols-3 gap-4 mb-4 text-sm">
                  <div>
                    <p className="text-slate-400">Category</p>
                    <p className="font-medium">{provider.service_category}</p>
                  </div>
                  <div>
                    <p className="text-slate-400">Experience</p>
                    <p className="font-medium">{provider.experience_years} years</p>
                  </div>
                  <div>
                    <p className="text-slate-400">Rating</p>
                    <p className="font-medium">{typeof provider.rating==='number' ? provider.rating.toFixed(1) : 'N/A'}</p>
                  </div>
                </div>

                {provider.description && (
                  <p className="text-slate-300 text-sm mb-4">{provider.description}</p>
                )}

                {provider.status === 'pending' && (
                  <div className="flex gap-3">
                    <Button
                      disabled={updating||refreshing||!!loadError}
                    onClick={() => updateStatus(provider.user_id, 'approved')}
                      data-testid={`approve-${provider.user_id}`}
                      className="btn-primary flex-1"
                    >
                      <Check className="mr-2" size={18} />
                      Approve
                    </Button>
                    <Button
                      disabled={updating||refreshing||!!loadError}
                      onClick={() => updateStatus(provider.user_id, 'rejected')}
                      data-testid={`reject-${provider.user_id}`}
                      className="bg-red-500/20 text-red-400 border border-red-500/30 hover:bg-red-500/30 flex-1 rounded-full"
                    >
                      <X className="mr-2" size={18} />
                      Reject
                    </Button>
                  </div>
                )}

                {provider.status === 'approved' && (
                  <Button
                    disabled={updating||refreshing||!!loadError}
                    onClick={() => updateStatus(provider.user_id, 'blocked')}
                    data-testid={`block-${provider.user_id}`}
                    className="bg-red-500/20 text-red-400 border border-red-500/30 hover:bg-red-500/30 rounded-full"
                  >
                    Block Provider
                  </Button>
                )}

                {provider.status === 'blocked' && (
                  <Button
                    disabled={updating||refreshing||!!loadError}
                    onClick={() => updateStatus(provider.user_id, 'approved')}
                    data-testid={`unblock-${provider.user_id}`}
                    className="btn-primary"
                  >
                    Unblock Provider
                  </Button>
                )}
              </div>
            )}/>
        )}
        <WorkspaceCredit/>
      </div>
    </div>
  );
};

export const AdminUsers = () => {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchUsers();
  }, []);

  const fetchUsers = async () => {
    try {
      const response = await axios.get(`${API}/admin/users`);
      setUsers(response.data);
    } catch (error) {
      console.error('Failed to fetch users:', error);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen py-8 pb-24 md:pb-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">User Management</h1>
        <WorkspaceNav role="admin" current="/admin/users"/>

        {loading ? (
          <div className="text-center py-20">
            <div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full mx-auto"></div>
          </div>
        ) : (
          <div className="glass-card p-6">
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-slate-800">
                    <th className="text-left py-3 text-slate-400 font-medium">Name</th>
                    <th className="text-left py-3 text-slate-400 font-medium">Email</th>
                    <th className="text-left py-3 text-slate-400 font-medium">Phone</th>
                    <th className="text-left py-3 text-slate-400 font-medium">Role</th>
                    <th className="text-left py-3 text-slate-400 font-medium">Credits</th>
                    <th className="text-left py-3 text-slate-400 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((user) => (
                    <tr key={user.email} data-testid={`user-${user.email}`} className="border-b border-slate-800/50">
                      <td className="py-3">{user.full_name}</td>
                      <td className="py-3 text-slate-400">{user.email}</td>
                      <td className="py-3 text-slate-400">{user.phone}</td>
                      <td className="py-3">
                        <span className={`px-2 py-1 rounded-full text-xs font-medium ${
                          user.role === 'admin' ? 'bg-violet-500/20 text-violet-400' :
                          user.role === 'provider' ? 'bg-cyan-500/20 text-cyan-400' :
                          'bg-blue-500/20 text-blue-400'
                        }`}>
                          {user.role}
                        </span>
                      </td>
                      <td className="py-3">{user.credits || 0}</td>
                      <td className="py-3">
                        <span className={`px-2 py-1 rounded-full text-xs font-medium ${
                          user.is_active ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'
                        }`}>
                          {user.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export const AdminBookings = () => {
  const [bookings,setBookings]=useState([]);
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  const [refreshing,setRefreshing]=useState(false);
  const mounted=useRef(false),inFlight=useRef(null),assignmentLocks=useRef(new Set());
  const [busyAssignmentIds,setBusyAssignmentIds]=useState(()=>new Set());
  const refresh=useCallback(async()=>{
    if(inFlight.current)return inFlight.current;
    if(!mounted.current)return;
    setRefreshing(true);
    const task=(async()=>{
      try {
        const rows=(await axios.get(`${API}/admin/bookings`)).data;
        if(!Array.isArray(rows))throw Error('Invalid records');
        if(mounted.current){setBookings(rows);setError('');}
      }catch{if(mounted.current)setError('Unable to load booking records.');}
    })();
    inFlight.current=task;
    try{await task;}
    finally{if(inFlight.current===task){inFlight.current=null;if(mounted.current){setLoading(false);setRefreshing(false);}}}
  },[]);
  const refreshAfterAssignment=useCallback(async()=>{
    // Wait for any earlier poll, then obtain a fresh snapshot after success/conflict.
    if(inFlight.current)await inFlight.current;
    if(mounted.current)await refresh();
  },[refresh]);
  const performAssignment=useCallback(async(id,body)=>{
    if(assignmentLocks.current.has(id))throw Error('Assignment already in progress');
    assignmentLocks.current.add(id);if(mounted.current)setBusyAssignmentIds(new Set(assignmentLocks.current));
    try{return (await axios.patch(`${API}/admin/bookings/${encodeURIComponent(id)}/assignment`,body)).data;}
    finally{assignmentLocks.current.delete(id);if(mounted.current)setBusyAssignmentIds(new Set(assignmentLocks.current));}
  },[]);
  useEffect(()=>{mounted.current=true;refresh();const timer=setInterval(refresh,15000);return()=>{mounted.current=false;clearInterval(timer);};},[refresh]);
  return <main className="min-h-screen py-8 pb-24 max-w-7xl mx-auto px-4">
    <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">Booking & payment records</h1>
    <WorkspaceNav role="admin" current="/admin/bookings"/>
    <div className="flex flex-wrap gap-2 justify-between items-center mb-4"><p className="text-sm text-slate-400">Digital payment records are read-only. Cash reconciliation records matching statements, not verified payment. Only eligible unpaid booking enquiries with customer consent can be assigned to another partner. Payment states are recorded values, not proof of bank settlement or payout.</p><Button onClick={refresh} disabled={refreshing} data-testid="admin-booking-refresh" className="btn-secondary">{refreshing?'Refreshing…':'Refresh'}</Button></div>
    {error&&<p role="alert" className="text-red-300 mb-4">{error} {bookings.length?'Displayed records may be stale. ':''}<button className="underline" onClick={refresh}>Retry</button></p>}
    {loading?<p role="status">Loading bookings…</p>:error&&!bookings.length?null:<BookingQueue bookings={bookings} renderBooking={b=><article className="glass-card p-4 md:p-5 space-y-3" data-testid="admin-booking-record" key={b.id}>
      <div className="flex flex-wrap justify-between gap-2 items-start"><div className="min-w-0"><h2 className="font-semibold break-words">{b.service_title || 'Unnamed service'}</h2><p className="text-xs text-slate-400 break-all">Reference: {b.tracking_reference || b.id}</p></div><span className="rounded-full bg-violet-950 border border-violet-800 text-xs px-3 py-1">{dispatchStateLabel(b)||bookingStatusLabel(b.status)}</span></div>
      <div className="grid sm:grid-cols-2 gap-2 text-sm"><p className="text-slate-300 break-words">Customer: {b.customer_name || 'Not available'}</p><p className="text-slate-300 break-words">Provider: {bookingProviderLabel(b)}</p><p className="text-slate-300" data-testid="admin-booking-slot">Requested slot: {scheduleLabel(b.scheduled_date)}</p><p className="text-slate-300">{servicePriceLabel(b.price)}</p></div>
      <p className="text-sm text-slate-300" data-testid="admin-booking-address"><strong>Service address:</strong> <span className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{typeof b.service_address==='string'&&b.service_address.trim()?b.service_address:'Not provided'}</span></p>
      <p className="text-sm text-amber-200" data-testid="admin-booking-payment">Payment: {paymentLabel(b)}</p>
      <CommissionBreakdown booking={b} stale={!!error}/>
      <CashBookingRecord booking={b} role="admin" refresh={refreshAfterAssignment} disabled={!!error||refreshing||busyAssignmentIds.has(b.id)}/>
      {b.partner_assigned_by_admin===true&&<p className="text-xs text-violet-300 font-medium">Assigned by Endless Path</p>}
      {canAssignPartner(b)&&<PartnerAssignmentControl key={`${b.id}:${b.provider_id}:${b.assignment_version}`} booking={b} disabled={!!error||refreshing} mutationBusy={busyAssignmentIds.has(b.id)} performAssignment={performAssignment} refreshRecords={refreshAfterAssignment}/>}
    </article>}/>}
    <WorkspaceCredit/>
  </main>;
};

export const AdminCategories = () => {
  const [categories,setCategories]=useState([]);
  const [name,setName]=useState('');
  const [description,setDescription]=useState('');
  const [busy,setBusy]=useState(false);
  const [presetConfirm,setPresetConfirm]=useState(false);
  const [presetResult,setPresetResult]=useState(null);
  const load=async()=>{try{setCategories((await axios.get(`${API}/categories`)).data);}catch{toast.error('Unable to load categories');}};
  useEffect(()=>{load();},[]);
  const create=async e=>{e.preventDefault();setBusy(true);
    try {await axios.post(`${API}/categories`,{name,description});setName('');setDescription('');await load();toast.success('Category added');}
    catch{toast.error('Unable to create category');}finally{setBusy(false);}
  };
  const installPreset=async()=>{
    if(busy||!presetConfirm)return;
    setBusy(true);setPresetResult(null);
    try {const {data}=await axios.post(`${API}/admin/categories/home-service-preset`);setPresetResult(data);setPresetConfirm(false);await load();toast.success('Home-service categories reviewed and added');}
    catch{toast.error('Unable to finish adding the preset. Retry safely.');}finally{setBusy(false);}
  };
  return <main className="min-h-screen py-8 pb-24 max-w-5xl mx-auto px-4">
    <h1 className="text-3xl md:text-4xl font-heading font-bold gradient-text mb-4">Manage Categories</h1>
    <WorkspaceNav role="admin" current="/admin/categories"/>
    <section className="glass-card p-5 space-y-3 mb-5">
      <h2 className="font-bold">Home-service catalogue</h2><p>Expand the catalogue with cleaning, appliance repair, home maintenance, grooming and other categories. This only adds missing category labels—not providers, listings or prices. Existing categories remain unchanged.</p>
      <label className="flex items-start gap-2"><input data-testid="category-preset-confirm" type="checkbox" checked={presetConfirm} disabled={busy} onChange={e=>setPresetConfirm(e.target.checked)} /> Add the missing category labels</label>
      <Button type="button" data-testid="category-preset-install" disabled={busy||!presetConfirm} onClick={installPreset}>Add home-service categories</Button>
      {presetResult&&<p role="status" data-testid="category-preset-result">{presetResult.added} added; {presetResult.existing} already present.</p>}
    </section>
    <form onSubmit={create} className="glass-card p-5 space-y-3 mb-5">
      <label className="block">Category name<input required value={name} onChange={e=>setName(e.target.value)} className="block w-full bg-slate-950 border border-slate-700 p-2 rounded" /></label>
      <label className="block">Description<textarea required value={description} onChange={e=>setDescription(e.target.value)} className="block w-full bg-slate-950 border border-slate-700 p-2 rounded" /></label>
      <Button disabled={busy} type="submit">Add Category</Button>
    </form>
    <div className="space-y-3">{categories.map(c=><article className="glass-card p-5" key={c.id}><h2 className="font-bold">{c.name}</h2><p>{c.description}</p><p>{c.service_count===0?"No published listings":`${c.service_count} published listing(s)`}</p>{Array.isArray(c.sub_services)&&c.sub_services.length>0&&<p className="text-slate-400 text-xs">Possible service types: {c.sub_services.join(" · ")}</p>}</article>)}</div>
  </main>;
};
