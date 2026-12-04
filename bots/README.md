# IMARA Live Sync Python bot

The same bot source must run as two separate processes, each in its own local folder with its own `imara_params.json`, MT5 terminal and persistent state file. Do not share `imara_params.json` or `imara_live_state.json` between accounts.

## Safe starter configs

- `config.blackbull_demo.example.json` -> MT5 929343 / `BlackBullMarkets-Demo`
- `config.the5ers_25k.example.json` -> MT5 26917887 / `FivePercentOnline-Real`

Copy the appropriate example to `imara_params.json` in each bot's local folder, then fill in the MT5 password and `supabase_service_key` locally. Keep those credentials out of GitHub. The templates deliberately set `execute_trades=false`, `rg_trading_on=false`, `rg_kill_switch=true` and `rg_allow_real=false`.

`imara_bot_remote_switches_fixed.py` is the canonical updated bot source. Copy it into each account's separate local folder and rename it to `imara_bot.py` if your launcher expects that filename. Each process must have a different `rg_account_id`, parameters file, state file and MT5 terminal.

`remote_on=true` reads the corresponding account policy from `mt5_account_policies` and the global strategy toggles from `app_settings`. `sync_on=true` publishes positions and trade events to the separate live-sync tables.

## Shared FONDA

Both account processes must use the same `supabase_url`, `supabase_user_id`, and locally stored `supabase_service_key`. The two `rg_account_id` values remain different. FONDA reads `fonda_scores`, `fonda_auto` and `calendar_events`; it no longer calculates direction from broker-specific `USDX`, `EURUSD` or US10Y symbols. The central 40% technical component preserves the original bot H4 formula (EMA20/EMA50 + ATR14), calculated once from shared BiQuote DXY/EURUSD H4 candles and reused by both accounts.

The central workflow `.github/workflows/fonda.yml` publishes every 30 minutes. Automated snapshots go to `fonda_auto` and final 60/40 records to `fonda_scores`; `fonda_reports` is reserved for manual app recaps and is never overwritten by the scheduled engine. Each manual recap includes `manual_touched`, so an explicitly selected zero counts as a neutral manual judgement while an untouched zero default contributes no macro coverage. Confirm that GitHub Actions secrets `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_USER_ID` and `FRED_API_KEY` are configured. If the central score is missing or older than 45 minutes, the FONDA gate blocks new entries when enabled. Existing open positions continue to be managed by the bot.

The service-role key is a server secret. Never place it in Flutter, Android resources, source control, or a public release build.

Run the simulation tests from the repository root with:

```powershell
python bots/test_riskguard.py
```

## Matrice de stratégies par paire

`mt5_account_policies.policy.pair_strategies` est une matrice par compte et par symbole. Chaque paire porte les quatre règles `ema`, `asian_reint`, `asian_brk`, `wick`, chacune avec `enabled` et `risk_pct`. Après enregistrement de la matrice, une paire ou stratégie absente est bloquée. Avant l'enregistrement de la première matrice, le bot conserve le comportement de stratégie historique par compte.

Le risque est borné côté bot par le minimum entre le risque pair/stratégie et le risque global `risk_per_trade_pct` du compte. Le MQL5 bridge reçoit la même matrice sérialisée dans `pair_strategy_rules_csv` et applique le même plafond. Les allowlists restent indépendantes : ajouter un symbole à la matrice ne l'autorise pas si `allowed_symbols` ne le contient pas.

Le bot charge à chaud les symboles ajoutés à l'allowlist, en résolvant les suffixes broker et en mettant en cache le nom MT5 réel. EURJPY est pris en charge dans l'univers, mais n'est pas autorisé dans les comptes existants tant qu'il n'est pas coché dans l'app.

## Trades en cours

L'app lit les deux producteurs de positions : `open_positions` (TradeSync API) et `live_positions` (publisher Python). Les positions identiques sont dédupliquées par compte + ticket, et la ligne `live_positions` est prioritaire pour le prix courant. Le JWT Supabase est vérifié/renouvelé avant l'abonnement Realtime et au retour de l'app au premier plan ; un repli REST recharge positions et événements toutes les 15 secondes si le WebSocket Realtime est indisponible.

Realtime publication/RLS tables must remain enabled for `live_positions` and `trade_events`.
