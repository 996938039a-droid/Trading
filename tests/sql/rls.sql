-- Run against an empty local Postgres: stands in for Supabase's roles and auth.uid().
create role anon nologin; create role authenticated nologin;
create schema auth;
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('test.uid', true), '')::uuid $$;
grant usage on schema auth, public to anon, authenticated;
\i supabase/migrations/20261231000000_init.sql
insert into public.app_owner values ('00000000-0000-0000-0000-000000000001');
insert into public.documents (name, data) values ('today', '{}');

set role anon;
\echo '--- logged out (expect permission denied x3)'
select count(*) from public.documents;
select count(*) from public.journal;
select count(*) from public.settings;
reset role; set role authenticated;
set test.uid = '00000000-0000-0000-0000-000000000002';
\echo '--- another user (expect 0, 0, insert refused, update 0)'
select count(*) from public.documents;
select count(*) from public.settings;
insert into public.journal (symbol, decision) values ('X', 'note');
update public.settings set kill_switch = true;
set test.uid = '00000000-0000-0000-0000-000000000001';
\echo '--- owner (expect 1, INSERT 0 1, UPDATE 1, document write refused)'
select count(*) from public.documents;
insert into public.journal (symbol, decision) values ('X', 'note');
update public.settings set kill_switch = true;
delete from public.documents;
