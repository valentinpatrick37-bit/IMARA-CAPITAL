# IMARA Capital — Phase 2 development package

This is an additive update. Keep the complete Phase 1 Flutter app and the original `supabase/schema.sql`.
The Phase 2 migration adds tables; it does not replace Phase 1 tables.

## Current Phase 2.2 contents

### TradeSync MT5
- Multiple MT5 accounts can be registered under one IMARA owner, identified by exact MT5 login + server.
- One hashed terminal token authenticates the terminal; it is never stored in plaintext in Supabase.
- EA synchronizes open positions and closed position history (default lookback: 90 days).
- Closed positions aggregate entry/exit deals, volume, commission, swap and profit by MT5 position identifier.
- API upserts on `user_id,fingerprint`; repeated syncs update the same position rather than creating duplicates.
- Balance, equity, margin and free margin snapshots are stored per account.
- R multiple is calculated only where the EA can determine a stop-risk amount. If the initial SL cannot be recovered, risk and R are zero/unavailable rather than guessed.

### Fonda
- Weighted USD/EUR/GOLD scoring preserves the Phase 1 formula and score range.
- FRED adapter retrieves raw observations for US 2Y, 10Y, 10Y real yield, CPI, unemployment and payroll series.
- Raw observations are not silently converted into directional scores. Each score needs a timestamped source and an explicit interpretation rule.
- Automatic EU source ingestion, event calendar synchronization, report scheduling and Telegram delivery are not included yet.

### TradeSync Execution — guarded demo build
- Added `mt5/TradeSyncExecution.mq5`; it is separate from the telemetry-only `TradeSync.mq5` and does not replace it.
- Approved default hard limits: 0.50% risk per trade, 2.00% daily equity loss, 4.00% equity drawdown from high-watermark, maximum 5 simultaneous account positions, and XAUUSD/EURUSD/GBPUSD/USDJPY/EURJPY. Account-specific policy can apply stricter values.
- The EA calculates volume from `OrderCalcProfit` in account currency and rounds volume DOWN to the broker's volume step. It rejects an order if the broker minimum lot would exceed the risk budget.
- Every market order requires SL and TP, correct side geometry, valid broker stop distance, an available quote, and spread below the configured ceiling.
- Execution is blocked unless all gates pass: EA execution switch ON, emergency kill switch OFF, actual MT5 account mode DEMO, account registered to the terminal owner, account type `demo` in IMARA, and privileged server-side demo-test approval.
- The server claims one unexpired command atomically using PostgreSQL `FOR UPDATE SKIP LOCKED`; acknowledgements are bound to the same owner and MT5 login/server. A terminal global-variable guard prevents replay of an already processed command ID.
- Only `OPEN_MARKET` is implemented in this increment. Modify-SL/TP, close-position, news/session filters, and automatic daily baseline rollover are deliberately not enabled.
- Daily start equity and equity high-watermark must be entered from verified account records in the EA inputs. If either is zero, execution is blocked. Update these baselines at the start of each broker trading day and maintain the high-watermark; do not estimate them.
- The database approval record defaults to false and has no authenticated-user write policy. A privileged operator must record demo test evidence and approve the specific demo account after the mandatory test protocol below.
- **Live execution is hard-blocked** by the EA's account-mode check. This build is for controlled demo validation only.

## 1. Supabase migration
Run `supabase/phase2_migration.sql` in Supabase SQL Editor after the existing Phase 1 `supabase/schema.sql`.
Do not delete, rename or replace any Phase 1 table.

## 2. Start the API locally (development only)
```powershell
cd phase2/backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```
Fill `.env`:
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY` (server only; never put in the EA, Flutter app or GitHub APK secrets)
- optional `FRED_API_KEY`

Then start:
```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
For MT5 on another computer, deploy the API behind HTTPS on a reachable host. Do not expose the local development server directly to the public internet.

## 3. Create a terminal token
From `phase2/backend` with the `.env` loaded:
```powershell
$env:PYTHONPATH="."
python scripts/create_terminal_token.py --user-id YOUR_SUPABASE_AUTH_USER_UUID --label "FTMO MT5"
```
Copy the generated token immediately. Supabase stores only its SHA-256 hash. To revoke it, set `enabled=false` on its `mt5_terminal_tokens` row.

