-- IMARA Capital Phase 2 migration. Run AFTER the original supabase/schema.sql.
-- Keeps every Phase 1 table and adds isolated Phase 2 capabilities.

create extension if not exists pgcrypto;

-- Per-terminal bearer credentials. Store only SHA-256 hashes; plaintext token is shown once at creation.
create table if not exists public.mt5_terminal_tokens (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  label text not null,
  token_hash text not null unique,
  enabled boolean not null default true,
  created_at timestamptz not null default now(),
  last_seen_at timestamptz
);
alter table public.mt5_terminal_tokens enable row level security;
drop policy if exists "own terminal tokens" on public.mt5_terminal_tokens;
create policy "own terminal tokens" on public.mt5_terminal_tokens
  for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());

-- Macro observations retain provenance and timestamps. No inferred/live values are silently fabricated.
create table if not exists public.fonda_observations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  asset text not null check (asset in ('usd','eur','gold')),
  pillar text not null,
  value smallint not null check (value between -2 and 2),
  source text not null,
  observed_at timestamptz not null,
  note text not null default '',
  created_at timestamptz not null default now()
);
alter table public.fonda_observations enable row level security;
drop policy if exists "own fonda observations" on public.fonda_observations;
create policy "own fonda observations" on public.fonda_observations
  for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create index if not exists fonda_observations_time_idx
  on public.fonda_observations(user_id, observed_at desc);

-- Remote commands are queued by the trusted API and consumed by the matching MT5 account.
-- Execution remains disabled until an operator enables it in the EA and sets risk limits.
create table if not exists public.mt5_commands (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  account_id uuid not null references public.accounts(id) on delete cascade,
  command_type text not null check (command_type in ('OPEN_MARKET','MODIFY_SLTP','CLOSE_POSITION')),
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'queued' check (status in ('queued','claimed','executed','rejected','failed')),
  result jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  claimed_at timestamptz,
  completed_at timestamptz
);
alter table public.mt5_commands enable row level security;
drop policy if exists "own mt5 commands" on public.mt5_commands;
create policy "own mt5 commands" on public.mt5_commands
  for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create index if not exists mt5_commands_queue_idx on public.mt5_commands(account_id, status, created_at);

-- Account telemetry snapshot
create table if not exists public.mt5_account_snapshots (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  account_id uuid not null references public.accounts(id) on delete cascade,
  balance numeric not null,
  equity numeric not null,
  margin numeric,
  free_margin numeric,
  currency text not null,
  captured_at timestamptz not null default now()
);
alter table public.mt5_account_snapshots enable row level security;
drop policy if exists "own mt5 snapshots" on public.mt5_account_snapshots;
create policy "own mt5 snapshots" on public.mt5_account_snapshots
  for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());

-- IMARA Execution safeguards (Phase 2.2). Defaults are fail-closed.
alter table public.mt5_commands
  add column if not exists request_id text,
  add column if not exists expires_at timestamptz,
  add column if not exists attempt_count integer not null default 0,
  add column if not exists terminal_result_at timestamptz;
create unique index if not exists mt5_commands_request_uidx
  on public.mt5_commands(user_id, account_id, request_id) where request_id is not null;
create index if not exists mt5_commands_expiry_idx
  on public.mt5_commands(status, expires_at);

-- One atomic claim per terminal poll; expired commands are never returned.
create or replace function public.imara_claim_mt5_command(p_account_id uuid)
returns setof public.mt5_commands
language plpgsql security definer set search_path = public
as $$
begin
  return query
  with candidate as (
    select id from public.mt5_commands
    where account_id = p_account_id and status = 'queued'
      and (expires_at is null or expires_at > now())
    order by created_at asc
    for update skip locked limit 1
  )
  update public.mt5_commands c
    set status = 'claimed', claimed_at = now(), attempt_count = attempt_count + 1
  from candidate where c.id = candidate.id
  returning c.*;
end;
$$;
revoke all on function public.imara_claim_mt5_command(uuid) from public, anon, authenticated;
grant execute on function public.imara_claim_mt5_command(uuid) to service_role;

-- Execution requests from the authenticated Flutter client are constrained at DB boundary too.
create or replace function public.imara_validate_execution_command()
returns trigger language plpgsql as $$
declare s text;
begin
  if new.command_type = 'OPEN_MARKET' then
    if not exists (select 1 from public.accounts a where a.id = new.account_id and a.user_id = new.user_id) then
      raise exception 'IMARA: account does not belong to command owner';
    end if;
    new.request_id := new.payload->>'request_id';
    s := new.payload->>'symbol';
    if s is null or s not in ('XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY') then
      raise exception 'IMARA: symbol not permitted';
    end if;
    if new.payload->>'side' is null or new.payload->>'side' not in ('BUY','SELL') then
      raise exception 'IMARA: invalid side';
    end if;
    if coalesce(new.payload->>'stop_loss','') = '' or coalesce(new.payload->>'take_profit','') = '' then
      raise exception 'IMARA: mandatory SL and TP';
    end if;
    if coalesce(new.payload->>'request_id','') = '' then
      raise exception 'IMARA: request_id required';
    end if;
    if new.status <> 'queued' then
      raise exception 'IMARA: new command must be queued';
    end if;
    if new.expires_at is null or new.expires_at <= now() then
      raise exception 'IMARA: command expiry required';
    end if;
  end if;
  return new;
