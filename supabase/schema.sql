-- ============================================================================
-- INVESTOR — Supabase schema + Row-Level Security (per-user data isolation)
-- Run this ONCE in your Supabase project:  Dashboard → SQL Editor → New query →
-- paste → Run.  Safe to re-run (idempotent: IF NOT EXISTS / CREATE OR REPLACE).
--
-- Isolation model: every user-owned table carries user_id and has RLS enabled
-- with policies that only ever match auth.uid() (the id baked into the caller's
-- JWT by Supabase Auth). Postgres enforces this on EVERY query — the browser,
-- even with the public anon key, physically cannot read or write another user's
-- rows. This is backend/database-level enforcement, not a frontend check.
-- ============================================================================

-- ── Profiles (1:1 with auth.users) ──────────────────────────────────────────
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  full_name text,
  avatar_url text,
  notify jsonb not null default '{"price_alerts":true,"exit_alerts":true,"product":false}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Auto-create a profile row when a user signs up (name from signup metadata).
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, full_name)
  values (new.id, coalesce(new.raw_user_meta_data->>'full_name', ''))
  on conflict (id) do nothing;
  return new;
end; $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- ── Per-user data tables ─────────────────────────────────────────────────────
create table if not exists public.holdings (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  qty numeric not null check (qty > 0),
  buy_price numeric not null check (buy_price >= 0),
  created_at timestamptz not null default now()
);

create table if not exists public.watchlist (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  name text,
  created_at timestamptz not null default now(),
  unique (user_id, symbol)
);

create table if not exists public.alerts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  kind text not null,            -- 'above' | 'below' | 'stop' | 'pct'
  target numeric,
  note text,
  active boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists public.journal (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text,
  entry text not null,
  trade_date date,
  tags jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.reports (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  title text not null,
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.strategy_profiles (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  config jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- One settings blob per user (chart defaults, indicator configs, EMA config, etc).
create table if not exists public.user_settings (
  user_id uuid primary key references auth.users(id) on delete cascade,
  settings jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

-- ── Enable RLS + owner-only policies on every table ──────────────────────────
do $$
declare t text;
begin
  foreach t in array array[
    'profiles','holdings','watchlist','alerts','journal',
    'reports','strategy_profiles','user_settings'
  ] loop
    execute format('alter table public.%I enable row level security;', t);
  end loop;
end $$;

-- profiles key is id; all other tables key on user_id.
drop policy if exists "own profile" on public.profiles;
create policy "own profile" on public.profiles
  for all using (auth.uid() = id) with check (auth.uid() = id);

do $$
declare t text;
begin
  foreach t in array array[
    'holdings','watchlist','alerts','journal',
    'reports','strategy_profiles','user_settings'
  ] loop
    execute format('drop policy if exists "own rows" on public.%I;', t);
    execute format(
      'create policy "own rows" on public.%I for all using (auth.uid() = user_id) with check (auth.uid() = user_id);', t);
  end loop;
end $$;

-- ── Self-service account deletion ────────────────────────────────────────────
-- Lets a logged-in user delete THEIR OWN account (and, via ON DELETE CASCADE,
-- every row they own). security definer so it can touch auth.users, but it only
-- ever deletes auth.uid() — the caller's own id — so no one can delete anyone else.
create or replace function public.delete_own_account()
returns void language plpgsql security definer set search_path = public, auth as $$
begin
  delete from auth.users where id = auth.uid();
end; $$;
revoke all on function public.delete_own_account() from public, anon;
grant execute on function public.delete_own_account() to authenticated;

-- ── Avatars storage bucket (profile pictures), per-user folder ────────────────
insert into storage.buckets (id, name, public)
values ('avatars','avatars', true)
on conflict (id) do nothing;

-- Anyone can view avatars (public bucket); a user may only write/replace/delete
-- files under a folder named after their own uid:  avatars/<uid>/<file>.
drop policy if exists "avatars read" on storage.objects;
create policy "avatars read" on storage.objects
  for select using (bucket_id = 'avatars');

drop policy if exists "avatars write own" on storage.objects;
create policy "avatars write own" on storage.objects
  for insert with check (bucket_id = 'avatars' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "avatars update own" on storage.objects;
create policy "avatars update own" on storage.objects
  for update using (bucket_id = 'avatars' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "avatars delete own" on storage.objects;
create policy "avatars delete own" on storage.objects
  for delete using (bucket_id = 'avatars' and (storage.foldername(name))[1] = auth.uid()::text);
