-- A fake buy that waits for an entry price, and a request to build a stock's chart page.
alter table public.fake_orders add column entry double precision check (entry > 0);
alter table public.fake_orders add column trigger_when text check (trigger_when in ('above', 'below'));
alter table public.fake_orders add column valid_days integer check (valid_days between 0 and 30);
alter table public.fake_orders drop constraint fake_orders_side_check;
alter table public.fake_orders add constraint fake_orders_side_check check (side in ('buy', 'sell', 'cancel', 'update', 'chart'));
grant insert (entry, trigger_when, valid_days) on public.fake_orders to authenticated;
