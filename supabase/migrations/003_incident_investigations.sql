-- Verified investigations are distinct from computer-vision detection events.
-- Apply migrations 001 and 002 before this migration. This file is not run by
-- the application and must be applied deliberately in Supabase.

alter table public.detection_events
  add constraint detection_events_id_user_id_unique unique (id, user_id);

create table public.incident_investigations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  incident_at timestamptz not null,
  location text,
  category text not null check (category in ('fire', 'smoke', 'smoking', 'other')),
  verified_cause text,
  investigation_status text not null default 'open'
    check (investigation_status in ('open', 'in_progress', 'verified', 'closed')),
  investigation_notes text,
  corrective_action text,
  prevention_measures text,
  investigated_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, user_id),
  check (verified_cause is null or investigation_status in ('verified', 'closed'))
);

create table public.incident_detection_events (
  incident_id uuid not null,
  detection_event_id uuid not null,
  user_id uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (incident_id, detection_event_id),
  foreign key (incident_id, user_id)
    references public.incident_investigations (id, user_id) on delete cascade,
  foreign key (detection_event_id, user_id)
    references public.detection_events (id, user_id) on delete cascade
);

create index detection_events_user_type_latest_idx
  on public.detection_events (user_id, type, latest_confirmed_at desc);
create index incident_investigations_user_date_idx
  on public.incident_investigations (user_id, incident_at desc);
create index incident_investigations_user_cause_idx
  on public.incident_investigations (user_id, verified_cause)
  where verified_cause is not null;
create index incident_detection_events_user_idx
  on public.incident_detection_events (user_id, incident_id);

alter table public.incident_investigations enable row level security;
alter table public.incident_detection_events enable row level security;
revoke all on public.incident_investigations, public.incident_detection_events from public, anon, authenticated;
grant select on public.incident_investigations, public.incident_detection_events to authenticated;
grant all on public.incident_investigations, public.incident_detection_events to service_role;

create policy "Incident investigations select own" on public.incident_investigations
  for select to authenticated using (user_id = (select auth.uid()));
create policy "Incident detection links select own" on public.incident_detection_events
  for select to authenticated using (user_id = (select auth.uid()));

comment on table public.incident_investigations is
  'User-owned investigations. Only verified investigation records may supply a cause; detections are not confirmed incidents.';
comment on table public.incident_detection_events is
  'User-scoped links between investigation records and model detection events.';
