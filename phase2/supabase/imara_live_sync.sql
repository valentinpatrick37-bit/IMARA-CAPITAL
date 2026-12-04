-- IMARA : positions ouvertes + evenements de trade (ecrits par le bot via service_role, lus par l'app)
-- Additif : ne modifie aucune table existante (sauf la valeur par defaut de mt5_account_policies.policy).

create table if not exists public.live_positions (
  account_id uuid not null references public.accounts(id) on delete cascade,
  ticket bigint not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  side text not null check (side in ('BUY','SELL')),
  volume numeric not null,
  price_open numeric not null,
  price_current numeric,
  sl numeric,
  tp numeric,
  profit numeric,
  strategy text,
  updated_at timestamptz not null default now(),
  primary key (account_id, ticket)
);
create index if not exists live_positions_user_idx on public.live_positions (user_id);
alter table public.live_positions enable row level security;
drop policy if exists "own live positions" on public.live_positions;
create policy "own live positions" on public.live_positions for select to authenticated using (user_id = auth.uid());

create table if not exists public.trade_events (
  id bigint generated always as identity primary key,
  account_id uuid references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  event text not null check (event in ('opened','closed','blocked','killswitch')),
  symbol text, side text, volume numeric, price numeric, sl numeric, tp numeric, profit numeric,
  strategy text, ticket bigint, message text,
  created_at timestamptz not null default now()
);
create index if not exists trade_events_user_time_idx on public.trade_events (user_id, created_at desc);
alter table public.trade_events enable row level security;
drop policy if exists "own trade events" on public.trade_events;
create policy "own trade events" on public.trade_events for select to authenticated using (user_id = auth.uid());

-- Realtime (l'app s'abonne aux changements)
do $$ begin
  if not exists (select 1 from pg_publication_tables where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'live_positions') then
    alter publication supabase_realtime add table public.live_positions;
  end if;
  if not exists (select 1 from pg_publication_tables where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'trade_events') then
    alter publication supabase_realtime add table public.trade_events;
  end if;
end $$;

-- Defaut sur de la politique par compte (4 instruments + risque cumule), identique au patch precedent
alter table public.mt5_account_policies
  alter column policy set default '{"risk_per_trade_pct":0.50,"max_daily_loss_pct":2.00,"max_drawdown_pct":4.00,"max_simultaneous_positions":5,"max_open_risk_pct":2.00,"allowed_symbols":["XAUUSD","EURUSD","GBPUSD","USDJPY","EURJPY"],"execution_enabled":false,"kill_switch":true}'::jsonb;