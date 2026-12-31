import React from 'react';
import {createRoot} from 'react-dom/client';
import './responsive.css';

type SupabaseRuntimeConfig = {
  url: string;
  anonKey: string;
};

declare global {
  interface Window {
    __FIREGUARD_SUPABASE_CONFIG__?: SupabaseRuntimeConfig;
  }
}

const rootElement = document.getElementById('root');
if (!rootElement) throw new Error('FireGuard could not find its application root.');
const root = createRoot(rootElement);

function normalizeUrl(value: unknown): string {
  return typeof value === 'string'
    ? value.trim().replace(/\/rest\/v1\/?$/, '').replace(/\/$/, '')
    : '';
}

function validConfig(url: unknown, anonKey: unknown): SupabaseRuntimeConfig | null {
  const normalizedUrl = normalizeUrl(url);
  const key = typeof anonKey === 'string' ? anonKey.trim() : '';
  if (!normalizedUrl || !key) return null;

  try {
    const parsed = new URL(normalizedUrl);
    if (parsed.protocol !== 'https:' && parsed.hostname !== 'localhost' && parsed.hostname !== '127.0.0.1') return null;
  } catch {
    return null;
  }

  return {url: normalizedUrl, anonKey: key};
}

function showStartupError(title: string, message: string, configurationProblem = true) {
  root.render(
    <main style={{minHeight: '100vh', display: 'grid', placeItems: 'center', padding: 24, background: '#090e13', color: '#e7edf2', fontFamily: 'system-ui, sans-serif'}}>
      <section role="alert" style={{width: 'min(100%, 560px)', padding: 24, border: '1px solid #51332f', borderRadius: 12, background: '#111920'}}>
        <p style={{margin: '0 0 8px', color: '#ff978e', fontSize: 12, letterSpacing: '.12em'}}>FIREGUARD AI / CONFIGURATION</p>
        <h1 style={{margin: '0 0 12px', fontSize: 24}}>{title}</h1>
        <p style={{margin: 0, color: '#b7c1c8', lineHeight: 1.65}}>{message}</p>
        {configurationProblem && <p style={{margin: '14px 0 0', color: '#8b98a3', fontSize: 13, lineHeight: 1.6}}>
          The deployment needs <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_ANON_KEY</code>. No key values are shown here.
        </p>}
      </section>
    </main>,
  );
}

async function resolveSupabaseConfig(): Promise<SupabaseRuntimeConfig | null> {
  const buildConfig = validConfig(import.meta.env.VITE_SUPABASE_URL, import.meta.env.VITE_SUPABASE_ANON_KEY);
  if (buildConfig) return buildConfig;
  if (!import.meta.env.PROD) return null;

  try {
    const response = await fetch('/api/runtime-config', {
      headers: {Accept: 'application/json'},
      cache: 'no-store',
    });
    if (!response.ok) return null;
    const payload: unknown = await response.json();
    if (!payload || typeof payload !== 'object') return null;
    const config = payload as {supabaseUrl?: unknown; supabaseAnonKey?: unknown};
    return validConfig(config.supabaseUrl, config.supabaseAnonKey);
  } catch {
    return null;
  }
}

async function start() {
  const config = await resolveSupabaseConfig();
  if (!config) {
    showStartupError(
      'The app could not connect to Supabase',
      'Supabase settings were not available in this production build or from the Vercel runtime configuration endpoint. The app stayed available and did not expose configuration values.',
    );
    return;
  }

  window.__FIREGUARD_SUPABASE_CONFIG__ = config;
  try {
    const {default: App} = await import('./App');
    root.render(<React.StrictMode><App/></React.StrictMode>);
  } catch {
    showStartupError('FireGuard could not finish loading', 'Check the deployment build output and try a fresh deployment.', false);
  }
}

void start();
