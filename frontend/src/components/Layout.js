import React, { useEffect, useState } from 'react';
import BookingNotifications from './BookingNotifications';
import { MembershipBadge } from './MembershipExperience';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Home, Search, User, Bell, Menu, LogOut, ChevronDown } from 'lucide-react';

const useMarketRoute = () => ['/', '/about', '/services'].includes(useLocation().pathname);

export const MobileNav = () => {
  const { user } = useAuth();
  const isMarket = useMarketRoute();
  const { pathname } = useLocation();

  const getNavItems = () => {
    if (!user) {
      return [
        { icon: Home, label: 'Home', path: '/' },
        { icon: Search, label: 'Services', path: '/services' },
        { icon: User, label: 'Login', path: '/login' },
      ];
    }

    if (user.role === 'customer') {
      return [
        { icon: Home, label: 'Home', path: '/' },
        { icon: Search, label: 'Services', path: '/services' },
        { icon: Bell, label: 'Bookings', path: '/customer/bookings' },
        { icon: User, label: 'Profile', path: '/customer/dashboard' },
      ];
    }

    if (user.role === 'provider') {
      return [
        { icon: Home, label: 'Home', path: '/' },
        { icon: Menu, label: 'Services', path: '/provider/services' },
        { icon: Bell, label: 'Requests', path: '/provider/bookings' },
        { icon: User, label: 'Dashboard', path: '/provider/dashboard' },
      ];
    }

    if (user.role === 'admin') {
      return [
        { icon: Home, label: 'Dashboard', path: '/admin/dashboard' },
        { icon: User, label: 'Users', path: '/admin/users' },
        { icon: Menu, label: 'Providers', path: '/admin/providers' },
        { icon: Menu, label: 'Bookings', path: '/admin/bookings' },
      ];
    }

    return [];
  };

  const navItems = getNavItems();

  return (
    <nav aria-label="Mobile navigation" className={`${isMarket ? 'market-mobile-nav' : 'bg-slate-900/90 border-slate-800'} lg:hidden fixed bottom-0 left-0 right-0 backdrop-blur-lg border-t p-4 flex justify-around items-center z-50`}>
      {navItems.map((item) => (
        <Link
          key={item.path}
          to={item.path}
          data-testid={`mobile-nav-${item.label.toLowerCase()}`}
          aria-current={pathname === item.path ? 'page' : undefined}
          className="flex flex-col items-center gap-1 text-slate-400 hover:text-violet-400 transition-colors"
        >
          <item.icon size={20} />
          <span className="text-xs">{item.label}</span>
        </Link>
      ))}
    </nav>
  );
};

