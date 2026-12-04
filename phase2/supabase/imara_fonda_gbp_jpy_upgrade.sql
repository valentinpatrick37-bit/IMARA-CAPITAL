-- IMARA: FONDA GBP/JPY + active symbol universe upgrade.
-- Run AFTER schema.sql, phase2_migration.sql and fonda_unified_migration.sql.
-- Additive, idempotent; keeps all per-account risk values and execution switches.
-- EURJPY is deliberately excluded. If an account previously allowed only EURJPY,
-- its resulting allowlist becomes empty (fail-closed), not a different tradable pair.

begin;

-- Economic calendar: accept UK and Japan country codes from the central FONDA engine.
do $$
begin
  if to_regclass('public.calendar_events') is not null then
    execute 'alter table public.calendar_events drop constraint if exists calendar_events_country_check';
    execute 'alter table public.calendar_events add constraint calendar_events_country_check check (country in (''US'',''EU'',''GB'',''JP''))';
  end if;
end $$;

-- Manual macro observations: allow separate GBP and JPY pillars.
do $$
begin
  if to_regclass('public.fonda_observations') is not null then
    execute 'alter table public.fonda_observations drop constraint if exists fonda_observations_asset_check';
    execute 'alter table public.fonda_observations add constraint fonda_observations_asset_check check (asset in (''usd'',''eur'',''gold'',''gbp'',''jpy''))';
  end if;
end $$;

-- Shared final FONDA table: accept the four active markets only.
do $$
begin
  if to_regclass('public.fonda_scores') is not null then
    execute 'alter table public.fonda_scores drop constraint if exists fonda_scores_symbol_check';
    execute 'alter table public.fonda_scores add constraint fonda_scores_symbol_check check (symbol in (''XAUUSD'',''EURUSD'',''GBPUSD'',''USDJPY''))';
  end if;
end $$;

-- Modern per-account policy schema: remove EURJPY but retain every other setting.
do $$
begin
  if to_regclass('public.mt5_account_policies') is not null
     and exists (
       select 1 from information_schema.columns
       where table_schema='public' and table_name='mt5_account_policies' and column_name='allowed_symbols'
     ) then
    execute 'alter table public.mt5_account_policies alter column allowed_symbols set default array[''XAUUSD'',''EURUSD'',''GBPUSD'',''USDJPY'']::text[]';
    execute 'update public.mt5_account_policies set allowed_symbols = array_remove(allowed_symbols, ''EURJPY'') where ''EURJPY'' = any(allowed_symbols)';
    execute 'alter table public.mt5_account_policies drop constraint if exists mt5_account_policies_symbols_check';
    -- Empty is allowed deliberately: an account that had only EURJPY is blocked, not broadened.
    execute 'alter table public.mt5_account_policies add constraint mt5_account_policies_symbols_check check (allowed_symbols <@ array[''XAUUSD'',''EURUSD'',''GBPUSD'',''USDJPY'']::text[])';
  end if;
end $$;

