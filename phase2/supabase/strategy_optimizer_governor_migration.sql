-- IMARA strategy optimizer + adaptive governor (additive migration).
-- One MT5 bot process per account; all keys include account_id and broker symbol.

create table if not exists public.strategy_controls (
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  manual_mode text not null default 'AUTO' check (manual_mode in ('AUTO','ON','OFF')),
  updated_at timestamptz not null default now(),
  primary key (account_id, symbol, strategy)
);
alter table public.strategy_controls enable row level security;
drop policy if exists "own strategy controls" on public.strategy_controls;
create policy "own strategy controls" on public.strategy_controls
  for all to authenticated
  using (user_id = auth.uid() and exists (select 1 from public.accounts a where a.id = account_id and a.user_id = auth.uid()))
  with check (user_id = auth.uid() and exists (select 1 from public.accounts a where a.id = account_id and a.user_id = auth.uid()));

create table if not exists public.strategy_states (
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  state text not null default 'ACTIVE' check (state in ('ACTIVE','WATCH','OFF','PROBATION')),
  reason text not null default 'Initialisation',
  risk_multiplier numeric(5,3) not null default 1.0 check (risk_multiplier between 0 and 1),
  metrics jsonb not null default '{}'::jsonb,
  trades_at_change integer not null default 0,
  updated_at timestamptz not null default now(),
  primary key (account_id, symbol, strategy)
);
alter table public.strategy_states enable row level security;
drop policy if exists "own strategy states read" on public.strategy_states;
create policy "own strategy states read" on public.strategy_states
  for select to authenticated using (user_id = auth.uid());

create table if not exists public.strategy_optimizer_proposals (
  id uuid primary key default gen_random_uuid(),
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  broker text not null default '',
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  status text not null default 'pending' check (status in ('pending','accepted','rejected','applied','stale')),
  current_params jsonb not null default '{}'::jsonb,
  proposed_params jsonb not null default '{}'::jsonb,
  train_metrics jsonb not null default '{}'::jsonb,
  test_metrics jsonb not null default '{}'::jsonb,
  sample_size integer not null default 0,
  data_period jsonb not null default '{}'::jsonb,
  data_hash text not null default '',
  created_at timestamptz not null default now(),
  reviewed_at timestamptz,
  applied_at timestamptz
);
create index if not exists strategy_optimizer_pending_idx
  on public.strategy_optimizer_proposals(user_id, account_id, status, created_at desc);
alter table public.strategy_optimizer_proposals enable row level security;
drop policy if exists "own optimizer proposals read" on public.strategy_optimizer_proposals;
create policy "own optimizer proposals read" on public.strategy_optimizer_proposals
  for select to authenticated using (user_id = auth.uid());
drop policy if exists "own optimizer proposals review" on public.strategy_optimizer_proposals;
create policy "own optimizer proposals review" on public.strategy_optimizer_proposals
  for update to authenticated using (user_id = auth.uid() and status = 'pending')
  with check (user_id = auth.uid() and status in ('accepted','rejected'));

create table if not exists public.strategy_parameter_sets (
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  params jsonb not null default '{}'::jsonb,
  version integer not null default 1,
  source_proposal_id uuid references public.strategy_optimizer_proposals(id) on delete set null,
  updated_at timestamptz not null default now(),
  primary key (account_id, symbol, strategy)
);
alter table public.strategy_parameter_sets enable row level security;
drop policy if exists "own strategy parameter sets read" on public.strategy_parameter_sets;
create policy "own strategy parameter sets read" on public.strategy_parameter_sets
  for select to authenticated using (user_id = auth.uid());

create table if not exists public.strategy_events (
  id bigint generated always as identity primary key,
  account_id uuid not null references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  strategy text not null check (strategy in ('ema','asian_reint','asian_brk','wick')),
  event_type text not null check (event_type in ('WATCH','OFF','PROBATION','ACTIVE','OPTIMIZER_PROPOSAL','OPTIMIZER_APPLIED','OPTIMIZER_REJECTED','BROKER_COST_WARNING')),
  title text not null,
  message text not null,
  metadata jsonb not null default '{}'::jsonb,
  dedupe_key text not null,
  created_at timestamptz not null default now(),
  unique (account_id, dedupe_key)
);
create index if not exists strategy_events_user_time_idx
  on public.strategy_events(user_id, created_at desc);
alter table public.strategy_events enable row level security;
drop policy if exists "own strategy events read" on public.strategy_events;
create policy "own strategy events read" on public.strategy_events
  for select to authenticated using (user_id = auth.uid());

-- Clients can review only the status; service_role owns all bot-produced data.
revoke all on public.strategy_optimizer_proposals from anon, authenticated;
grant select on public.strategy_optimizer_proposals to authenticated;
grant update (status, reviewed_at) on public.strategy_optimizer_proposals to authenticated;
revoke all on public.strategy_states, public.strategy_parameter_sets, public.strategy_events from anon, authenticated;
grant select on public.strategy_states, public.strategy_parameter_sets, public.strategy_events to authenticated;
grant select, insert, update, delete on public.strategy_controls to authenticated;

do $$ begin
  if not exists (select 1 from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename='strategy_states') then
    alter publication supabase_realtime add table public.strategy_states;
  end if;
  if not exists (select 1 from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename='strategy_optimizer_proposals') then
    alter publication supabase_realtime add table public.strategy_optimizer_proposals;
  end if;
  if not exists (select 1 from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename='strategy_events') then
    alter publication supabase_realtime add table public.strategy_events;
  end if;
end $$;
