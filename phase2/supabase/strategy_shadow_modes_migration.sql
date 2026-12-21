-- IMARA: distinguish legacy shadow rows from the two explicit simulation modes.
-- Existing rows are preserved and labelled LEGACY because their original parameter
-- provenance cannot be reconstructed safely from the current schema.
begin;

alter table public.strategy_shadow_trades
  add column if not exists mode text not null default 'LEGACY';

alter table public.strategy_shadow_trades
  drop constraint if exists strategy_shadow_trades_mode_check;

alter table public.strategy_shadow_trades
  add constraint strategy_shadow_trades_mode_check
  check (mode in ('LEGACY', 'RAW', 'LIVE-MIRROR'));

-- Replace the previous uniqueness scope so RAW and LIVE-MIRROR can store the
-- same trade_key without colliding. Keep account/symbol/strategy isolation.
alter table public.strategy_shadow_trades
  drop constraint if exists strategy_shadow_trades_account_id_symbol_strategy_trade_key_key;

alter table public.strategy_shadow_trades
  drop constraint if exists strategy_shadow_trades_account_symbol_strategy_trade_key_key;

create unique index if not exists strategy_shadow_trades_mode_trade_key_uidx
  on public.strategy_shadow_trades (account_id, symbol, strategy, mode, trade_key);

create index if not exists strategy_shadow_trades_account_mode_close_idx
  on public.strategy_shadow_trades (account_id, mode, close_time desc);

create index if not exists strategy_shadow_trades_user_mode_close_idx
  on public.strategy_shadow_trades (user_id, mode, close_time desc);

comment on column public.strategy_shadow_trades.mode is
  'Simulation provenance: LEGACY (pre-mode rows), RAW (reference parameters), or LIVE-MIRROR (account live parameters and gates).';

commit;