export const Navbar = () => {
  const { user, logout, publicMobileAvailable } = useAuth();
  const isMarket = useMarketRoute();
  const [accountOpen, setAccountOpen] = useState(false);
  const { pathname } = useLocation();
  const navigate=useNavigate();
  useEffect(()=>setAccountOpen(false),[pathname,user?.id]);

  return (
    <header className={`${isMarket ? 'market-navbar' : 'bg-slate-950/80 border-slate-800'} sticky top-0 z-50 backdrop-blur-md border-b`}>
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4">
        <div className="flex justify-between items-center">
          <Link to="/" data-testid="logo-link" className="flex items-center gap-2">
            <img src="/brand/endless-path-wordmark.svg" alt="Endless Path" width="172" height="44" className="max-w-[45vw] h-auto" />
          </Link>

          {user?.role==='customer'&&<MembershipBadge/>}
          {user&&['customer','provider','admin'].includes(user.role)&&<BookingNotifications key={user.role+':'+user.id} role={user.role}/>}
          {!user?<div className="lg:hidden flex flex-col gap-1 text-xs text-right"><Link to="/privacy" data-testid="mobile-privacy-link" className="underline">Privacy</Link><Link to="/account-deletion" data-testid="mobile-account-deletion-link" className="text-xs underline">Account deletion</Link><Link to="/about" data-testid="mobile-support-link" className="underline">Support</Link></div>:<div className="lg:hidden relative shrink-0" data-testid="mobile-account-menu" onKeyDown={event=>{if(event.key==='Escape'){setAccountOpen(false);event.currentTarget.querySelector('button')?.focus();}}}>
            <button type="button" aria-label="Account options" aria-expanded={accountOpen} aria-controls="mobile-account-options" data-testid="mobile-account-toggle" onClick={()=>setAccountOpen(value=>!value)} className={`min-h-[44px] min-w-[44px] flex items-center justify-center gap-1 rounded-lg border ${isMarket?'border-slate-300 text-slate-800 bg-white':'border-slate-700 text-slate-100 bg-slate-900'}`}>
              <User size={20} aria-hidden="true"/><ChevronDown size={14} aria-hidden="true"/>
            </button>
            {accountOpen&&<div id="mobile-account-options" className="absolute right-0 top-[calc(100%+8px)] w-52 bg-slate-950 border border-slate-700 text-slate-100 rounded-lg shadow-lg p-2 z-[85]">
              <div className="px-2 py-2 mb-1 text-xs text-slate-400 truncate border-b border-slate-700">{user.full_name}</div>
              <Link to="/privacy" data-testid="mobile-privacy-link" onClick={()=>setAccountOpen(false)} className="min-h-[44px] flex items-center px-2 text-sm rounded hover:bg-slate-800 focus:bg-slate-800">Privacy policy</Link>
              <Link to="/about" data-testid="mobile-support-link" onClick={()=>setAccountOpen(false)} className="min-h-[44px] flex items-center px-2 text-sm rounded hover:bg-slate-800 focus:bg-slate-800">About &amp; support</Link>
              <Link to="/account-deletion" data-testid="mobile-account-deletion-link" onClick={()=>setAccountOpen(false)} className="min-h-[44px] flex items-center px-2 text-sm rounded hover:bg-slate-800 focus:bg-slate-800">Account deletion</Link>
              <button type="button" data-testid="mobile-logout-btn" onClick={()=>{setAccountOpen(false);logout();navigate('/login',{replace:true});}} className="min-h-[44px] w-full flex items-center gap-2 px-2 text-sm rounded hover:bg-slate-800 focus:bg-slate-800"><LogOut size={16} aria-hidden="true"/>Sign out</button>
            </div>}
          </div>}
          <nav className="hidden lg:flex items-center gap-4">
            <Link to="/privacy" data-testid="nav-privacy" className="text-slate-300 hover:text-white text-sm underline whitespace-nowrap">Privacy</Link>
            <Link to="/account-deletion" data-testid="nav-account-deletion" className="text-slate-300 hover:text-white text-sm underline whitespace-nowrap">Account deletion</Link>
            {!user ? (
              <>
                <Link to="/" data-testid="nav-home" className="text-slate-300 hover:text-white transition-colors">Home</Link>
                <Link to="/services" data-testid="nav-services" className="text-slate-300 hover:text-white transition-colors">Services</Link>
                <Link to="/about" data-testid="nav-about" className="text-slate-300 hover:text-white transition-colors">About</Link>
                <Link to="/login" data-testid="nav-login" className="btn-secondary">Login</Link>
                {publicMobileAvailable&&<Link to="/register" data-testid="nav-register" className="btn-primary">Register</Link>}
              </>
            ) : (
              <>
                {user.role === 'customer' && (
                  <>
                    <Link to="/about" data-testid="nav-customer-support" className="text-slate-300 hover:text-white transition-colors">Support</Link>
                    <Link to="/services" data-testid="nav-services" className="text-slate-300 hover:text-white transition-colors">Services</Link>
                    <Link to="/customer/bookings" data-testid="nav-bookings" className="text-slate-300 hover:text-white transition-colors">My Bookings</Link>
                    <Link to="/customer/dashboard" data-testid="nav-dashboard" className="text-slate-300 hover:text-white transition-colors">Dashboard</Link>
                  </>
                )}
                {user.role === 'provider' && (
                  <>
                    <Link to="/provider/services" data-testid="nav-my-services" className="text-slate-300 hover:text-white transition-colors">My Services</Link>
                    <Link to="/provider/bookings" data-testid="nav-requests" className="text-slate-300 hover:text-white transition-colors">Requests</Link>
                    <Link to="/provider/dashboard" data-testid="nav-dashboard" className="text-slate-300 hover:text-white transition-colors">Dashboard</Link>
                  </>
                )}
                {user.role === 'admin' && (
                  <>
                    <Link to="/admin/dashboard" data-testid="nav-admin-dashboard" className="text-slate-300 hover:text-white transition-colors">Dashboard</Link>
                    <Link to="/admin/providers" data-testid="nav-admin-providers" className="text-slate-300 hover:text-white transition-colors">Providers</Link>
                    <Link to="/admin/bookings" data-testid="nav-admin-bookings" className="text-slate-300 hover:text-white transition-colors">Bookings</Link>
                    <Link to="/admin/users" data-testid="nav-admin-users" className="text-slate-300 hover:text-white transition-colors">Users</Link>
                  </>
                )}
                <span className="text-slate-400">{user.full_name}</span>
                <button onClick={logout} data-testid="logout-btn" className="btn-secondary">Logout</button>
              </>
            )}
          </nav>
        </div>
      </div>
    </header>
  );
};
