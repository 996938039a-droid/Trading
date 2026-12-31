-- The owner's own stop, target and size for a stock, and the phones that asked for notifications.
create table public.my_plans (
  id bigint generated always as identity primary key,
  symbol text not null check (symbol ~ '^[A-Z0-9&-]{1,20}$'),
  stop double precision not null check (stop > 0),
  target double precision not null check (target > 0),
  qty integer not null check (qty between 1 and 1000000),
  created_at timestamptz not null default now()
);
create table public.push_subscriptions (
  endpoint text primary key check (endpoint like 'https://%' and char_length(endpoint) < 1000),
  p256dh text not null check (char_length(p256dh) < 200),
  auth text not null check (char_length(auth) < 100),
  created_at timestamptz not null default now()
);
alter table public.my_plans enable row level security;
alter table public.push_subscriptions enable row level security;
revoke all on public.my_plans, public.push_subscriptions from anon, authenticated;
grant select, insert on public.my_plans to authenticated;
grant select, insert, delete on public.push_subscriptions to authenticated;
create policy "owner reads plans" on public.my_plans for select to authenticated using (public.is_owner());
create policy "owner saves plans" on public.my_plans for insert to authenticated with check (public.is_owner());
create policy "owner reads phones" on public.push_subscriptions for select to authenticated using (public.is_owner());
create policy "owner adds phones" on public.push_subscriptions for insert to authenticated with check (public.is_owner());
create policy "owner removes phones" on public.push_subscriptions for delete to authenticated using (public.is_owner());

-- an existing fake holding can have its stop and target changed
alter table public.fake_orders drop constraint fake_orders_side_check;
alter table public.fake_orders add constraint fake_orders_side_check check (side in ('buy', 'sell', 'cancel', 'update'));
