import React, { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, Search, MapPin, Wrench, Home, Printer, Truck, Utensils, Building, HardHat, BookOpen, Tractor, Recycle, Smartphone, AlertCircle, Grid3X3, CalendarDays, ClipboardList, Mail, Phone, Instagram, Bubbles, Snowflake, Plug, Droplets, Zap, Hammer, Bug, PaintRoller, Sprout, Shirt, Scissors, Heart, Car, Shield, Sun } from 'lucide-react';
import axios from 'axios';
import { API,useAuth } from '../context/AuthContext';
import { catalogueUrl, SEARCH_LIMIT } from '../lib/catalogue';
import './marketplace.css';
import { categoryAvailability } from '../lib/categoryAvailability';

const categoryIcons = {
  'alert-circle': AlertCircle, wrench: Wrench, home: Home, printer: Printer,
  truck: Truck, utensils: Utensils, building: Building, 'hard-hat': HardHat,
  book: BookOpen, tractor: Tractor, recycle: Recycle, grid: Smartphone,
  bubbles:Bubbles,snowflake:Snowflake,plug:Plug,droplets:Droplets,zap:Zap,hammer:Hammer,bug:Bug,
  'paint-roller':PaintRoller,sprout:Sprout,shirt:Shirt,scissors:Scissors,heart:Heart,car:Car,shield:Shield,sun:Sun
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
  const {user,loading:authLoading,qaLoginOnly}=useAuth();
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
            <h1>Make your home feel like home.</h1>
            <p>Book cleaning, AC care, repairs and everyday home services. Choose a service, compare listed prices and request a convenient appointment.</p>
            <form className="market-search market-hero-search" role="search" onSubmit={e => { e.preventDefault(); navigate(catalogueUrl({ search })); }}>
              <Search size={21} aria-hidden="true" />
              <label className="sr-only" htmlFor="home-service-search">Search local services</label>
              <input type="search" id="home-service-search" data-testid="home-service-search" placeholder="Try a service or repair" value={search} maxLength={SEARCH_LIMIT} onChange={e => setSearch(e.target.value)} />
              <button className="market-button market-button-primary" type="submit">Search</button>
            </form>
            <div className="market-hero-links">
              <Link to="/services" data-testid="hero-browse-services-btn" className="market-text-link">Browse all services <ArrowRight size={16} /></Link>
              {!qaLoginOnly&&<Link to="/register" data-testid="hero-become-provider-btn" className="market-text-link">Become a provider <ArrowRight size={16} /></Link>}
            </div>
          </div>
          <div className="market-hero-art market-hero-clean" aria-hidden="true">
            <img src="/brand/home-cleaning-illustration.svg" alt="" />
          </div>
        </section>

        <section className="market-section" aria-labelledby="categories-heading">
          <div className="market-section-heading">
            <div><h2 id="categories-heading">What do you need today?</h2><p>Choose a category to see the available listings.</p></div>
            <Link to="/services" data-testid="view-all-services-btn" className="market-text-link">View all <ArrowRight size={16} /></Link>
          </div>
          {state === 'loading' ? <p role="status" className="market-status">Loading categories…</p> : state === 'error' ? <div role="alert" className="market-status"><p>Unable to load service categories.</p><button className="market-button market-button-outline" onClick={() => setAttempt(n => n + 1)}>Try again</button></div> : categories.length === 0 ? <div className="market-status"><p>No categories are listed yet.</p><Link className="market-text-link" to="/services">Browse the catalogue <ArrowRight size={16}/></Link></div> :
            <div className="market-category-grid">
              {categories.map(category => <Link key={category.id} to={catalogueUrl({category:category.id})} data-testid={`category-${category.name.toLowerCase().replace(/\s+/g, '-')}`} className="market-category-card">
                <span className="market-category-icon"><CategoryIcon name={category.icon}/></span>
                <span className="market-category-name">{category.name}</span>
                <span className="market-category-description" data-testid="category-availability">{categoryAvailability(category)}</span>
                {category.description && <span className="market-category-description">{category.description}</span>}
              </Link>)}
            </div>}
        </section>

        <section className="market-section market-steps-section" aria-labelledby="steps-heading">
          <p className="market-eyebrow">How it works</p><h2 id="steps-heading">From search to service</h2>
          <div className="market-steps-grid">{steps.map(({Icon,title,description},idx) => <div className="market-step" key={title}><div className="market-step-icon"><Icon size={21} strokeWidth={1.7} aria-hidden="true" /></div><div><p className="market-step-number">Step {idx+1}</p><h3>{title}</h3><p>{description}</p></div></div>)}</div>
        </section>
        <section className="market-cta"><div><h2>Ready to get started?</h2><p>Find a service and manage each booking in your account.</p></div><div className="market-cta-links">{!qaLoginOnly&&<Link to="/register" data-testid="cta-register-btn" className="market-button market-button-primary">Create account</Link>}<Link to="/services" data-testid="cta-services-btn" className="market-button market-button-outline">Explore services</Link></div></section>
      </div>
    </main>
  );
};

export const AboutPage = () => <main className="market-page"><div className="market-container market-about"><p className="market-eyebrow">About the platform</p><h1>About Endless Path</h1><p className="market-about-intro">Endless Path connects people looking for local services with providers in Vijayawada. Discover listings, compare published service details and request a booking.</p><section className="market-section"><h2>How it works</h2><div className="market-steps-grid">{steps.map(({Icon,title,description},idx) => <div className="market-step" key={title}><div className="market-step-icon"><Icon aria-hidden="true" size={21}/></div><div><p className="market-step-number">Step {idx+1}</p><h3>{title}</h3><p>{description}</p></div></div>)}</div></section><p>Booking availability, prices and service details are shown in the catalogue. Payment options are subject to the current checkout configuration.</p><Link to="/services" className="market-button market-button-primary">Explore services <ArrowRight size={16} /></Link><section className="market-section" aria-labelledby="about-support-title"><h2 id="about-support-title">Contact and support</h2><p>Contact Endless Path for account or booking questions.</p><div className="ep-about-support"><a href="mailto:endlesspath56@gmail.com"><Mail size={16}/> endlesspath56@gmail.com</a><a href="tel:+919182298869"><Phone size={16}/> +91 91822 98869</a><a href="https://instagram.com/endlesspath._" target="_blank" rel="noopener noreferrer"><Instagram size={16}/> @endlesspath._</a></div></section></div></main>;
