import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import axios from 'axios';
import {getPublicRiskClient} from '../lib/publicRiskClient';
import {riskProof,validChallenge,MOBILE_CONSENT} from '../lib/publicMobile';
import {isPilotActivation,pilotClientRequestId,clearPilotBrowserSeed} from '../lib/phonePilotRetry';

const AuthContext = createContext(null);
const BASE = (process.env.REACT_APP_BACKEND_URL || '').replace(/\/+$/, '');
const API = `${BASE}/api`;

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
};

export const apiErrorMessage = (error, fallback) => {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map(item => item.msg || 'Invalid field').join('; ');
  return fallback;
};

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [qaLoginOnly,setQaLoginOnly]=useState(false);
  const [publicMobileAvailable,setPublicMobileAvailable]=useState(false);
  const publicRisk=useRef(null),publicEpoch=useRef(0);
  const sessionToken = useRef(null);
  const directActivation=useRef(null),directAttempt=useRef(null);
  const [phonePilotDirect,setPhonePilotDirect]=useState(false);
  const logout = useCallback(() => {
    // Foreground GPS controller stops synchronously before credentials are cleared.
    window.dispatchEvent(new Event('endlesspath:logout'));
    publicEpoch.current+=1;
    sessionToken.current = null;
    localStorage.removeItem('token');
    delete axios.defaults.headers.common.Authorization;
    setUser(null);
    setLoading(false);
  }, []);
  const fetchUser = useCallback(async () => {
    const token = sessionToken.current;
    if (!token) return;
    try {
      const response = await axios.get(`${API}/auth/me`, { headers: { Authorization: `Bearer ${token}` } });
      if (sessionToken.current === token) setUser(response.data);
    } catch (error) {
      if (sessionToken.current === token) {
        if ([401, 403, 404].includes(error?.response?.status)) logout();
        else setUser(null);
      }
    } finally {
      if (sessionToken.current === token) setLoading(false);
    }
  }, [logout]);
  useEffect(() => {
    const token = localStorage.getItem('token');
    if (!token) { setLoading(false); return; }
    sessionToken.current = token;
    axios.defaults.headers.common.Authorization = `Bearer ${token}`;
    fetchUser();
  }, [fetchUser]);
  const acceptSession = (data) => {
    const { access_token, user: userData } = data;
    if (!access_token || !userData) throw new Error('Login session is incomplete');
    sessionToken.current = access_token;
    localStorage.setItem('token', access_token);
    axios.defaults.headers.common.Authorization = `Bearer ${access_token}`;
    setUser(userData);
    setLoading(false);
    return userData;
  };
  const login = async (email, password) => {
    const {data} = await axios.post(`${API}/auth/login`, { email, password });
    return data.otp_required ? data : acceptSession(data);
  };
  const confirmOtp = async (challenge_id, code) => {
    const {data} = await axios.post(`${API}/auth/otp/verify`, { challenge_id, code });
    return acceptSession(data);
  };
  const phonePilotCapability = useCallback(async () => {
    const {data} = await axios.get(`${API}/auth/phone-pilot/capability`);
    if(data?.login_only===true)setQaLoginOnly(true);
    const activation=data?.enabled===true&&data?.login_only===true&&isPilotActivation(data.activation_id)?data.activation_id:null;
    if(activation!==directActivation.current)directAttempt.current=null;
    directActivation.current=activation;
    setPhonePilotDirect(Boolean(activation));
    if(data?.enabled!==true)clearPilotBrowserSeed();
    // A partially upgraded login-only server must not send a non-recoverable test SMS.
    return data?.enabled===true&&(data?.login_only!==true||Boolean(activation));
  },[]);
  const beginPhonePilot = async (phone, consent) => {
    if(consent!==true)throw new Error("Test SMS consent required");
    const activation=directActivation.current;
    let ids={};
    if(activation){
      const client_request_id=await pilotClientRequestId(activation,phone);
      if(directActivation.current!==activation)throw new Error('Verification changed. Refresh and try again.');
      ids={activation_id:activation,client_request_id};
      directAttempt.current=ids;
    }
    const {data} = await axios.post(`${API}/auth/phone-pilot/begin`, {phone,consent:true,...ids});
    if(data?.otp_required!==true||typeof data?.challenge_id!=='string'||data.challenge_id.length<32||data.channel!=='sms'||data.access_token)throw new Error('Unable to request verification');
    return data;
  };
  const confirmPhonePilot = async (challenge_id, code) => {
    const activation=directActivation.current;
    const ids=activation?directAttempt.current:null;
    if(activation&&ids?.activation_id!==activation)throw new Error('Return to your mobile number to recover the original verification request.');
    const {data} = await axios.post(`${API}/auth/phone-pilot/verify`, {challenge_id,code,...(ids||{})});
    if(data?.user?.role!=='customer')throw new Error('Customer test access required');
    directAttempt.current=null;
    return acceptSession(data);
  };
  useEffect(()=>{
    let active=true,client=null;
    try {client=getPublicRiskClient();if(client?.ready?.()!==true||typeof client.acquire!=='function')return;}
    catch{return;}
    axios.get(`${API}/auth/mobile-signup/capability`).then(({data})=>{
      if(active&&data?.enabled===true&&client.configure?.(data.risk)===true){publicRisk.current=client;setPublicMobileAvailable(true);}
    }).catch(()=>{});
    return()=>{active=false;publicRisk.current=null;};
  },[]);
  const publicBegin=async(purpose,phone,nonce,signal)=>{
    const client=publicRisk.current;
    if(!['signup','signin'].includes(purpose)||!client||qaLoginOnly)throw new Error('Mobile verification unavailable');
    const epoch=publicEpoch.current,token=await riskProof(client,purpose+'-begin',{phone,client_nonce:nonce},signal);
    if(signal?.aborted||epoch!==publicEpoch.current||publicRisk.current!==client)throw new Error('Verification changed');
    const {data}=await axios.post(`${API}/auth/mobile-${purpose}/begin`,{phone,client_nonce:nonce,consent:true,consent_version:MOBILE_CONSENT,risk_token:token},{signal});
    if(signal?.aborted||epoch!==publicEpoch.current||!validChallenge(data))throw new Error('Verification unavailable');
    return data;
  };
  const publicVerify=async(purpose,payload,signal)=>{
    const client=publicRisk.current;
    if(!['signup','signin'].includes(purpose)||!client||qaLoginOnly)throw new Error('Mobile verification unavailable');
    const epoch=publicEpoch.current,token=await riskProof(client,purpose+'-verify',payload,signal);
    if(signal?.aborted||epoch!==publicEpoch.current||publicRisk.current!==client)throw new Error('Verification changed');
    const {data}=await axios.post(`${API}/auth/mobile-${purpose}/verify`,{...payload,risk_token:token},{signal});
    if(signal?.aborted||epoch!==publicEpoch.current||data?.verified!==true||data?.user?.role!=='customer'||typeof data.access_token!=='string'||!data.access_token)throw new Error('Unable to verify account');
    return acceptSession(data);
  };
  return <AuthContext.Provider value={{user, loading, qaLoginOnly, phonePilotDirect, login, confirmOtp, phonePilotCapability, beginPhonePilot, confirmPhonePilot, publicMobileAvailable:publicMobileAvailable&&!qaLoginOnly, publicBegin, publicVerify, logout, refetchUser: fetchUser}}>{children}</AuthContext.Provider>;
};
export { API };
