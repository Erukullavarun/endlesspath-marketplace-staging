import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import axios from 'axios';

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
  const sessionToken = useRef(null);
  const logout = useCallback(() => {
    // Foreground GPS controller stops synchronously before credentials are cleared.
    window.dispatchEvent(new Event('endlesspath:logout'));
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
    return data?.enabled === true;
  },[]);
  const beginPhonePilot = async (phone, consent) => {
    if(consent!==true)throw new Error("Test SMS consent required");
    const {data} = await axios.post(`${API}/auth/phone-pilot/begin`, {phone,consent:true});
    if(data?.otp_required!==true||typeof data?.challenge_id!=='string'||data.challenge_id.length<32||data.channel!=='sms'||data.access_token)throw new Error('Unable to request verification');
    return data;
  };
  const confirmPhonePilot = async (challenge_id, code) => {
    const {data} = await axios.post(`${API}/auth/phone-pilot/verify`, {challenge_id,code});
    if(data?.user?.role!=='customer')throw new Error('Customer test access required');
    return acceptSession(data);
  };
  const register = async (userData) => (await axios.post(`${API}/auth/register`, userData)).data;
  return <AuthContext.Provider value={{user, loading, qaLoginOnly, login, confirmOtp, phonePilotCapability, beginPhonePilot, confirmPhonePilot, register, logout, refetchUser: fetchUser}}>{children}</AuthContext.Provider>;
};
export { API };
