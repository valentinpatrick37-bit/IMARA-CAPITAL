-- IMARA: additive EURJPY allowlist update.
-- Keep all existing per-account risk, strategy, execution and kill-switch values unchanged.
-- Pair strategy/risk overrides are stored as keys in the existing policy JSONB object.

alter table public.mt5_account_policies
  alter column policy set default
  '{"risk_per_trade_pct":0.50,"max_daily_loss_pct":2.00,"max_drawdown_pct":4.00,"max_simultaneous_positions":5,"max_open_risk_pct":2.00,"allowed_symbols":["XAUUSD","EURUSD","GBPUSD","USDJPY","EURJPY"],"execution_enabled":false,"kill_switch":true}'::jsonb;

update public.mt5_account_policies p
set policy = jsonb_set(
      coalesce(p.policy, '{}'::jsonb),
      '{allowed_symbols}',
      (
        select jsonb_agg(to_jsonb(symbol) order by symbol)
        from (
          select distinct symbol
          from jsonb_array_elements_text(
            case
              when jsonb_typeof(coalesce(p.policy->'allowed_symbols', '[]'::jsonb)) = 'array'
                then coalesce(p.policy->'allowed_symbols', '[]'::jsonb)
              else '[]'::jsonb
            end
          ) as existing(symbol)
          union
          select 'EURJPY'
        ) as allowed
      ),
      true
    ),
    updated_at = now()
where p.policy is not null;
