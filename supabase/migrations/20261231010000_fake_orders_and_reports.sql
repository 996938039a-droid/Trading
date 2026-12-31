-- Fake orders the owner asks for in the web app. They never reach a broker: the computer fills them
-- in its pretend account at the next market open.
create table public.fake_orders (
  id uuid primary key default gen_random_uuid(),
  symbol text not null check (symbol ~ '^[A-Z0-9&-]{1,20}$'),
  side text not null check (side in ('buy', 'sell', 'cancel')),
  qty integer check (qty between 1 and 1000000),
  stop double precision check (stop > 0),
  target double precision check (target > 0),
  created_at timestamptz not null default now()
);
alter table public.fake_orders enable row level security;
revoke all on public.fake_orders from anon, authenticated;
grant select on public.fake_orders to authenticated;
-- the time is set by the database, so an order cannot be backdated
grant insert (symbol, side, qty, stop, target) on public.fake_orders to authenticated;
create policy "owner reads fake orders" on public.fake_orders for select to authenticated using (public.is_owner());
create policy "owner adds fake orders" on public.fake_orders for insert to authenticated with check (public.is_owner());
