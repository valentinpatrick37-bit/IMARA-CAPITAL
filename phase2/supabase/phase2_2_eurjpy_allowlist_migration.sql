-- Additive migration: enable EURJPY without weakening any existing execution guard.
-- Run once in Supabase SQL Editor after phase2_migration.sql on existing projects.
begin;

alter table public.mt5_account_policies
  alter column allowed_symbols
  set default array['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY']::text[];

alter table public.mt5_account_policies
  drop constraint if exists mt5_account_policies_symbols_check;

alter table public.mt5_account_policies
  add constraint mt5_account_policies_symbols_check
  check (
    cardinality(allowed_symbols) > 0
    and allowed_symbols <@ array['XAUUSD','EURUSD','GBPUSD','USDJPY','EURJPY']::text[]
  );

create or replace function public.imara_validate_execution_command()
returns trigger language plpgsql as $$
declare s text;
begin
  if new.command_type = 'OPEN_MARKET' then
    if not exists (
      select 1 from public.accounts a
      where a.id = new.account_id and a.user_id = new.user_id
    ) then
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

commit;
