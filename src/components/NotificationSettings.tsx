import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Mail, RefreshCw } from 'lucide-react';
import { getNotificationHistory, getNotificationStatus, sendTestNotification } from '../ai/inference/notifications';
import type { NotificationRecord, NotificationStatus } from '../ai/inference/notifications';
import './notifications.css';

function dateLabel(value: string | null) {
  if (!value) return 'Not yet sent';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export default function NotificationSettings() {
  const [status, setStatus] = useState<NotificationStatus | null>(null);
  const [history, setHistory] = useState<NotificationRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const nextStatus = await getNotificationStatus();
      setStatus(nextStatus);
      try {
        setHistory(await getNotificationHistory());
      } catch (historyError) {
        setError(historyError instanceof Error ? historyError.message : 'Notification history could not be loaded.');
      }
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : 'Notification status could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const sendTest = async () => {
    setSending(true);
    setMessage('');
    setError('');
    try {
      const result = await sendTestNotification();
      setMessage(`Test email accepted by the SMTP service for ${result.recipient}.`);
      await refresh();
    } catch (sendError) {
      setError(sendError instanceof Error ? sendError.message : 'Test email failed.');
      await refresh();
    } finally {
      setSending(false);
    }
  };

  return <div className="panel setting notification-settings">
    <div className="panelhead"><div><h2>Email notifications</h2><p>Fire detection messages go to the recipient configured on the backend.</p></div><button className="btn secondary" onClick={() => void refresh()} disabled={loading}><RefreshCw size={14}/>Refresh</button></div>
    <div className="notification-summary">
      <div><small>Service</small><b>{loading ? 'Checking…' : status?.configured ? 'SMTP configured' : 'Not configured'}</b></div>
      <div><small>Recipient</small><b>{status?.recipient || 'Unavailable'}</b></div>
      <div><small>Last successful email</small><b>{dateLabel(status?.last_success_at || null)}</b></div>
      <div><small>Latest notification</small><b>{status?.latest_status?.status || 'No notification yet'}</b></div>
      <div><small>Incident reset / cooldown</small><b>{status?.incident_reset_seconds ?? '—'}s / {status?.cooldown_seconds ?? '—'}s</b></div>
    </div>
    {status && !status.configured && <div className="note"><AlertTriangle size={15}/>{status.message}</div>}
    {status && !status.history_available && <div className="note">Notification history is unavailable. Apply the email notification Supabase migration.</div>}
    {message && <div className="notification-success" role="status"><Mail size={15}/>{message}</div>}
    {error && <div className="error" role="alert"><AlertTriangle size={15}/>{error}</div>}
    <div className="actions"><button className="btn primary" onClick={() => void sendTest()} disabled={sending || loading || !status?.configured}><Mail size={15}/>{sending ? 'Sending test email…' : 'SEND TEST EMAIL'}</button></div>
    <h3 className="notification-history-title">Recent notification history</h3>
    {history.length === 0 ? <div className="empty small">No notification history yet.</div> : <div className="notification-history">{history.slice(0, 10).map(item => <div className="notification-history-row" key={item.id}>
      <span className={'notification-state '+item.status}>{item.status}</span>
      <span>{item.kind === 'test' ? 'Test email' : `Fire · ${item.source || 'Other'}`}</span>
      <small>{dateLabel(item.sent_at || item.created_at)}</small>
      {item.error && <small className="notification-error-text">{item.error}</small>}
    </div>)}</div>}
    <small className="notification-footnote">Automatic alerts are sent for new confirmed fire events. A configurable backend cooldown prevents duplicate messages from repeated frames.</small>
  </div>;
}
