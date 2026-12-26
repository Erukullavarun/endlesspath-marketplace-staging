import React, { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, Search, MapPin, Wrench, Home, Printer, Truck, Utensils, Building, HardHat, BookOpen, Tractor, Recycle, Smartphone, AlertCircle, Grid3X3, CalendarDays, ClipboardList, Mail, Phone, Instagram } from 'lucide-react';
import axios from 'axios';
import { API,useAuth } from '../context/AuthContext';
import { catalogueUrl, SEARCH_LIMIT } from '../lib/catalogue';
import './marketplace.css';

const categoryIcons = {
  'alert-circle': AlertCircle, wrench: Wrench, home: Home, printer: Printer,
  truck: Truck, utensils: Utensils, building: Building, 'hard-hat': HardHat,
  book: BookOpen, tractor: Tractor, recycle: Recycle, grid: Smartphone
};
const CategoryIcon = ({ name }) => {
  const Icon = categoryIcons[name] || Grid3X3;
  return <Icon size={25} strokeWidth={1.7} aria-hidden="true" />;
};
const steps = [
  { Icon: Search, title: 'Find a service', description: 'Search the catalogue or choose a category.' },
  { Icon: CalendarDays, title: 'Choose a time', description: 'Review the listed price and request a booking.' },
  { Icon: ClipboardList, title: 'Track your request', description: 'See progress and updates in My Bookings.' }
];

export const HomePage = () => {
  const navigate = useNavigate();
  const {user,loading:authLoading}=useAuth();
  const userId=user?.id;
  const [categories, setCategories] = useState([]);
  const [search, setSearch] = useState('');
  const [state, setState] = useState('loading');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState('loading');setCategories([]);
    if(authLoading)return()=>controller.abort();
    axios.get(`${API}/categories`, { signal: controller.signal }).then(response => {
      if (!controller.signal.aborted) {
        setCategories(Array.isArray(response.data) ? response.data : []);
        setState('ready');
      }
    }).catch(() => { if (!controller.signal.aborted) setState('error'); });
    return () => controller.abort();
  }, [attempt,authLoading,userId]);
  return (
    <main className="market-page market-home">
      <div className="market-container">
        <section className="market-hero">
          <div className="market-hero-content">
            <div className="market-location"><MapPin size={17} aria-hidden="true" /> Vijayawada, Andhra Pradesh</div>
            <h1>What can we help you with today?</h1>
            <p>Discover local services, compare details and request an appointment in one place.</p>
            <form className="market-search market-hero-search" role="search" onSubmit={e => { e.preventDefault(); navigate(catalogueUrl({ search })); }}>
              <Search size={21} aria-hidden="true" />
              <label className="sr-only" htmlFor="home-service-search">Search local services</label>
              <input type="search" id="home-service-search" data-testid="home-service-search" placeholder="Try a service or repair" value={search} maxLength={SEARCH_LIMIT} onChange={e => setSearch(e.target.value)} />
              <button className="market-button market-button-primary" type="submit">Search</button>
            </form>
            <div className="market-hero-links">
              <Link to="/services" data-testid="hero-browse-services-btn" className="market-text-link">Browse all services <ArrowRight size={16} /></Link>
              <Link to="/register" data-testid="hero-become-provider-btn" className="market-text-link">Become a provider <ArrowRight size={16} /></Link>
            </div>
          </div>
          <div className="market-hero-art" aria-hidden="true">
            <div className="market-art-ring market-art-ring-one"/><div className="market-art-ring market-art-ring-two"/>
            <div className="market-art-tile market-art-tile-one"><Wrench size={42} strokeWidth={1.5}/></div>
            <div className="market-art-tile market-art-tile-two"><CalendarDays size={52} strokeWidth={1.5}/></div>
            <div className="market-art-tile market-art-tile-three"><Home size={40} strokeWidth={1.5}/></div>
          </div>
        </section>

        <section className="market-section" aria-labelledby="categories-heading">
          <div className="market-section-heading">
            <div><p className="market-eyebrow">Explore</p><h2 id="categories-heading">Service categories</h2><p>Choose a category to see the available listings.</p></div>
            <Link to="/services" data-testid="view-all-services-btn" className="market-text-link">View all <ArrowRight size={16} /></Link>
          </div>
          {state === 'loading' ? <p role="status" className="market-status">Loading categories…</p> : state === 'error' ? <div role="alert" className="market-status"><p>Unable to load service categories.</p><button className="market-button market-button-outline" onClick={() => setAttempt(n => n + 1)}>Try again</button></div> : categories.length === 0 ? <div className="market-status"><p>No categories are listed yet.</p><Link className="market-text-link" to="/services">Browse the catalogue <ArrowRight size={16}/></Link></div> :
            <div className="market-category-grid">
              {categories.map(category => <Link key={category.id} to={catalogueUrl({category:category.id})} data-testid={`category-${category.name.toLowerCase().replace(/\s+/g, '-')}`} className="market-category-card">
                <span className="market-category-icon"><CategoryIcon name={category.icon}/></span>
                <span className="market-category-name">{category.name}</span>
                {category.description && <span className="market-category-description">{category.description}</span>}
              </Link>)}
            </div>}
        </section>

        <section className="market-section market-steps-section" aria-labelledby="steps-heading">
          <p className="market-eyebrow">How it works</p><h2 id="steps-heading">From search to service</h2>
          <div className="market-steps-grid">{steps.map(({Icon,title,description},idx) => <div className="market-step" key={title}><div className="market-step-icon"><Icon size={21} strokeWidth={1.7} aria-hidden="true" /></div><div><p className="market-step-number">Step {idx+1}</p><h3>{title}</h3><p>{description}</p></div></div>)}</div>
        </section>
        <section className="market-cta"><div><h2>Ready to get started?</h2><p>Sign in or register to request services and manage your bookings.</p></div><div className="market-cta-links"><Link to="/register" data-testid="cta-register-btn" className="market-button market-button-primary">Create account</Link><Link to="/services" data-testid="cta-services-btn" className="market-button market-button-outline">Explore services</Link></div></section>
        <MarketFooter />
      </div>
    </main>
  );
};

