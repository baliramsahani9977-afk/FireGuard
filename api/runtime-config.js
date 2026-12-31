export default function handler(_request, response) {
  response.setHeader('Cache-Control', 'no-store, max-age=0');
  response.setHeader('Vary', 'Authorization');

  const supabaseUrl = (process.env.VITE_SUPABASE_URL || '').trim();
  const supabaseAnonKey = (process.env.VITE_SUPABASE_ANON_KEY || '').trim();
  if (!supabaseUrl || !supabaseAnonKey) {
    return response.status(503).json({
      error: 'Production Supabase configuration is unavailable to the Vercel runtime.',
    });
  }

  return response.status(200).json({supabaseUrl, supabaseAnonKey});
}