## 4. Register each MT5 account in the app
In IMARA → Plus → Comptes, create one account per MT5 login:
- Name (e.g. FTMO 100K)
- Broker / prop firm
- MT5 Login
- Exact MT5 Server name (case-sensitive)
- Account type and currency

A single owner token can synchronize only accounts registered to that same owner. The API resolves the MT5 login/server pair before writing data.

## 5. Configure and run the EAs
Compile `phase2/mt5/TradeSync.mq5` in MetaEditor for telemetry. Compile `phase2/mt5/TradeSyncExecution.mq5` separately for the guarded demo execution test. Do not attach both to the same chart unless you intentionally want both telemetry and execution polling. Attach one EA instance per MT5 terminal:
- Set `InpApiBase` to the HTTPS API URL without a trailing slash.
- Set `InpTerminalToken` to the token created above.
- Set `InpSyncSeconds` (minimum 10 seconds).
- Set `InpHistoryDays` (default 90).
- In MT5 → Tools → Options → Expert Advisors, allow WebRequest to the API host.

For the execution EA, set `InpApiBase` and `InpTerminalToken`, keep `InpAllowExecution=false` and `InpEmergencyKillSwitch=true` initially, and configure the verified `InpDayStartEquity` and `InpEquityHighWatermark`. The EA also hard-checks the approved 0.50/2/4/5 limits, actual MT5 DEMO mode, symbol allowlist, SL/TP, spread and volume risk. Server-side demo approval is required before the command endpoint will release any command.

## 6. Fonda scoring
`POST /v1/fonda/score` accepts the same `pillars` structure as Phase 1:
- USD: Fed 30, inflation 20, labor 20, yields 20, risk 10.
- EUR: ECB 30, HICP 20, growth 20, spread 20, risk 10.
- Gold: real yields 35, USD 25, haven 20, flows 10, central banks 10.
XAUUSD = Gold score; EURUSD = (EUR - USD) / 2.

## 7. Mandatory demo test gate
1. Run all Python tests and compile both EAs in MetaEditor with zero errors/warnings that affect execution.
2. Use a separate MT5 demo account registered in IMARA with account type exactly `demo`. Never use a live or prop account for this sign-off.
3. Keep `InpAllowExecution=false` and `InpEmergencyKillSwitch=true`; verify that a queued command is not executed.
4. On demo only, enable the execution switch and disable the kill switch. Verify one small valid trade, correct SL/TP, calculated volume, and actual loss-at-SL not above 0.50% of balance.
5. Verify rejection cases: unsupported symbol, missing SL/TP, invalid SL/TP direction, spread above limit, insufficient volume for minimum lot, sixth simultaneous position, daily equity loss at/over 2%, drawdown at/over 4%, live-account mode, duplicate command ID, expired queued command, and unapproved demo account.
6. Verify that the terminal acknowledges success/rejection and that the same command cannot execute twice after restart. Test network interruption around order submission; ambiguous outcomes must be investigated manually, never auto-retried.
7. Record test evidence, account ID, terminal build, broker server, date/time and outcomes. Only then may a privileged operator set `mt5_execution_approvals.demo_tests_passed=true` for that demo account.
8. Keep live execution disabled. The current EA explicitly rejects non-demo accounts.

```powershell
cd phase2/backend
pip install -r requirements.txt
$env:PYTHONPATH="."
pytest -q
```

## Known validation boundary
Python policy tests and syntax compilation are run in this build environment. MetaTrader's compiler and a broker-connected MT5 terminal are not available here. Therefore this package is **not yet demo-tested or production-certified**; MetaEditor compilation and the full demo test gate above remain mandatory. The EA's manual daily/high-watermark baselines require operational discipline and will be replaced by an audited server-side equity baseline service in a later increment.


## Phase 2.2.1 — Réglages TradeSync Execution depuis l'application

L'onglet **Plus > Configuration > TradeSync Execution** permet maintenant de modifier :
- risque maximal par trade (plage UI/API : 0,01 à 2,00 %) ;
- perte quotidienne maximale (0,01 à 10,00 %) ;
- drawdown maximal (0,01 à 20,00 %) ;
- nombre de positions simultanées (1 à 20) ;
- sous-ensemble des symboles autorisés parmi XAUUSD, EURUSD, GBPUSD et USDJPY ;
- autorisation distante des nouvelles exécutions démo et kill switch.

