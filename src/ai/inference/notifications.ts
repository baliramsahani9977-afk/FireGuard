import { FIREGUARD_API_URL, fetchBackend } from './backend';
import { supabase } from '../../lib/supabase';

export type NotificationRecord = {
  id: string;
  kind: 'fire' | 'test';
  status: 'pending' | 'sent' | 'failed' | 'suppressed';
  source: string | null;
  confidence: number | null;
  recipient_masked: string | null;
  created_at: string;
  sent_at: string | null;
  error: string | null;
};

export type NotificationStatus = {
  configured: boolean;
  recipient: string | null;
  cooldown_seconds: number | null;
  incident_reset_seconds: number | null;
  message: string;
  history_available: boolean;
  latest_status: NotificationRecord | null;
  last_success_at: string | null;
};

async function request<T>(path: string, method = 'GET', timeoutMs = 15000): Promise<T> {
  const { data: { session }, error: sessionError } = await supabase.auth.getSession();
  if (sessionError || !session?.access_token) throw new Error('Sign in again to manage email notifications.');
  let response: Response;
  try {
    response = await fetchBackend(`${FIREGUARD_API_URL}/api/notifications${path}`, {
      method,
      headers: { Authorization: `Bearer ${session.access_token}` },
    }, timeoutMs);
  } catch (error) {
    throw error instanceof Error ? error : new Error('Notification service could not be reached.');
  }
  if (!response.ok) {
    let detail = `Notification request failed (HTTP ${response.status}).`;
    try {
      const body = await response.json() as { detail?: unknown };
      if (typeof body.detail === 'string') detail = body.detail;
    } catch { /* Use the HTTP status when the response is not JSON. */ }
    throw new Error(detail);
  }
  return await response.json() as T;
}

export function getNotificationStatus() { return request<NotificationStatus>('/status'); }
export function getNotificationHistory() { return request<NotificationRecord[]>('/history'); }
export function sendTestNotification() { return request<{ status: string; recipient: string; sent_at: string }>('/test', 'POST', 45000); }
