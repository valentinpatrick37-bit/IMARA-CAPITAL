-- IMARA Capital — schéma Supabase (phase 1)
-- À coller dans Supabase > SQL Editor > Run. Rejouable sans risque.

create extension if not exists pgcrypto;

-- ============ Comptes ============
create table if not exists public.accounts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name text not null,
  broker text,
  kind text not null default 'prop' check (kind in ('prop','live','demo')),
  currency text not null default 'USD',
  mt5_login bigint,
  mt5_server text,
  api_token_hash text,            -- réservé à l'EA TradeSync (phase suivante)
  created_at timestamptz not null default now()
);

-- ============ Signaux Pine (résultats simulés par le Pine) ============
create table if not exists public.signals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  fingerprint text not null,      -- strategy_YYYYMMDDTHHmm_SIDE_entry : anti-doublon
  strategy text not null,
  time_utc timestamptz not null,
  side text not null check (side in ('LONG','SHORT')),
  entry numeric not null,
  sl numeric, tp numeric, rr numeric, sl_pips numeric,
  lot_a numeric, lot_b numeric,
  quality_score int,
  session text,
  hour_utc int, dow int,
  result text,                    -- WIN / LOSS / BE (BE inclut les sorties trailing)
  r numeric,
  bars_to_close int,
  mfe_r numeric, mae_r numeric,
  features jsonb not null default '{}'::jsonb,  -- toutes les autres colonnes du log (ADX, DI, mèches, ar_*, ...)
  fonda_score numeric,            -- score fonda au moment du signal (vide pour l'historique)
  taken boolean,                  -- signal pris ou ignoré (renseigné par le rapprochement avec les trades)
  created_at timestamptz not null default now(),
  unique (user_id, fingerprint)
);
create index if not exists signals_time_idx on public.signals (user_id, time_utc desc);

-- ============ Trades réels (EA MT5 ou saisie manuelle) ============
create table if not exists public.trades (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  account_id uuid references public.accounts(id) on delete cascade,
  fingerprint text not null,      -- mt5_<compte>_<position_id> ou manual_...
  source text not null default 'manual' check (source in ('mt5','manual','backfill')),
  position_id bigint,
  symbol text not null,
  side text not null check (side in ('LONG','SHORT')),
  strategy text,
  volume numeric,
  open_time timestamptz,
  close_time timestamptz,
  entry_price numeric, exit_price numeric,
  initial_sl numeric, sl numeric, tp numeric,
  commission numeric, swap numeric, profit numeric,
  risk_amount numeric,
  r_multiple numeric,
  signal_id uuid references public.signals(id) on delete set null,
  fonda_score numeric,
  notes text,
  created_at timestamptz not null default now(),
  unique (user_id, fingerprint)
);
create unique index if not exists trades_account_position_uq
  on public.trades (account_id, position_id) where position_id is not null;
create index if not exists trades_close_idx on public.trades (user_id, close_time desc);

-- ============ Recaps fonda (3 par jour) ============
create table if not exists public.fonda_reports (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  report_date date not null,
  slot text not null check (slot in ('morning','midday','evening')),
  slot_idx smallint not null default 0,
  pillars jsonb not null default '{}'::jsonb,
  scores jsonb not null default '{}'::jsonb,
  notes text,
  created_at timestamptz not null default now(),
  unique (user_id, report_date, slot)
);

-- ============ Réglages (gate fonda, ...) ============
create table if not exists public.app_settings (
  user_id uuid primary key default auth.uid() references auth.users(id) on delete cascade,
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

-- ============ Calendrier économique ============
-- user_id NULL = événement global (alimenté plus tard par le moteur fonda via service role).
create table if not exists public.calendar_events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users(id) on delete cascade,
  event_time timestamptz not null,
  country text not null check (country in ('US','EU','GB','JP')),
  title text not null,
  impact text not null default 'high' check (impact in ('low','medium','high')),
  forecast text, previous text, actual text,
  created_at timestamptz not null default now(),
  unique (event_time, country, title)
);
create index if not exists calendar_time_idx on public.calendar_events (event_time);

-- ============ Sécurité (RLS) ============
alter table public.accounts enable row level security;
alter table public.signals enable row level security;
alter table public.trades enable row level security;
alter table public.fonda_reports enable row level security;
alter table public.app_settings enable row level security;
alter table public.calendar_events enable row level security;

do $$
declare t text;
begin
  foreach t in array array['accounts','signals','trades','fonda_reports','app_settings'] loop
    execute format('drop policy if exists "own rows" on public.%I', t);
    execute format(
      'create policy "own rows" on public.%I for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid())', t);
  end loop;
end $$;

drop policy if exists "read events" on public.calendar_events;
create policy "read events" on public.calendar_events for select to authenticated
  using (user_id is null or user_id = auth.uid());
drop policy if exists "insert own events" on public.calendar_events;
create policy "insert own events" on public.calendar_events for insert to authenticated
  with check (user_id = auth.uid());
drop policy if exists "delete own events" on public.calendar_events;
create policy "delete own events" on public.calendar_events for delete to authenticated
  using (user_id = auth.uid());

 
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
  and t.source <> 'backfill'
group by
  t.user_id,
  t.account_id,
  (t.close_time at time zone 'Europe/Lisbon')::date,
  a.currency;
grant select on public.daily_pnl to authenticated;
