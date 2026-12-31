import {createContext,useCallback,useContext,useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import type {Session,User} from '@supabase/supabase-js';
import {supabase} from '../lib/supabase';
import {setEventStorageUser} from '../services/storageService';

export type Profile={id:string;display_name:string|null;created_at:string};
type AuthContextValue={
 session:Session|null;
 user:User|null;
 profile:Profile|null;
 loading:boolean;
 profileLoading:boolean;
 notice:string;
 signIn:(email:string,password:string)=>Promise<void>;
 signUp:(email:string,password:string)=>Promise<boolean>;
 signOut:()=>Promise<void>;
};

const AuthContext=createContext<AuthContextValue|null>(null);

export function AuthProvider({children}:{children:ReactNode}){
 const [session,setSession]=useState<Session|null>(null);
 const [profile,setProfile]=useState<Profile|null>(null);
 const [loading,setLoading]=useState(true);
 const [profileLoading,setProfileLoading]=useState(false);
 const [notice,setNotice]=useState('');
 const hadSession=useRef(false);
 const profileRequest=useRef(0);

 const loadProfile=useCallback(async(userId:string)=>{
  const request=++profileRequest.current;
  setProfileLoading(true);
  try{
   const {data,error}=await supabase.from('profiles').select('id,display_name,created_at').eq('id',userId).maybeSingle();
   if(request===profileRequest.current)setProfile(error?null:data);
  }catch{
   if(request===profileRequest.current)setProfile(null);
  }finally{
   if(request===profileRequest.current)setProfileLoading(false);
  }
 },[]);

 useEffect(()=>{
  let active=true;
  let sawAuthEvent=false;
  const {data:{subscription}}=supabase.auth.onAuthStateChange((event,nextSession)=>{
   sawAuthEvent=true;
   if(event==='SIGNED_OUT'&&hadSession.current)setNotice('Your session ended. Sign in to continue.');
   hadSession.current=Boolean(nextSession);
   setEventStorageUser(nextSession?.user.id??null);
   setSession(nextSession);
   setLoading(false);
   if(event==='SIGNED_IN')setNotice('');
   if(nextSession){
    const userId=nextSession.user.id;
    window.setTimeout(()=>{if(active)void loadProfile(userId)},0);
   }else{
    profileRequest.current++;
    setProfile(null);
    setProfileLoading(false);
   }
  });
  void supabase.auth.getSession().then(({data,error})=>{
   if(!active||sawAuthEvent)return;
   if(error)setNotice('Your saved session could not be restored. Please sign in again.');
   setSession(data.session);
   hadSession.current=Boolean(data.session);
   setEventStorageUser(data.session?.user.id??null);
   setLoading(false);
   if(data.session)void loadProfile(data.session.user.id);
  }).catch(()=>{
   if(active&&!sawAuthEvent){setNotice('Your saved session could not be restored. Please sign in again.');setLoading(false)}
  });
  return()=>{active=false;subscription.unsubscribe()};
 },[loadProfile]);

 const signIn=useCallback(async(email:string,password:string)=>{
  const {error}=await supabase.auth.signInWithPassword({email:email.trim(),password});
  if(error)throw error;
 },[]);
 const signUp=useCallback(async(email:string,password:string)=>{
  const {data,error}=await supabase.auth.signUp({email:email.trim(),password});
  if(error)throw error;
  if(data.session)return true;
  // When email confirmation is disabled, signup should normally return a
  // session. Fall back to password sign-in for projects that omit it there.
  const {error:signInError}=await supabase.auth.signInWithPassword({email:email.trim(),password});
  if(signInError)throw signInError;
  return true;
 },[]);
 const signOut=useCallback(async()=>{
  const {error}=await supabase.auth.signOut();
  if(error)throw error;
 },[]);

 const value=useMemo(()=>({session,user:session?.user??null,profile,loading,profileLoading,notice,signIn,signUp,signOut}),[session,profile,loading,profileLoading,notice,signIn,signUp,signOut]);
 return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(){
 const value=useContext(AuthContext);
 if(!value)throw new Error('useAuth must be used inside AuthProvider.');
 return value;
}
