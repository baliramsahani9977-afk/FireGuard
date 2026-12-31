-- Account-scoped detection history synced from the existing local detector.
create table public.detection_events (
  id uuid primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  type text not null check (type in ('fire', 'smoke', 'smoking')),
  detected_at timestamptz not null,
  latest_confirmed_at timestamptz not null,
  confidence double precision not null check (confidence between 0 and 1),
  source text not null,
  acknowledged boolean not null default false,
  created_at timestamptz not null default now()
);

create index detection_events_user_latest_idx
  on public.detection_events (user_id, latest_confirmed_at desc);
alter table public.detection_events enable row level security;
revoke all on public.detection_events from public, anon, authenticated;
grant select on public.detection_events to authenticated;
grant insert (id, user_id, type, detected_at, latest_confirmed_at, confidence, source, acknowledged)
  on public.detection_events to authenticated;
grant update (latest_confirmed_at, confidence, acknowledged) on public.detection_events to authenticated;
grant delete on public.detection_events to authenticated;
grant all on public.detection_events to service_role;

create policy "Detection events select own" on public.detection_events
  for select to authenticated using (user_id = (select auth.uid()));
create policy "Detection events insert own" on public.detection_events
  for insert to authenticated with check (user_id = (select auth.uid()));
create policy "Detection events update own" on public.detection_events
  for update to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
create policy "Detection events delete own" on public.detection_events
  for delete to authenticated using (user_id = (select auth.uid()));
