-- Add account-level aggregate open-risk cap used by TradeSync policy.
alter table public.mt5_account_policies
  add column if not exists max_open_risk_pct numeric(5,2) not null default 2.00
  check (max_open_risk_pct > 0 and max_open_risk_pct <= 10);
