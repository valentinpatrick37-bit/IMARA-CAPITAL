-- Persist simulated trades for every strategy, including strategies disabled for live execution.
create table if not exists public.strategy_shadow_trades (
  id uuid primary key default gen_random_uuid(),
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  broker text not null,
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  trade_key text not null,
  open_time timestamptz not null,
  close_time timestamptz not null,
  side text not null check (side in ('BUY','SELL')),
  status text not null check (status in ('WIN','LOSS','BE')),
  entry numeric,
  sl numeric,
  tp numeric,
  net_r numeric not null,
  score numeric,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique (account_id, symbol, strategy, trade_key)
);

create index if not exists strategy_shadow_trades_account_close_idx
  on public.strategy_shadow_trades (account_id, close_time desc);
create index if not exists strategy_shadow_trades_account_symbol_strategy_idx
  on public.strategy_shadow_trades (account_id, symbol, strategy, close_time desc);

alter table public.strategy_shadow_trades enable row level security;
revoke all on public.strategy_shadow_trades from anon, authenticated;
grant select on public.strategy_shadow_trades to authenticated;

drop policy if exists strategy_shadow_trades_select_own on public.strategy_shadow_trades;
create policy strategy_shadow_trades_select_own
  on public.strategy_shadow_trades for select to authenticated
  using (user_id = auth.uid());

do $$
begin
  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime'
      and schemaname = 'public'
      and tablename = 'strategy_shadow_trades'
  ) then
    alter publication supabase_realtime add table public.strategy_shadow_trades;
  end if;
end $$;
