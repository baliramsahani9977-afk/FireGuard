-- Core FireGuard account, conversation, message and usage schema.
create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text,
  created_at timestamptz not null default now()
);

create table public.conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  title text not null default 'New conversation',
  incident_type text not null default 'general'
    check (incident_type in ('fire', 'smoke', 'smoking', 'general')),
  incident_context jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references public.conversations (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role text not null check (role in ('user', 'assistant')),
  content text not null check (length(trim(content)) > 0),
  created_at timestamptz not null default now()
);

create table public.ai_usage (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  conversation_id uuid references public.conversations (id) on delete set null,
  model text not null,
  created_at timestamptz not null default now()
);

create index conversations_user_updated_idx on public.conversations (user_id, updated_at desc);
create index messages_conversation_created_idx on public.messages (conversation_id, created_at, id);
create index messages_user_created_idx on public.messages (user_id, created_at desc);
create index ai_usage_user_created_idx on public.ai_usage (user_id, created_at desc);
create index ai_usage_conversation_idx on public.ai_usage (conversation_id);

alter table public.profiles enable row level security;
alter table public.conversations enable row level security;
alter table public.messages enable row level security;
alter table public.ai_usage enable row level security;

revoke all on table public.profiles, public.conversations, public.messages, public.ai_usage from public, anon, authenticated;
grant select on public.profiles to authenticated;
grant update (display_name) on public.profiles to authenticated;
grant select on public.conversations to authenticated;
grant insert (user_id, title, incident_type, incident_context) on public.conversations to authenticated;
grant update (title, incident_type, incident_context) on public.conversations to authenticated;
grant delete on public.conversations to authenticated;
grant select on public.messages to authenticated;
grant insert (conversation_id, user_id, role, content) on public.messages to authenticated;
grant select on public.ai_usage to authenticated;
grant all on public.profiles, public.conversations, public.messages, public.ai_usage to service_role;

create policy "Profiles select own" on public.profiles
  for select to authenticated using (id = (select auth.uid()));
create policy "Profiles update own display name" on public.profiles
  for update to authenticated using (id = (select auth.uid())) with check (id = (select auth.uid()));
create policy "Conversations select own" on public.conversations
  for select to authenticated using (user_id = (select auth.uid()));
create policy "Conversations insert own" on public.conversations
  for insert to authenticated with check (user_id = (select auth.uid()));
create policy "Conversations update own" on public.conversations
  for update to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
create policy "Conversations delete own" on public.conversations
  for delete to authenticated using (user_id = (select auth.uid()));
create policy "Messages select own conversation" on public.messages
  for select to authenticated using (
    user_id = (select auth.uid()) and exists (
      select 1 from public.conversations c where c.id = messages.conversation_id and c.user_id = (select auth.uid())
    )
  );
create policy "Messages insert user role in own conversation" on public.messages
  for insert to authenticated with check (
    role = 'user' and user_id = (select auth.uid()) and exists (
      select 1 from public.conversations c where c.id = messages.conversation_id and c.user_id = (select auth.uid())
    )
  );
create policy "AI usage select own" on public.ai_usage
  for select to authenticated using (
    user_id = (select auth.uid()) and (conversation_id is null or exists (
      select 1 from public.conversations c where c.id = ai_usage.conversation_id and c.user_id = (select auth.uid())
    ))
  );

create or replace function public.set_conversation_updated_at()
returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at = now();
  return new;
end;
$$;
create trigger conversations_set_updated_at before update on public.conversations
  for each row execute function public.set_conversation_updated_at();
revoke execute on function public.set_conversation_updated_at() from public, anon, authenticated;

create or replace function public.create_profile_for_new_user()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, display_name)
  values (new.id, nullif(trim(new.raw_user_meta_data ->> 'display_name'), ''))
  on conflict (id) do nothing;
  return new;
end;
$$;
create trigger on_auth_user_created_create_profile after insert on auth.users
  for each row execute function public.create_profile_for_new_user();
revoke execute on function public.create_profile_for_new_user() from public, anon, authenticated;