Les réglages sont sauvegardés dans `mt5_account_policies.policy (JSONB), scoped to the exact registered MT5 account`. L'EA authentifié appelle `/v1/tradesync/execution-config` pour récupérer la politique du propriétaire et du compte MT5 exacts. En cas d'indisponibilité ou de paramètres invalides, l'EA bloque les nouvelles exécutions (fail-closed). Le verrou local `InpAllowExecution=false`, le kill switch local, le compte démo et l'approbation serveur restent obligatoires : l'application ne peut pas activer un compte live.

Les plafonds de saisie sont des limites techniques de configuration, pas une recommandation de risque. Toute modification doit être retestée sur compte démo avant utilisation. La politique SQL de la file de commandes conserve son allowlist stricte des quatre instruments.


## Phase 2.2.2 — Pair-level strategy and risk controls

The **Plus → Configuration → TradeSync Execution** screen now exposes account-scoped controls for five instruments: XAUUSD, EURUSD, GBPUSD, USDJPY and EURJPY.

For each instrument:
- Select **AUTO** to preserve the bot's historical routing; **OFF** to block new entries for that symbol; or one of EMA Pullback, Asian reintegration, Asian breakout or Wick Impulse.
- Set an independent risk percentage for each of the four strategies. A blank field inherits that strategy's account-level default.
- The effective trade risk is always capped by the account-level risk ceiling and the bot's local account risk setting. Pair-level values cannot raise either ceiling.
- The existing account-level strategy ON/OFF switches remain an additional execution gate.

The app persists `symbol_strategies` and `risk_by_symbol_strategy_pct` inside the account's `mt5_account_policies.policy` JSONB. The authenticated API validates the symbol/mode/risk maps and returns them through the account-specific execution-config endpoint. The Python bot resolves broker symbol suffixes (for example `EURJPY.a`) to the base symbol before applying the selection. Missing pair settings default to AUTO and inherit existing risk behaviour for backwards compatibility.

**Important:** the app's allowed-symbol list and the bot's local scan list are separate controls. To make EURJPY generate signals, add it to the `symbols` value in each local `imara_params.json` used by the BlackBull and The5ers bot instances. This does not enable execution by itself: account allowlists, strategy switches, risk checks, the kill switch, and broker/account protections continue to apply.

FONDA remains a separate macro component. The pair-level routing/risk change does not add JPY/GBP macro interpretation or connect new FONDA gates to entries. Those integrations remain a separate increment.

The guarded `TradeSyncExecution.mq5` command consumer also receives flattened per-pair fields from the authenticated execution-config endpoint. It rejects a queued command when its strategy does not match that instrument's AUTO/OFF/EMA/Asian/Wick selection, when the account-level strategy switch is OFF, or when the effective pair/strategy risk exceeds the account-level risk ceiling. Broker suffixes are resolved against the configured base-symbol allowlist. These checks do not remove the EA's local execution switch, emergency kill switch, demo-only account restriction, approval gate, or manual equity-baseline requirements. The MQL5 changes still require MetaEditor compilation and demo-only validation before use.

### Windows bot installation

Use the repository's `IMARA_ENABLE_EURJPY.ps1` installer together with the updated BlackBull and The5ers Python bot files. It backs up the existing scripts/config JSON files, installs both bots into their separate folders, adds the broker symbol `EURJPY` to each local watchlist, writes the exact account IDs, and sets `remote_on=true` plus `rg_on=true`. The two account-specific policies remain isolated.

The installer prompts for a Supabase service-role key using hidden PowerShell input when a valid `SUPABASE_SERVICE_KEY` is not already present. It stores the key as a Windows user environment variable and leaves `supabase_service_key` blank in both bot JSON files. Protect that Windows account and do not commit, upload, or share the key. Start new bot processes after installation so they inherit the updated environment.

The installer does **not** modify either account's risk caps, strategy switches, or kill-switch values, and it does not enable execution. The current Supabase policies deliberately keep `execution_enabled=false`. Missing or unreadable remote policy remains fail-closed in the Python bot, so it blocks new entries until it receives an explicit valid account policy.
