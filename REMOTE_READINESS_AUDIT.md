# IMARA Remote Readiness Audit — 2026-12-08

## Scope and safety boundary

This audit is limited to repository and Supabase work possible without the user's PC.
No account configuration, MT5 credentials, account risk policy, trading switch, kill switch,
or live order was changed. The two local account JSON files remain untouched by the
deployment script. The script now reads and validates their safety flags and aborts if
they are not already safe.

The working branch is \`feature/pair-strategy-risk-eurjpy\`. Do not merge this branch to
\`main\` as part of this audit.

## Completed remotely

- Wick replay opening-gap priority fix merged in PR #27.
- FONDA per-symbol consumer support for XAUUSD, EURUSD, GBPUSD and USDJPY merged in PR #29.
- Python replay/optimizer and Flutter validation have passed on the working branch.
- The two-command local update/deploy script is present at repository root.
- Deployment script is read-only for both \`imara_params.json\` files: it verifies login,
  server, account UUID, required secrets and pre-existing safe execution flags; it does not
  rewrite or back up either JSON file.
- FONDA Telegram recap now includes all four instruments and reports the oldest score age
  rather than the youngest score age.
- Regression test added for four-instrument recap coverage and oldest-score freshness.

## FONDA interpretation and current data

Important distinction: \`fonda_auto.final_scores\` is the macro pillar output on a
-100..+100 scale. \`fonda_scores.final_score\` is the fused instrument score on a
-1..+1 scale. They are different stages, not duplicate fields that must match.

Latest observed publication:
- Generated: 2026-12-08 12:22:12 UTC
- Engine: FONDA-IMARA-1.3.1
- Quality: PARTIAL
- ECB yield source returned HTTP 503.
- Macro coverage: USD 60%, Gold 60%, EUR 20%, GBP 35%, JPY 35%.
- Consequently EUR/GBP/JPY macro legs are unavailable under the engine's coverage
  threshold. Their current published instrument rows contain technical-only partial
  scores. XAUUSD has both macro and technical components and a fused score of +0.10.

The bot currently permits a valid PARTIAL fused score, including a technical-only score
when the macro leg is unavailable. This matches the current engine's documented fallback.
The global quality and per-instrument availability must remain visible; a PARTIAL score
must not be described as a complete macro confirmation.

The FONDA GitHub Actions workflow is active and scheduled every 15 minutes. The latest
observed scheduled run completed successfully at 12:21 UTC. The database had no later
publication at the time of this audit, so the next live run must be checked before
depending on fresh FONDA data.

## Supabase findings

- RLS is enabled on accounts, app_settings, FONDA tables, mt5_account_policies, trades,
  strategy_states, strategy_optimizer_proposals, strategy_shadow_trades and strategy_events.
- User-facing policies inspected are scoped to \`auth.uid() = user_id\`; optimizer proposal
  review only allows a pending proposal to become accepted or rejected.
- The two account policies were inspected but intentionally not modified.
- Operational tables currently contain zero rows for strategy states, optimizer proposals,
  shadow trades and strategy events. This is expected until the local MT5 bot runs its
  warm-up, publishes its initial governor state and starts its shadow-trade sync.
- 119 historical trade rows lack initial_sl, risk_amount and r_multiple. All 119 lack all
  three fields. Five rows have entry_price and a current sl, but a current/trailing SL is
  not reliable evidence of the original stop. No automatic backfill was performed.

## Remaining work that cannot be completed without local MT5 data

1. Run the bot's 60-day optimizer against broker-specific MT5 candles. GitHub-hosted CI
   does not have the user's MT5 terminal or broker history, so it cannot produce valid
   broker-specific candidate proposals.
2. Confirm spread, commission and slippage assumptions against each broker's symbol
   specifications and actual account commission schedule. Defaults are zero and must
   not be guessed.
3. Run each account in signal/shadow mode, confirm FONDA freshness, MT5 symbol mapping,
   quote availability, history warm-up, and Supabase publication.
4. Verify live_positions, trade_events, strategy_states, strategy_shadow_trades and
   optimizer proposal round-trips from the actual local processes.
5. Verify the app can review/reject/accept proposals and that accepted parameters apply
   only after the relevant position is closed.
6. Only after these checks, consider a separately approved demo execution test. No real
   trading activation is part of this remote audit.

## Explicit non-actions

- No changes to the BlackBull DEMO or The5ers 25K account configurations.
- No changes to risk limits, symbol allowlists, strategy allowlists, or account policies.
- No enabling of real/demo execution.
- No Supabase backfill of unknown historical risk fields.
- No merge into \`main\`.