end;
$$;
drop trigger if exists imara_validate_execution_command on public.mt5_commands;
create trigger imara_validate_execution_command
  before insert on public.mt5_commands
  for each row execute function public.imara_validate_execution_command();

-- Human sign-off after documented MT5 Strategy Tester + broker demo-account tests.
-- No account is execution-approved by default; only a privileged operator may set demo_tests_passed.
create table if not exists public.mt5_execution_approvals (
  account_id uuid primary key references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  demo_tests_passed boolean not null default false,
  test_evidence text not null default '',
  approved_at timestamptz,
  approved_by text,
  updated_at timestamptz not null default now()
);
alter table public.mt5_execution_approvals enable row level security;
drop policy if exists "own execution approval read" on public.mt5_execution_approvals;
create policy "own execution approval read" on public.mt5_execution_approvals
  for select to authenticated using (user_id = auth.uid());
revoke insert, update, delete on public.mt5_execution_approvals from anon, authenticated;

-- Clients may create/read their own requests but cannot alter execution state or acknowledgements.
drop policy if exists "own mt5 commands" on public.mt5_commands;
drop policy if exists "own mt5 commands read" on public.mt5_commands;
drop policy if exists "own mt5 commands insert" on public.mt5_commands;
create policy "own mt5 commands read" on public.mt5_commands
  for select to authenticated using (user_id = auth.uid());
create policy "own mt5 commands insert" on public.mt5_commands
  for insert to authenticated with check (user_id = auth.uid());
revoke update, delete on public.mt5_commands from anon, authenticated;


-- Per-account TradeSync policy. Each MT5 login receives only its own policy.
-- FONDA is an independent account-level switch; OFF bypasses the macro gate only,
-- never the execution, account-type, approval, or risk safeguards.
create table if not exists public.mt5_account_policies (
  account_id uuid primary key references public.accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  risk_per_trade_pct numeric(5,2) not null default 0.50 check (risk_per_trade_pct > 0 and risk_per_trade_pct <= 2),
  risk_ema_pullback_pct numeric(5,2) not null default 0.50 check (risk_ema_pullback_pct > 0 and risk_ema_pullback_pct <= 2),
  risk_asian_range_breakout_pct numeric(5,2) not null default 0.50 check (risk_asian_range_breakout_pct > 0 and risk_asian_range_breakout_pct <= 2),
  risk_asian_range_reintegration_pct numeric(5,2) not null default 0.50 check (risk_asian_range_reintegration_pct > 0 and risk_asian_range_reintegration_pct <= 2),
  risk_wick_impulse_pct numeric(5,2) not null default 0.50 check (risk_wick_impulse_pct > 0 and risk_wick_impulse_pct <= 2),
  max_daily_loss_pct numeric(5,2) not null default 2.00 check (max_daily_loss_pct > 0 and max_daily_loss_pct <= 10),
  max_drawdown_pct numeric(5,2) not null default 4.00 check (max_drawdown_pct > 0 and max_drawdown_pct <= 20),
  max_simultaneous_positions integer not null default 5 check (max_simultaneous_positions between 1 and 20),
  max_trades_per_day integer not null default 5 check (max_trades_per_day between 1 and 50),
  allowed_symbols text[] not null default array['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY']::text[],
  execution_enabled boolean not null default false,
  kill_switch boolean not null default true,
  fonda_enabled boolean not null default true,
  updated_at timestamptz not null default now(),
  constraint mt5_account_policies_symbols_check
    check (cardinality(allowed_symbols) > 0 and allowed_symbols <@ array['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY']::text[])
);
alter table public.mt5_account_policies enable row level security;
drop policy if exists "own mt5 account policies" on public.mt5_account_policies;
create policy "own mt5 account policies" on public.mt5_account_policies
  for all to authenticated using (
    user_id = auth.uid() and exists (
      select 1 from public.accounts a where a.id = account_id and a.user_id = auth.uid()
    )
  ) with check (
    user_id = auth.uid() and exists (
      select 1 from public.accounts a where a.id = account_id and a.user_id = auth.uid()
    )
  );
create index if not exists mt5_account_policies_user_idx on public.mt5_account_policies(user_id);