const MarketFooter = () => <footer className="market-footer"><div><strong>Endless Path</strong><p>Local service discovery and booking requests.</p><small className="market-dev-credit">Powered by Brandova Solutions</small><a className="market-template-credit" href="https://app.emergent.sh/" target="_blank" rel="noopener noreferrer">Made with Emergent</a></div><div><strong>Explore</strong><Link to="/services">Services</Link><Link to="/about">About</Link><Link to="/login">Login</Link><Link to="/privacy" data-testid="footer-privacy">Privacy policy draft</Link><Link to="/account-deletion" data-testid="footer-account-deletion">Request account deletion</Link></div><div><strong>Contact</strong><a href="mailto:endlesspath56@gmail.com"><Mail size={15}/> endlesspath56@gmail.com</a><a href="tel:+919182298869"><Phone size={15}/> +91 91822 98869</a><a href="https://instagram.com/endlesspath._" target="_blank" rel="noopener noreferrer"><Instagram size={15}/> @endlesspath._</a></div></footer>;

export const AboutPage = () => <main className="market-page"><div className="market-container market-about"><p className="market-eyebrow">About the platform</p><h1>About Endless Path</h1><p className="market-about-intro">Endless Path connects people looking for local services with providers in Vijayawada. Discover listings, compare published service details and request a booking.</p><section className="market-section"><h2>How it works</h2><div className="market-steps-grid">{steps.map(({Icon,title,description},idx) => <div className="market-step" key={title}><div className="market-step-icon"><Icon aria-hidden="true" size={21}/></div><div><p className="market-step-number">Step {idx+1}</p><h3>{title}</h3><p>{description}</p></div></div>)}</div></section><p>Booking availability, prices and service details are shown in the catalogue. Payment options are subject to the current checkout configuration.</p><Link to="/services" className="market-button market-button-primary">Explore services <ArrowRight size={16} /></Link><MarketFooter/></div></main>;
