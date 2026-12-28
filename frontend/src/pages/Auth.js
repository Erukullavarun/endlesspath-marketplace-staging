import React, { useState, useEffect, useRef } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuth, apiErrorMessage } from '../context/AuthContext';
import PublicMobileAccess from '../components/PublicMobileAccess';
import { Mail, Lock, Phone } from 'lucide-react';
import { toast } from 'sonner';

const ExistingLoginPage = ({onMobile}) => {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [challenge, setChallenge] = useState(null);
  const [otp, setOtp] = useState('');
  const [phonePilot,setPhonePilot]=useState(false);
  const [method,setMethod]=useState('password');
  const [phone,setPhone]=useState('');
  const [consent,setConsent]=useState(false);
  const busy=useRef(false), touched=useRef(false);
  const { user:existingUser, loading:authLoading, qaLoginOnly, phonePilotDirect, login, confirmOtp, phonePilotCapability, beginPhonePilot, confirmPhonePilot } = useAuth();
  useEffect(()=>{let active=true;
    Promise.resolve().then(()=>phonePilotCapability?.()).then(enabled=>{if(active&&enabled===true){setPhonePilot(true);if(!touched.current)setMethod('phone');}}).catch(()=>{});
    return()=>{active=false;};
  },[phonePilotCapability]);
  const switchMethod=(next)=>{if(busy.current)return;touched.current=true;setChallenge(null);setOtp('');setPassword('');setPhone('');setConsent(false);setMethod(next);};
  const navigate = useNavigate();
  const existingRole=existingUser?.role;
  useEffect(()=>{
    if(authLoading===false&&existingRole&&['customer','provider','admin'].includes(existingRole)&&!busy.current){
      if(new URLSearchParams(window.location.search).get('next')==='account-deletion')navigate('/account-deletion',{replace:true});
      else navigate(`/${existingRole}/dashboard`,{replace:true});
    }
  },[authLoading,existingRole,navigate]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if(busy.current)return;
    touched.current=true;busy.current=true;setLoading(true);
    try {
      if(method==='phone'&&!challenge&&(!phonePilot||!consent))return;
      const user = method==='phone'
        ? (challenge ? await confirmPhonePilot(challenge.challenge_id,otp) : await beginPhonePilot(phone,consent))
        : (challenge ? await confirmOtp(challenge.challenge_id, otp) : await login(email, password));
      if (user.otp_required) { setChallenge(user); setPassword(''); setPhone(''); setConsent(false); return; }
      toast.success('Signed in');
      if (new URLSearchParams(window.location.search).get('next') === 'account-deletion') navigate('/account-deletion');
      else if (user.role === 'customer') navigate('/customer/dashboard');
      else if (user.role === 'provider') navigate('/provider/dashboard');
      else if (user.role === 'admin') navigate('/admin/dashboard');
    } catch (error) {
      toast.error(method==='phone' ? (challenge ? (phonePilotDirect?'Invalid or expired code. Use the original SMS. If no code arrived or it expired, contact the tester.':'Invalid or expired verification code. Try again or restart.') : (phonePilotDirect?'Verification request unavailable. Retry the same mobile number on this browser to resume; no extra SMS is sent.':'Verification unavailable. Please try again.')) : apiErrorMessage(error, 'Login failed'));
    } finally {
      busy.current=false;setLoading(false);
    }
  };

  return (
    <div className="role-auth-shell">
      <div className="glass-card role-auth-card">
        <img className="auth-mark" src="/brand/endless-path-app-icon.svg" alt="Endless Path"/>
        <h2 className="text-3xl font-heading font-bold gradient-text mb-6">{challenge?'Verify your number':method==='phone'&&phonePilot?'Your home, handled.':'Welcome Back'}</h2>
        <p className="auth-intro">{method==='phone'&&phonePilot?'Sign in using your approved mobile number.':'Sign in to manage your service bookings and account.'}</p>
        {phonePilot&&!challenge&&<div role="group" aria-label="Sign-in method" className="auth-phone-tabs flex gap-2 mb-4"><button type="button" data-testid="phone-pilot-tab" aria-pressed={method==='phone'} disabled={loading} className={method==='phone'?'btn-primary flex-1':'btn-secondary flex-1'} onClick={()=>switchMethod('phone')}>Mobile number</button><button type="button" data-testid="password-tab" aria-pressed={method==='password'} disabled={loading} className={method==='password'?'btn-primary flex-1':'btn-secondary flex-1'} onClick={()=>switchMethod('password')}>Account sign-in</button></div>}
        <form onSubmit={handleSubmit} className="auth-form space-y-4">
          {challenge ? <div>
            <label className="text-slate-300 text-sm mb-2 block" htmlFor="login-otp">Verification code</label>
            <p className="text-sm text-slate-400 mb-3">{method==='phone' ? "If this number is eligible, a verification code will arrive shortly. Enter the six digits from your SMS. Never share your code.": `Enter the six-digit code sent to ${challenge.destination}. It expires in ${Math.ceil((challenge.expires_in || 300) / 60)} minute(s).`}</p>
            <input id="login-otp" data-testid="login-otp-input" inputMode="numeric" autoComplete="one-time-code"
              value={otp} onChange={e=>setOtp(e.target.value.replace(/[^0-9]/g,'').slice(0,6))}
              pattern="[0-9]{6}" required className="w-full bg-slate-950 border border-slate-800 rounded-lg p-3 text-slate-200"/>
            <button type="button" className="text-violet-400 mt-3" disabled={loading} onClick={()=>switchMethod(method)}>{method==='phone'&&phonePilotDirect?'Return to mobile number (no resend)':'Start sign-in again'}</button>
          </div> : method==='phone'&&phonePilot ? <>
          <p className="text-sm text-slate-300" data-testid="phone-pilot-notice">Private customer test only. Use the approved test number. Existing account required; no new account is created.{phonePilotDirect&&' One test SMS per approved run. Retry the same number on this browser to recover the original request without resending.'}</p>
          <div><label htmlFor="pilot-mobile" className="text-slate-300 text-sm mb-2 block">Mobile number</label><div className="relative"><Phone className="absolute left-3 top-3 text-slate-500" size={20}/><input id="pilot-mobile" data-testid="phone-pilot-mobile" type="tel" inputMode="tel" autoComplete="tel" maxLength={40} required value={phone} onChange={e=>{touched.current=true;setPhone(e.target.value);setConsent(false);}} placeholder="+91 mobile number" className="w-full bg-slate-950 border border-slate-800 rounded-lg pl-10 pr-4 py-3 text-slate-200"/></div></div>
          <label className="flex gap-2 items-start text-sm text-slate-300"><input type="checkbox" data-testid="phone-pilot-consent" checked={consent} onChange={e=>setConsent(e.target.checked)} required className="mt-1"/>I request one test SMS to my approved mobile number.</label>
          </> : <>
          <div>
            <label className="text-slate-300 text-sm mb-2 block" htmlFor="login-email">Email</label>
            <div className="relative">
              <Mail className="absolute left-3 top-3 text-slate-500" size={20} />
              <input
                type="email"
                id="login-email" autoComplete="username" data-testid="login-email-input"
                value={email}
                onChange={(e) => {touched.current=true;setEmail(e.target.value);}}
                className="w-full bg-slate-950 border border-slate-800 rounded-lg pl-10 pr-4 py-3 text-slate-200 focus:ring-2 focus:ring-violet-500 focus:border-transparent outline-none transition-all placeholder:text-slate-600"
                placeholder="your@email.com"
                required
              />
            </div>
          </div>
          <div>
            <label className="text-slate-300 text-sm mb-2 block" htmlFor="login-password">Password</label>
            <div className="relative">
              <Lock className="absolute left-3 top-3 text-slate-500" size={20} />
              <input
                type="password"
                id="login-password" autoComplete="current-password" data-testid="login-password-input"
                value={password}
                onChange={(e) => {touched.current=true;setPassword(e.target.value);}}
                className="w-full bg-slate-950 border border-slate-800 rounded-lg pl-10 pr-4 py-3 text-slate-200 focus:ring-2 focus:ring-violet-500 focus:border-transparent outline-none transition-all placeholder:text-slate-600"
                placeholder="••••••••"
                required
              />
            </div>
          </div>
          </>}
          <button
            type="submit"
            data-testid="login-submit-btn"
            disabled={loading||(method==='phone'&&!challenge&&(!consent||!phone.trim()))}
            className="w-full btn-primary"
          >
            {loading ? 'Please wait...' : challenge ? 'Verify code' : method==='phone' ? (phonePilotDirect?'Request / resume test OTP':'Send test OTP') : 'Login'}
          </button>
        </form>
        {qaLoginOnly&&<p className="text-sm text-slate-400 text-center mt-6">Private QA: use your approved existing account.</p>}
        {onMobile&&!challenge&&<button type="button" className="btn-secondary w-full mt-3" onClick={onMobile}>Customer mobile sign-in</button>}
      </div>
    </div>
  );
};

export const LoginPage=()=>{
 const {publicMobileAvailable,user}=useAuth();
 const [staff,setStaff]=useState(false);
 if(publicMobileAvailable&&!staff&&!user)return <PublicMobileAccess onAccountSignIn={()=>setStaff(true)}/>;
 return <ExistingLoginPage onMobile={publicMobileAvailable?()=>setStaff(false):null}/>;
};
export const RegisterPage=()=>{
 const {publicMobileAvailable,user}=useAuth();const navigate=useNavigate();
 useEffect(()=>{if(user?.role)navigate(`/${user.role}/dashboard`,{replace:true});},[user,navigate]);
 if(publicMobileAvailable&&!user)return <PublicMobileAccess initialPurpose="signup"/>;
 return <div className="role-auth-shell"><section className="glass-card role-auth-card"><h2 className="text-2xl font-heading">Account registration is unavailable</h2><p className="auth-intro">Use your existing account or contact support for help.</p><Link to="/login" className="btn-primary">Sign in</Link><Link to="/privacy" className="btn-secondary">Recovery and privacy help</Link></section></div>;
};