-- Idempotent upgrade for strategy-specific risk caps.
alter table public.mt5_account_policies
  add column if not exists risk_ema_pullback_pct numeric(5,2) not null default 0.50 check (risk_ema_pullback_pct > 0 and risk_ema_pullback_pct <= 2),
  add column if not exists risk_asian_range_breakout_pct numeric(5,2) not null default 0.50 check (risk_asian_range_breakout_pct > 0 and risk_asian_range_breakout_pct <= 2),
  add column if not exists risk_asian_range_reintegration_pct numeric(5,2) not null default 0.50 check (risk_asian_range_reintegration_pct > 0 and risk_asian_range_reintegration_pct <= 2),
  add column if not exists risk_wick_impulse_pct numeric(5,2) not null default 0.50 check (risk_wick_impulse_pct > 0 and risk_wick_impulse_pct <= 2);

 
-- ============ Positions MT5 ouvertes (snapshot live) ============
-- Une position MT5 est identifiée par position_id dans un compte donné.
create table if not exists public.open_positions (
  user_id uuid not null references auth.users(id) on delete cascade,
  account_id uuid not null references public.accounts(id) on delete cascade,
  position_id bigint not null,
  fingerprint text not null,
  symbol text not null,
  side text not null check (side in ('LONG','SHORT')),
  volume numeric,
  open_time timestamptz,
  entry_price numeric,
  initial_sl numeric,
  sl numeric,
  tp numeric,
  commission numeric not null default 0,
  swap numeric not null default 0,
  profit numeric not null default 0,
  risk_amount numeric,
  r_multiple numeric,
  strategy text,
  updated_at timestamptz not null default now(),
  primary key (account_id, position_id)
);
create index if not exists open_positions_user_idx
  on public.open_positions(user_id, account_id, open_time desc);
alter table public.open_positions enable row level security;
drop policy if exists "own open positions" on public.open_positions;
create policy "own open positions" on public.open_positions
  for select to authenticated using (user_id = auth.uid());

-- API-only atomic snapshot replacement. Empty p_positions closes the account snapshot.
create or replace function public.imara_replace_open_positions(
  p_user_id uuid,
  p_account_id uuid,
  p_positions jsonb
) returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if not exists (
    select 1 from public.accounts
    where id = p_account_id and user_id = p_user_id
  ) then
    raise exception 'IMARA: account does not belong to user';
  end if;

  delete from public.open_positions op
  where op.account_id = p_account_id
    and not exists (
      select 1
      from jsonb_to_recordset(coalesce(p_positions, '[]'::jsonb)) as incoming(position_id bigint)
      where incoming.position_id = op.position_id
    );

  insert into public.open_positions (
    user_id, account_id, position_id, fingerprint, symbol, side, volume,
    open_time, entry_price, initial_sl, sl, tp, commission, swap, profit,
    risk_amount, r_multiple, strategy, updated_at
  )
  select
    p_user_id, p_account_id, incoming.position_id, incoming.fingerprint,
    incoming.symbol, incoming.side, incoming.volume, incoming.open_time,
    incoming.entry_price, incoming.initial_sl, incoming.sl, incoming.tp,
    coalesce(incoming.commission, 0), coalesce(incoming.swap, 0),
    coalesce(incoming.profit, 0), incoming.risk_amount, incoming.r_multiple,
    incoming.strategy, now()
  from jsonb_to_recordset(coalesce(p_positions, '[]'::jsonb)) as incoming(
    fingerprint text, position_id bigint, symbol text, side text, volume numeric,
    open_time timestamptz, entry_price numeric, initial_sl numeric, sl numeric,
    tp numeric, commission numeric, swap numeric, profit numeric,
    risk_amount numeric, r_multiple numeric, strategy text
  )
  on conflict (account_id, position_id) do update set
    user_id = excluded.user_id,
    fingerprint = excluded.fingerprint,
    symbol = excluded.symbol,
    side = excluded.side,
    volume = excluded.volume,
    open_time = excluded.open_time,
    entry_price = excluded.entry_price,
    initial_sl = excluded.initial_sl,
    sl = excluded.sl,
    tp = excluded.tp,
    commission = excluded.commission,
    swap = excluded.swap,
    profit = excluded.profit,
    risk_amount = excluded.risk_amount,
    r_multiple = excluded.r_multiple,
    strategy = excluded.strategy,
    updated_at = now();
end;
$$;
revoke all on function public.imara_replace_open_positions(uuid, uuid, jsonb) from public, anon, authenticated;
grant execute on function public.imara_replace_open_positions(uuid, uuid, jsonb) to service_role;

-- ============ PnL journalier net en fuseau Europe/Lisbon ============
create or replace view public.daily_pnl
with (security_invoker = true)
as
select
  t.user_id,
  t.account_id,
  (t.close_time at time zone 'Europe/Lisbon')::date as trade_date,
  a.currency,
  sum(coalesce(t.profit, 0) + coalesce(t.commission, 0) + coalesce(t.swap, 0)) as net_pnl,
  count(*)::integer as trades_count
from public.trades t
join public.accounts a on a.id = t.account_id and a.user_id = t.user_id
where t.close_time is not null
group by
  t.user_id,
  t.account_id,
  (t.close_time at time zone 'Europe/Lisbon')::date,
  a.currency;
grant select on public.daily_pnl to authenticated;