-- Legacy JSONB policy schema: strip EURJPY from the allowlist and per-pair maps.
-- Keep other account settings and strategy/risk overrides unchanged.
do $$
begin
  if to_regclass('public.mt5_account_policies') is not null
     and exists (
       select 1 from information_schema.columns
       where table_schema='public' and table_name='mt5_account_policies' and column_name='policy'
     ) then
    execute $q$
      update public.mt5_account_policies p
      set policy =
        case
          when p.policy is null then p.policy
          else
            jsonb_set(
              jsonb_set(
                jsonb_set(
                  coalesce(p.policy, '{}'::jsonb),
                  '{allowed_symbols}',
                  case
                    when jsonb_typeof(p.policy->'allowed_symbols') = 'array' then
                      coalesce((
                        select jsonb_agg(to_jsonb(v.symbol) order by v.symbol)
                        from (
                          select distinct symbol
                          from jsonb_array_elements_text(p.policy->'allowed_symbols') as x(symbol)
                          where symbol in ('XAUUSD','EURUSD','GBPUSD','USDJPY')
                        ) v
                      ), '[]'::jsonb)
                    else coalesce(p.policy->'allowed_symbols', '[]'::jsonb)
                  end,
                  true
                ),
                '{symbol_strategies}',
                case
                  when jsonb_typeof(p.policy->'symbol_strategies') = 'object' then
                    coalesce((
                      select jsonb_object_agg(key, value)
                      from jsonb_each(p.policy->'symbol_strategies') as x(key, value)
                      where key in ('XAUUSD','EURUSD','GBPUSD','USDJPY')
                    ), '{}'::jsonb)
                  else coalesce(p.policy->'symbol_strategies', '{}'::jsonb)
                end,
                true
              ),
              '{risk_by_symbol_strategy_pct}',
              case
                when jsonb_typeof(p.policy->'risk_by_symbol_strategy_pct') = 'object' then
                  coalesce((
                    select jsonb_object_agg(key, value)
                    from jsonb_each(p.policy->'risk_by_symbol_strategy_pct') as x(key, value)
                    where key in ('XAUUSD','EURUSD','GBPUSD','USDJPY')
                  ), '{}'::jsonb)
                else coalesce(p.policy->'risk_by_symbol_strategy_pct', '{}'::jsonb)
              end,
              true
            )
        end
      where p.policy is not null;
    $q$;
  end if;
end $$;

-- Also clean the active per-account policy JSONB used by the MT5 bot.
-- Stale EURJPY-only allowlists become [] and the bot treats [] as no trading.
do $$
begin
  if to_regclass('public.app_settings') is not null then
    execute $q$
      update public.app_settings s
      set data = jsonb_set(
        coalesce(s.data, '{}'::jsonb),
        '{execution_policy_by_account}',
        coalesce((
          select jsonb_object_agg(ap.account_id, c3.policy)
          from jsonb_each(s.data->'execution_policy_by_account') as ap(account_id, policy)
          cross join lateral (
            select case
              when ap.policy ? 'allowed_symbols'
                   and jsonb_typeof(ap.policy->'allowed_symbols') = 'array'
              then jsonb_set(
                ap.policy,
                '{allowed_symbols}',
                coalesce((
                  select jsonb_agg(to_jsonb(x.symbol) order by x.symbol)
                  from (
                    select distinct symbol
                    from jsonb_array_elements_text(ap.policy->'allowed_symbols') as e(symbol)
                    where symbol in ('XAUUSD','EURUSD','GBPUSD','USDJPY')
                  ) x
                ), '[]'::jsonb),
                true
              )
              else ap.policy
            end as policy
          ) c1
          cross join lateral (
            select case
              when ap.policy ? 'symbol_strategies'
                   and jsonb_typeof(ap.policy->'symbol_strategies') = 'object'
              then jsonb_set(
                c1.policy,
                '{symbol_strategies}',
                coalesce((
                  select jsonb_object_agg(k, v)
                  from jsonb_each(ap.policy->'symbol_strategies') as e(k, v)
                  where k in ('XAUUSD','EURUSD','GBPUSD','USDJPY')
                ), '{}'::jsonb),
                true
              )
              else c1.policy
            end as policy
          ) c2
          cross join lateral (
            select case
              when ap.policy ? 'risk_by_symbol_strategy_pct'
                   and jsonb_typeof(ap.policy->'risk_by_symbol_strategy_pct') = 'object'
              then jsonb_set(
                c2.policy,
                '{risk_by_symbol_strategy_pct}',
                coalesce((
                  select jsonb_object_agg(k, v)
                  from jsonb_each(ap.policy->'risk_by_symbol_strategy_pct') as e(k, v)
                  where k in ('XAUUSD','EURUSD','GBPUSD','USDJPY')
                ), '{}'::jsonb),
                true
              )
              else c2.policy
            end as policy
          ) c3
        ), '{}'::jsonb),
        true
      )
      where jsonb_typeof(s.data->'execution_policy_by_account') = 'object';
    $q$;
  end if;
end $$;

commit;
