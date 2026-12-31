import NotificationSettings from '../components/NotificationSettings';

export default function NotificationsPage() {
  return <>
    <div className="title">
      <div><div className="eyebrow">CONFIGURATION / ALERTS</div><h1>Email notifications</h1><p>Check delivery setup, review recent alerts, or send a real test email.</p></div>
    </div>
    <NotificationSettings />
  </>;
}
