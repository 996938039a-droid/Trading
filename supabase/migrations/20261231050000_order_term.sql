-- Which kind of trade a fake buy is: intraday (sold the same day), swing or long term.
alter table public.fake_orders add column term text check (term in ('intraday', 'swing', 'long'));
grant insert (term) on public.fake_orders to authenticated;
