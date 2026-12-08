# IMARA Live Sync Python bot

The same bot source must run as two separate processes, each in its own local folder with its own `imara_params.json`, MT5 terminal and persistent state file. Do not share `imara_params.json` or `imara_live_state.json` between accounts.

## Safe starter configs

- `config.blackbull_demo.example.json` -> MT5 929343 / `BlackBullMarkets-Demo`
- `config.the5ers_25k.example.json` -> MT5 26917887 / `FivePercentOnline-Real`

Copy the appropriate example to `imara_params.json` in each bot's local folder, then fill in the MT5 password and `supabase_service_key` locally. Keep those credentials out of GitHub. The templates deliberately set `execute_trades=false`, `rg_trading_on=false`, `rg_kill_switch=true` and `rg_allow_real=false`.

`imara_bot_remote_switches_fixed.py` is the canonical updated bot source. Copy it into each account's separate local folder and rename it to `imara_bot.py` if your launcher expects that filename. Each process must have a different `rg_account_id`, parameters file, state file and MT5 terminal.

`remote_on=true` reads the corresponding account policy from `mt5_account_policies` and the global strategy toggles from `app_settings`. `sync_on=true` publishes positions and trade events to the separate live-sync tables.

## Shared FONDA

Both account processes must use the same `supabase_url`, `supabase_user_id`, and locally stored `supabase_service_key`. The two `rg_account_id` values remain different. FONDA reads `fonda_scores`, `fonda_auto` and `calendar_events`; it no longer calculates direction from broker-specific `USDX`, `EURUSD` or US10Y symbols. The central 40% technical component preserves the original bot H4 formula (EMA20/EMA50 + ATR14), calculated once from shared BiQuote DXY/EURUSD H4 candles and reused by both accounts. Current directional assets remain GOLD, EUR and USD only; FONDA does not yet score JPY or GBP, so Yen/GBP pairs are not macro-filtered until those pillars and sources are implemented.

The central workflow `.github/workflows/fonda.yml` publishes every 30 minutes. Automated snapshots go to `fonda_auto` and final 60/40 records to `fonda_scores`; `fonda_reports` is reserved for manual app recaps and is never overwritten by the scheduled engine. Each manual recap includes `manual_touched`, so an explicitly selected zero counts as a neutral manual judgement while an untouched zero default contributes no macro coverage. Confirm that GitHub Actions secrets `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_USER_ID` and `FRED_API_KEY` are configured. If the central score is missing or older than 45 minutes, the FONDA gate blocks new entries when enabled. Existing open positions continue to be managed by the bot.

The service-role key is a server secret. Never place it in Flutter, Android resources, source control, or a public release build.

## Per-pair strategy and risk rules

The app stores `pair_rules` inside each account's `mt5_account_policies.policy`. Each configured pair can enable/disable EMA Pullback, Asian Reintegration, Asian Breakout and Wick independently, and set a risk percentage for each strategy. The bot selects the most-specific matching pair prefix, so a broker symbol such as `EURJPYm` matches the `EURJPY` rule. Pair/strategy risk is always capped by the account-level `risk_per_trade_pct`; pair switches cannot re-enable a strategy disabled for the account. A configured pair is loaded automatically only when it is also in `allowed_symbols` and the broker symbol resolves unambiguously. Add the exact broker symbol to the local `symbols` setting if the broker exposes multiple suffix variants.

EURJPY is included in the supported universe. FONDA coverage for JPY/GBP is a separate follow-on; the existing central scores still cover Gold, EUR and USD only.

Run the simulation tests from the repository root with:

```powershell
python bots/test_riskguard.py
```

## Broker-specific optimizer and adaptive strategy governor

The optimizer and governor are separate systems and are scoped to the MT5 account connected by this bot process. Run one process per terminal/account; The5ers and BlackBull therefore keep independent histories, spreads, commissions, proposals and governor states.

