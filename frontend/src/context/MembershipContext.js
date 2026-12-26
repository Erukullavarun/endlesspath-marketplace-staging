import React,{createContext,useCallback,useContext,useEffect,useRef,useState} from 'react';
import axios from 'axios';
import {API,useAuth} from './AuthContext';

const MembershipContext=createContext(null);
const names={basic:'Basic',advance:'Advance',elite:'Elite'};
const origins=['cashfree_sandbox','fictional_qa_fixture'];
// Verify display contract only. The server remains the sole entitlement authority.
export function validatedMembership(data,now=Date.now()){
  if(!data||!Array.isArray(data.plans)||!data.plans.length||!Object.prototype.hasOwnProperty.call(data,'active'))return null;
  const basic=data.plans.find(p=>p?.plan_type==='basic');
  const advance=data.plans.find(p=>p?.plan_type==='advance');
  const elite=data.plans.find(p=>p?.plan_type==='elite');
  if(data.plans.length!==3||basic?.name!==names.basic||basic.amount_paise!==0||basic.duration_months!==null||
     advance?.name!==names.advance||advance.amount_paise!==29900||advance.duration_months!==6||
     elite?.name!==names.elite||elite.amount_paise!==59900||elite.duration_months!==6)return null;
  if(data.current_plan==='basic'&&data.active===null)return data;
  const a=data.active;
  if(!a||!['advance','elite'].includes(a.plan_type)||a.plan_type!==data.current_plan||!origins.includes(a.origin))return null;
  const start=Date.parse(a.start_date),end=Date.parse(a.end_date);
  if(!(Number.isFinite(start)&&Number.isFinite(end)&&start<=now&&now<end))return null;
  return data;
}
function useServerMembership(user,enabled=true){
  const owner=enabled&&user?.role==='customer'&&typeof user.id==='string'&&user.id?user.id:null;
  const [state,setState]=useState({owner:null,data:null,error:false});
  const generation=useRef(0),inflight=useRef(null),currentOwner=useRef(owner);
  currentOwner.current=owner;
  const refresh=useCallback(async()=>{
    if(!owner||currentOwner.current!==owner)return;
    if(inflight.current?.owner===owner)return inflight.current.promise;
    const key=++generation.current;
    const promise=(async()=>{
      try{
        const response=await axios.get(API+'/memberships');
        const data=validatedMembership(response.data);
        if(!data)throw new Error('Invalid membership response');
        if(generation.current===key&&currentOwner.current===owner)setState({owner,data,error:false});
      }catch{
        if(generation.current===key&&currentOwner.current===owner)setState({owner,data:null,error:true});
      }
      finally{if(inflight.current?.key===key)inflight.current=null;}
    })();
    inflight.current={owner,key,promise};
    return promise;
  },[owner]);
  useEffect(()=>{
    const invalidate=()=>{generation.current++;if(inflight.current?.owner===owner)inflight.current=null;};
    invalidate();
    setState({owner,data:null,error:false});
    if(!owner)return;
    void refresh();
    const visible=()=>{if(document.visibilityState!=='hidden')void refresh();};
    const timer=setInterval(visible,30000);
    document.addEventListener('visibilitychange',visible);
    return()=>{invalidate();clearInterval(timer);document.removeEventListener('visibilitychange',visible);};
  },[owner,refresh]);
  // An entitlement cannot remain visually active past its declared expiry.
  useEffect(()=>{
    if(!owner||state.owner!==owner||!state.data?.active)return;
    const wait=Date.parse(state.data.active.end_date)-Date.now();
    if(!Number.isFinite(wait))return;
    const timer=setTimeout(()=>{if(Date.now()>=Date.parse(state.data.active.end_date))setState(s=>s.owner===owner?{owner,data:null,error:false}:s);void refresh();},Math.max(0,Math.min(wait,2147483647)));
    return()=>clearTimeout(timer);
  },[owner,state.owner,state.data,refresh]);
  const data=state.owner===owner&&owner?validatedMembership(state.data):null;
  return {membership:data,membershipError:!!owner&&state.owner===owner&&(state.error||!!state.data&&!data),refresh};
}
export function MembershipProvider({children}){
  const {user}=useAuth();
  const snapshot=useServerMembership(user);
  return <MembershipContext.Provider value={snapshot}>{children}</MembershipContext.Provider>
}
export function useMembership(){
  const shared=useContext(MembershipContext);
  const {user}=useAuth();
  // Allows isolated dashboard tests and standalone consumers without a parent provider.
  const standalone=useServerMembership(user,!shared);
  return shared||standalone;
}
