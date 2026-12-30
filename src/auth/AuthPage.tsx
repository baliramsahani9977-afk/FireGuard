import {useState,type FormEvent} from 'react';
import {Navigate,useLocation,useNavigate} from 'react-router-dom';
import {ArrowRight,Flame,LockKeyhole,Mail} from 'lucide-react';
import {useAuth} from './AuthContext';
import './auth.css';

function readableAuthError(message:string){
 const normalized=message.toLowerCase();
 if(normalized.includes('invalid login credentials'))return 'Email or password was not recognized.';
 if(normalized.includes('user already registered'))return 'An account with this email already exists. Sign in instead.';
 if(normalized.includes('email not confirmed'))return 'Confirm your email using the link we sent, then sign in.';
 return message;
}

export default function AuthPage(){
 const {user,loading,notice,signIn,signUp}=useAuth();
 const location=useLocation(),navigate=useNavigate();
 const [mode,setMode]=useState<'signin'|'signup'>('signin');
 const [email,setEmail]=useState(''),[password,setPassword]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const destination=(location.state as {from?:string}|null)?.from||'/dashboard';
 if(loading)return <div className="authloading">Restoring your session…</div>;
 if(user)return <Navigate to={destination} replace/>;
 const submit=async(event:FormEvent)=>{
  event.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   if(mode==='signin'){await signIn(email,password);navigate(destination,{replace:true})}
   else if(await signUp(email,password)){navigate(destination,{replace:true})}
   else setMessage('Account created. Check your email for a confirmation link, then sign in.');
  }catch(e){setError(readableAuthError(e instanceof Error?e.message:'Authentication failed. Please try again.'))}
  finally{setBusy(false)}
 };
 return <div className="authwrap"><div className="authcard">
  <div className="authmark"><Flame size={21}/></div>
  <div className="eyebrow">FIREGUARD AI / ACCOUNT</div>
  <h1>{mode==='signin'?'Sign in':'Create your account'}</h1>
  <p className="authintro">{mode==='signin'?'Sign in to access the monitoring workspace.':'Create an account to use the monitoring workspace.'}</p>
  {notice&&<div className="authnotice">{notice}</div>}
  <form onSubmit={e=>void submit(e)}>
   <label className="authlabel" htmlFor="auth-email">Email</label>
   <div className="authinput"><Mail size={16}/><input id="auth-email" type="email" autoComplete="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com"/></div>
   <label className="authlabel" htmlFor="auth-password">Password</label>
   <div className="authinput"><LockKeyhole size={16}/><input id="auth-password" type="password" autoComplete={mode==='signin'?'current-password':'new-password'} minLength={6} required value={password} onChange={e=>setPassword(e.target.value)} placeholder="At least 6 characters"/></div>
   {error&&<div className="error" role="alert">{error}</div>}
   {message&&<div className="authsuccess" role="status">{message}</div>}
   <button className="btn primary authsubmit" disabled={busy}>{busy?'Please wait…':mode==='signin'?'Sign in':'Create account'}<ArrowRight size={15}/></button>
  </form>
  <div className="authswitch">{mode==='signin'?'New to FireGuard AI?':'Already have an account?'} <button type="button" onClick={()=>{setMode(mode==='signin'?'signup':'signin');setError('');setMessage('')}}>{mode==='signin'?'Create account':'Sign in'}</button></div>
  <small className="authfoot">FireGuard AI is an educational prototype, not a certified alarm system.</small>
 </div></div>;
}
