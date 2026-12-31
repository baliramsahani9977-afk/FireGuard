import {createClient} from '@supabase/supabase-js';

const supabaseUrl=import.meta.env.VITE_SUPABASE_URL?.trim().replace(/\/rest\/v1\/?$/,'');
const supabaseAnonKey=import.meta.env.VITE_SUPABASE_ANON_KEY?.trim();

if(!supabaseUrl||!supabaseAnonKey){
 throw new Error('Supabase is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in your environment.');
}

export const supabase=createClient(supabaseUrl,supabaseAnonKey,{
 auth:{autoRefreshToken:true,persistSession:true,detectSessionInUrl:true},
});
