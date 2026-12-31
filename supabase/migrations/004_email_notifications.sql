-- Per-account notification delivery history. SMTP credentials remain on the API host.
create table public.fireguard_notifications (
  id uuid primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  detection_event_id uuid null references public.detection_events (id) on delete set null,
  kind text not null check (kind in ('fire', 'test')),
  status text not null check (status in ('pending', 'sent', 'failed', 'suppressed')),
  source text,
  confidence double precision check (confidence is null or confidence between 0 and 1),
  recipient_masked text,
  error text,
  created_at timestamptz not null default now(),
  sent_at timestamptz
);

create unique index fireguard_notifications_event_unique
  on public.fireguard_notifications (detection_event_id)
  where detection_event_id is not null;
create index fireguard_notifications_user_latest_idx
  on public.fireguard_notifications (user_id, created_at desc);

alter table public.fireguard_notifications enable row level security;
revoke all on public.fireguard_notifications from public, anon, authenticated;
grant all on public.fireguard_notifications to service_role;

create policy "FireGuard notifications select own" on public.fireguard_notifications
  for select to authenticated using (user_id = (select auth.uid()));
