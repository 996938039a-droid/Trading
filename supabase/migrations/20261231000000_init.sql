-- One owner. The publisher writes with a secret key (which skips these rules); the web app
-- signs in and can only read, add journal notes and flip the kill switch.
create table public.app_owner (user_id uuid primary key);
alter table public.app_owner enable row level security;   -- no policy: nobody reads it directly

create function public.is_owner() returns boolean
language sql stable security definer set search_path = ''
as $$ select exists (select 1 from public.app_owner where user_id = auth.uid()) $$;
revoke all on function public.is_owner() from public, anon;
grant execute on function public.is_owner() to authenticated;

create table public.documents (
  name text primary key,
  data jsonb not null,
  updated_at timestamptz not null default now()
);
create table public.journal (
  id bigint generated always as identity primary key,
  symbol text not null check (char_length(symbol) between 1 and 40),
  signal_day date,
  decision text not null check (decision in ('take', 'skip', 'note')),
  note text not null default '' check (char_length(note) <= 4000),
  created_at timestamptz not null default now()
);
create table public.settings (
  id boolean primary key default true check (id),
  kill_switch boolean not null default false,
  updated_at timestamptz not null default now()
);
insert into public.settings (id) values (true);

alter table public.documents enable row level security;
alter table public.journal enable row level security;
alter table public.settings enable row level security;

revoke all on public.app_owner, public.documents, public.journal, public.settings from anon, authenticated;
grant select on public.documents to authenticated;
grant select, insert on public.journal to authenticated;
grant select, update (kill_switch, updated_at) on public.settings to authenticated;

create policy "owner reads documents" on public.documents for select to authenticated using (public.is_owner());
create policy "owner reads journal" on public.journal for select to authenticated using (public.is_owner());
create policy "owner writes journal" on public.journal for insert to authenticated with check (public.is_owner());
create policy "owner reads settings" on public.settings for select to authenticated using (public.is_owner());
create policy "owner changes settings" on public.settings for update to authenticated
  using (public.is_owner()) with check (public.is_owner());
