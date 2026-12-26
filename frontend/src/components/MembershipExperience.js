import React,{useEffect,useState} from 'react';
import {Link,useLocation,useNavigate} from 'react-router-dom';
import {Crown,ShieldCheck,Leaf,X,ArrowRight} from 'lucide-react';
import {useAuth} from '../context/AuthContext';
import {useMembership} from '../context/MembershipContext';
import './membership-experience.css';

const plansStyle={
  basic:{icon:Leaf,name:'Basic',detail:'Book and pay normally'},
  advance:{icon:ShieldCheck,name:'Advance',detail:'Six-month membership'},
  elite:{icon:Crown,name:'Elite',detail:'Six-service reward eligibility'}
};
const shownInMemory=new Set();
function shown(key){
  if(shownInMemory.has(key))return true;
  try{return sessionStorage.getItem(key)==='shown';}catch{return false;}
}
function remember(key){
  shownInMemory.add(key);
  try{sessionStorage.setItem(key,'shown');}catch{}
}
const launchRoutes=new Set(['/','/customer/dashboard']);
export function MembershipBadge(){
  const {user}=useAuth(),{membership}=useMembership();
  const active=membership?.active;
  if(user?.role!=='customer'||!active||!plansStyle[active.plan_type]||active.plan_type==='basic')return null;
  const item=plansStyle[active.plan_type],Icon=item.icon;
  const note=active.origin==='cashfree_sandbox'?'Test membership':'QA fixture';
  return <Link to="/customer/dashboard#membership-plans" className={'ep-member-badge ep-member-'+active.plan_type}
    data-testid="active-membership-badge" data-plan={active.plan_type} aria-label={item.name+' — '+note+', view membership'} title={item.name+' · '+note}>
    <Icon size={18} aria-hidden="true"/><span>{item.name}<small>{note}</small></span>
  </Link>;
}
export function MembershipExperience(){
  const {user}=useAuth(),{membership}=useMembership();
  const location=useLocation(),navigate=useNavigate();
  const [openFor,setOpenFor]=useState(null);
  const key=user?.role==='customer'&&user.id?'ep-membership-intro-v1:'+user.id:null;
  const eligible=!!key&&membership?.current_plan==='basic'&&membership.active===null;
  useEffect(()=>{if(location.pathname==='/customer/dashboard'&&location.hash==='#membership-plans')document.getElementById('membership-plans')?.scrollIntoView?.({block:'start'});},[location.pathname,location.hash]);
  const open=eligible&&openFor===key&&launchRoutes.has(location.pathname)&&location.hash!=='#membership-plans';
  useEffect(()=>{
    if(!eligible||!launchRoutes.has(location.pathname)||location.hash==='#membership-plans'||shown(key))return;
    remember(key);setOpenFor(key);
  },[eligible,key,location.pathname,location.hash]);
  useEffect(()=>{if(!eligible||!launchRoutes.has(location.pathname)||location.hash==='#membership-plans')setOpenFor(null);},[eligible,location.pathname,location.hash]);
  useEffect(()=>{
    if(!open)return;
    const close=event=>{if(event.key==='Escape')setOpenFor(null);};
    window.addEventListener('keydown',close);return()=>window.removeEventListener('keydown',close);
  },[open]);
  if(!open)return null;
  const quit=()=>setOpenFor(null);
  const compare=()=>{quit();navigate('/customer/dashboard#membership-plans');};
  return <aside className="ep-member-intro" aria-label="Explore membership plans" data-testid="membership-intro">
    <div className="ep-member-intro-head">
      <p className="ep-member-kicker"><Crown aria-hidden="true" size={16}/> Endless Path membership</p>
      <button type="button" aria-label="Dismiss membership introduction" className="ep-member-close" onClick={quit} data-testid="membership-dismiss"><X size={20}/></button>
      <h2>More ways to make life easier.</h2>
      <p>Stay with Basic or compare memberships. No paid plan is required to book a service.</p>
    </div>
    <div className="ep-member-options">
      {['basic','advance','elite'].map(type=>{const p=membership.plans.find(x=>x.plan_type===type),style=plansStyle[type],Icon=style.icon;return <div className={'ep-member-option ep-member-'+type} key={type} data-testid={'membership-intro-'+type}>
        <Icon aria-hidden="true" size={21}/><div><strong>{p.name}</strong><small>{style.detail}</small></div><div className="ep-member-price"><strong>{p.amount_paise===0?'Free':'₹'+p.amount_paise/100}</strong><small>{p.duration_months===6?'6 months':'No fee'}</small></div>
      </div>;})}
    </div>
    <div className="ep-member-intro-foot">
      <button type="button" className="ep-member-compare" onClick={compare} data-testid="membership-compare">Compare plans <ArrowRight size={18} aria-hidden="true"/></button>
      <button type="button" className="ep-member-later" onClick={quit} data-testid="membership-continue-basic">Continue free</button>
      <p>One-time paid plans · No automatic renewal. {membership.sandbox_checkout_enabled===true?'Test checkout only.':'Paid checkout is not currently available.'}</p>
    </div>
  </aside>;
}
