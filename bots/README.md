# IMARA Live Sync Python bot

The same bot source must run as two separate processes, each in its own local folder with its own `imara_params.json`, MT5 terminal and persistent state file. Do not share `imara_params.json` or `imara_live_state.json` between accounts.

## Safe starter configs

- `config.blackbull_demo.example.json` -> MT5 929343 / `BlackBullMarkets-Demo`
- `config.the5ers_25k.example.json` -> MT5 26917887 / `FivePercentOnline-Real`

Copy the appropriate example to `imara_params.json` in each bot's local folder, then fill in the MT5 password and `supabase_service_key` locally. The examples start with the four active markets `XAUUSD,EURUSD,GBPUSD,USDJPY`; verify the broker's exact symbol names/suffixes before enabling execution. Keep those credentials out of GitHub. The templates deliberately set `execute_trades=false`, `rg_trading_on=false`, `rg_kill_switch=true` and `rg_allow_real=false`.

`imara_bot_remote_switches_fixed.py` is the BlackBull/default account variant. `imara_bot_the5ers_account_guard.py` is built from the same engine and includes an additional fail-closed check of the The5ers MT5 login and server (`26917887` / `FivePercentOnline-Real`). Use the matching file in each account's separate local folder and rename it to `imara_bot.py` if your launcher expects that filename. Both variants support per-symbol strategy routing, per-symbol/per-strategy risk, the same central FONDA scores and the same four-symbol universe. Each process must have a different `rg_account_id`, parameters file, state file and MT5 terminal.

`remote_on=true` reads the corresponding account policy from `mt5_account_policies` and the global strategy toggles from `app_settings`. `sync_on=true` publishes positions and trade events to the separate live-sync tables.

## Shared FONDA

Both account processes must use the same `supabase_url`, `supabase_user_id`, and locally stored `supabase_service_key`. The two `rg_account_id` values remain different. FONDA reads `fonda_scores`, `fonda_auto` and `calendar_events`; it no longer calculates direction from broker-specific `USDX`, `EURUSD` or US10Y symbols. The central 40% technical component preserves the original bot H4 formula (EMA20/EMA50 + ATR14) and uses shared, broker-independent BiQuote candles: DXY for XAUUSD/USD context, EURUSD for the EURUSD context, and direct GBPUSD / USDJPY H4 series for those two pairs. All four final scores are published centrally and reused by both accounts.

The central workflow `.github/workflows/fonda.yml` publishes every 30 minutes. Automated snapshots go to `fonda_auto` and final 60/40 records to `fonda_scores`; `fonda_reports` is reserved for manual app recaps and is never overwritten by the scheduled engine. Each manual recap includes `manual_touched`, so an explicitly selected zero counts as a neutral manual judgement while an untouched zero default contributes no macro coverage. Before enabling this FONDA release on an existing Supabase project, run `phase2/supabase/imara_fonda_gbp_jpy_upgrade.sql` once after the base schema migrations. It updates the country and symbol constraints, permits GBP/JPY observations, cleans any stale EURJPY allowlist/pair maps, and keeps an EURJPY-only account policy fail-closed. Confirm that GitHub Actions secrets `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_USER_ID` and `FRED_API_KEY` are configured. If the central score is missing or older than 45 minutes, the FONDA gate blocks new entries when enabled. Existing open positions continue to be managed by the bot.

The service-role credential is a server secret. The bot supports legacy JWT-based `service_role` keys with `apikey` + `Authorization: Bearer`, and newer opaque `sb_secret_` keys with the `apikey` header only (never send an `sb_secret_` key as a Bearer token). Never place any privileged credential in Flutter, Android resources, source control, or a public release build.

Run the simulation tests from the repository root with:

```powershell
python bots/test_riskguard.py
```