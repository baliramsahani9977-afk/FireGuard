import {createClient} from '@supabase/supabase-js';

const runtimeConfig=typeof window==='undefined'?undefined:window.__FIREGUARD_SUPABASE_CONFIG__;
const supabaseUrl=(runtimeConfig?.url??import.meta.env.VITE_SUPABASE_URL)?.trim().replace(/\/rest\/v1\/?$/,'');
const supabaseAnonKey=(runtimeConfig?.anonKey??import.meta.env.VITE_SUPABASE_ANON_KEY)?.trim();

if(!supabaseUrl||!supabaseAnonKey){
 throw new Error('Supabase is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in your environment.');
}

export const supabase=createClient(supabaseUrl,supabaseAnonKey,{
 auth:{autoRefreshToken:true,persistSession:true,detectSessionInUrl:true},
});
