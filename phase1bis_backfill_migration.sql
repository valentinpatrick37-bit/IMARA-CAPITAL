-- IMARA Capital — Phase 1 bis: simulated MT5 backfill
-- Safe to run more than once. Backfill rows remain excluded from daily_pnl.
do $$
begin
  if exists (
    select 1 from pg_constraint
    where conrelid = 'public.trades'::regclass
      and conname = 'trades_source_check'
  ) then
    alter table public.trades drop constraint trades_source_check;
  end if;
end $$;

alter table public.trades
  add constraint trades_source_check
  check (source in ('mt5', 'manual', 'backfill'));

create index if not exists trades_backfill_account_close_idx
  on public.trades (account_id, close_time desc)
  where source = 'backfill';

comment on column public.trades.source is
  'mt5=live terminal history; manual=user entry; backfill=simulated historical Engine.process_new result. Backfill is excluded from daily_pnl.';
