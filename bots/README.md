# IMARA Live Sync Python bot

The same bot source must run as two separate processes, each in its own local folder with its own `imara_params.json`, MT5 terminal and persistent state file. Do not share `imara_params.json` or `imara_live_state.json` between accounts.

## Safe starter configs

- `config.blackbull_demo.example.json` -> MT5 929343 / `BlackBullMarkets-Demo`
- `config.the5ers_25k.example.json` -> MT5 26917887 / `FivePercentOnline-Real`

Copy the appropriate example to `imara_params.json` in each bot's local folder, then fill in the MT5 password and `supabase_service_key` locally. Keep those credentials out of GitHub. The templates deliberately set `execute_trades=false`, `rg_trading_on=false`, `rg_kill_switch=true` and `rg_allow_real=false`.

`imara_bot_remote_switches_fixed.py` is the canonical updated bot source. Copy it into each account's separate local folder and rename it to `imara_bot.py` if your launcher expects that filename. Each process must have a different `rg_account_id`, parameters file, state file and MT5 terminal.

`remote_on=true` reads the corresponding account policy from `mt5_account_policies` and the global strategy toggles from `app_settings`. `sync_on=true` publishes positions and trade events to the separate live-sync tables.

The service-role key is a server secret. Never place it in Flutter, Android resources, source control, or a public release build.

Run the simulation tests from the repository root with:

```powershell
python bots/test_riskguard.py
```