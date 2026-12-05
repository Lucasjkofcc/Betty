create extension if not exists pgcrypto;

create table if not exists public.betty_agenda (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
    legacy_id bigint,
    title text not null,
    due_at timestamptz not null,
    recurrence text not null check (recurrence in ('once', 'daily', 'weekly')),
    status text not null check (status in ('pending', 'done')),
    notified_at timestamptz,
    updated_at timestamptz not null default timezone('utc', now()),
    deleted_at timestamptz,
    origin_device_id text
);

create table if not exists public.betty_memory (
    id text primary key,
    user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
    value jsonb not null,
    updated_at timestamptz not null default timezone('utc', now()),
    deleted_at timestamptz,
    origin_device_id text
);

create table if not exists public.betty_contacts (
    id text primary key,
    user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
    name text not null,
    phone text not null,
    updated_at timestamptz not null default timezone('utc', now()),
    deleted_at timestamptz,
    origin_device_id text
);

create table if not exists public.betty_preferences (
    id text primary key,
    user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
    scope text not null default 'global' check (scope in ('global', 'device')),
    value jsonb not null,
    updated_at timestamptz not null default timezone('utc', now()),
    deleted_at timestamptz,
    origin_device_id text
);

alter table public.betty_agenda enable row level security;
alter table public.betty_memory enable row level security;
alter table public.betty_contacts enable row level security;
alter table public.betty_preferences enable row level security;

create policy betty_agenda_owner_select on public.betty_agenda
for select using (auth.uid() = user_id);
create policy betty_agenda_owner_insert on public.betty_agenda
for insert with check (auth.uid() = user_id);
create policy betty_agenda_owner_update on public.betty_agenda
for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy betty_agenda_owner_delete on public.betty_agenda
for delete using (auth.uid() = user_id);

create policy betty_memory_owner_select on public.betty_memory
for select using (auth.uid() = user_id);
create policy betty_memory_owner_insert on public.betty_memory
for insert with check (auth.uid() = user_id);
create policy betty_memory_owner_update on public.betty_memory
for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy betty_memory_owner_delete on public.betty_memory
for delete using (auth.uid() = user_id);

create policy betty_contacts_owner_select on public.betty_contacts
for select using (auth.uid() = user_id);
create policy betty_contacts_owner_insert on public.betty_contacts
for insert with check (auth.uid() = user_id);
create policy betty_contacts_owner_update on public.betty_contacts
for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy betty_contacts_owner_delete on public.betty_contacts
for delete using (auth.uid() = user_id);

create policy betty_preferences_owner_select on public.betty_preferences
for select using (auth.uid() = user_id);
create policy betty_preferences_owner_insert on public.betty_preferences
for insert with check (auth.uid() = user_id);
create policy betty_preferences_owner_update on public.betty_preferences
for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy betty_preferences_owner_delete on public.betty_preferences
for delete using (auth.uid() = user_id);