- On startup, the optimizer fetches closed MT5 bars directly (default 25,000 M5 bars); no CSV export is required.
- It evaluates EMA Pullback, Asian Reintegration, Asian Breakout and Wick Impulse independently for every configured symbol. The optimizer evaluates the latest 60 calendar days: the first 30 days are used for candidate selection and the latest 30 days are held out for validation. Trades crossing the train/validation boundary or closing outside the 60-day window are excluded. It only publishes a proposal when both segments have enough closed trades and the recent holdout remains positive.
- The candidate ranking considers net R, max drawdown in R, profit factor, recovery factor, expectancy and month-to-month dispersion. It is not a guarantee of future returns; review sample size and out-of-sample results before approval.
- MT5 historical spread is used when available. Set `optimizer_commission_per_lot` in the local `imara_params.json` to the broker's round-turn commission per lot in account currency. Set `optimizer_slippage_points` to the estimated execution slippage in broker points **per side**; the replay charges two sides (entry + exit). This is a scenario assumption, not measured historical slippage, and defaults to `0.0` until calibrated from actual fills. If MT5 history has no spread field, `wk_iSimSpread` is used as the points fallback. With commission and slippage both at zero, results still include the modeled spread only.
- Proposals are stored in `strategy_optimizer_proposals`. The user accepts or rejects them in **IMARA > Plus > Optimiseur & Gouverneur**. Accepted parameters are saved per account / symbol / strategy and apply to new signals; existing live positions keep their management snapshot.
- `optimizer_all_strategies=true` keeps all four strategies running in shadow simulation even when live execution is manually OFF or the governor suspends them. Shadow results are never sent as orders.
- The governor states are `ACTIVE`, `WATCH` (50% risk), `OFF` (0% new entries; shadow simulation continues) and `PROBATION` (25% risk). It uses rolling R expectancy, a one-sided CUSUM deterioration check, recent drawdown and post-suspension ghost trades with hysteresis. These are operational heuristics, not statistical guarantees.
- App control modes are `AUTO`, `ON` and `OFF`. Manual ON/OFF takes precedence over AUTO. The governor never closes or modifies an already-open position.
- Every closed ghost trade is persisted in `strategy_shadow_trades` and shown in the strategy center history; governor metrics remain broker/account/symbol/strategy scoped.
- Governor transitions and optimizer proposals are written to `strategy_events`; the mobile app listens to Supabase Realtime and displays local notifications while connected. If the app is fully terminated or Android suspends it, delivery is not guaranteed; Firebase push delivery requires separate Firebase project credentials and is not included in this branch.


## Démarrage isolé BlackBull + The5ers (observation uniquement)

Depuis la racine du dépôt, dans PowerShell :

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Prepare-IMARA-DualDemo.ps1
```

Le script crée `%USERPROFILE%\IMARA-Demo\BlackBull` et `%USERPROFILE%\IMARA-Demo\The5ers`, copie le moteur et crée un `imara_params.json` local par compte. Les deux fichiers restent hors du dépôt.

Avant lancement, renseigne localement dans chaque JSON :
- `mt5_password` : mot de passe investisseur/trader selon le besoin de connexion MT5 ;
- `mt5_path` : chemin complet vers le `terminal64.exe` de l'installation MT5 correspondante ;
- `supabase_service_key` : clé service-role uniquement si le processus doit publier/lire les tables nécessitant cette clé. Ne jamais la copier dans le dépôt.

Il faut deux installations MT5 distinctes et deux chemins `terminal64.exe` différents pour exécuter les deux profils simultanément sans conflit de session. Connecte chaque terminal au compte correspondant et vérifie que le terminal affiche bien le compte attendu.

Lance ensuite la validation sans démarrer les processus :

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Start-IMARA-DualDemo.ps1 -WhatIf
```

Si les deux contrôles passent, démarre les deux processus en observation :

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Start-IMARA-DualDemo.ps1
```

Le lanceur refuse de démarrer si le login/serveur ne correspond pas au profil, si un mot de passe ou un chemin MT5 manque, si les deux terminaux partagent le même chemin, ou si un seul verrou de sécurité n'est pas dans son état sûr : `execute_trades=false`, `rg_trading_on=false`, `rg_kill_switch=true`, `rg_allow_real=false`. Les logs sont écrits séparément dans chaque dossier.

**Limite importante :** le lancement en observation ne valide pas encore les commissions/slippage, la qualité de l'historique, les synchronisations Supabase ni la réception des données dans l'app. Le compte The5ers porte un nom de serveur contenant `Real` ; le moteur doit confirmer `ACCOUNT_TRADE_MODE_DEMO` à la connexion. Si MT5 le signale comme réel, arrête le processus et n'essaie pas de contourner le contrôle.
