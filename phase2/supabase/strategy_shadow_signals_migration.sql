-- Persist the RAW signal stream separately from simulated shadow trades.
create table if not exists public.strategy_shadow_signals (
  id uuid primary key default gen_random_uuid(),
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  signal_key text not null,
  signal_time timestamptz not null,
  side text not null check (side in ('BUY','SELL')),
  entry numeric,
  sl numeric,
  tp numeric,
  score numeric,
  rr numeric,
  status text not null default 'ENGINE_SIGNAL_EMITTED',
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique(account_id,signal_key)
);
create index if not exists strategy_shadow_signals_account_time_idx
  on public.strategy_shadow_signals(account_id,signal_time desc);
alter table public.strategy_shadow_signals enable row level security;
revoke all on public.strategy_shadow_signals from anon,authenticated;
grant select on public.strategy_shadow_signals to authenticated;
drop policy if exists strategy_shadow_signals_select_own on public.strategy_shadow_signals;
create policy strategy_shadow_signals_select_own on public.strategy_shadow_signals
 for select to authenticated using(user_id=(select auth.uid()));
do $$ begin
 if not exists(select 1 from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename='strategy_shadow_signals') then
  alter publication supabase_realtime add table public.strategy_shadow_signals;
 end if;
end $$;