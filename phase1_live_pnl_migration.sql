-- IMARA Capital Phase 1 live positions and daily PnL migration
-- Run once in Supabase SQL Editor on an existing installation.
-- Safe to re-run: tables/indexes/policies are guarded; function and view are replaceable.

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
