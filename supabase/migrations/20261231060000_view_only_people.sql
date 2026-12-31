-- People the owner lets look. Reading only: they get no insert, update or delete rule anywhere.
create table public.app_viewer (user_id uuid primary key);
alter table public.app_viewer enable row level security;   -- no policy: nobody reads or changes it through the app
revoke all on public.app_viewer from anon, authenticated;

create function public.is_viewer() returns boolean
language sql stable security definer set search_path = ''
as $$ select exists (select 1 from public.app_viewer where user_id = auth.uid()) $$;
revoke all on function public.is_viewer() from public, anon;
grant execute on function public.is_viewer() to authenticated;

create policy "viewer reads documents" on public.documents for select to authenticated using (public.is_viewer());
create policy "viewer reads fake orders" on public.fake_orders for select to authenticated using (public.is_viewer());
create policy "viewer reads journal" on public.journal for select to authenticated using (public.is_viewer());
create policy "viewer reads plans" on public.my_plans for select to authenticated using (public.is_viewer());
create policy "viewer reads settings" on public.settings for select to authenticated using (public.is_viewer());
