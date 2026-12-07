from fastapi import FastAPI, Depends, HTTPException
from datetime import datetime, timezone, timedelta
from .db import db
from .security import resolve_terminal
from .schemas import SyncBatch, BackfillBatch, MacroObservation, ExecutionAck
from .fonda import build_report
from .execution_policy import build_execution_config

app = FastAPI(title="IMARA Capital API", version="2.0.0")

@app.get("/health")
def health():
    return {"status":"ok", "service":"imara-capital-api", "version":"2.0.0"}

@app.post("/v1/tradesync/sync")
def sync_trades(payload: SyncBatch, terminal=Depends(resolve_terminal)):
    client = db()
    owner = terminal["user_id"]
    accounts = client.table("accounts").select("id").eq("user_id", owner).eq("mt5_login", payload.mt5_login).eq("mt5_server", payload.mt5_server).execute().data
    if not accounts:
        raise HTTPException(404, "MT5 account not registered. Create the account in IMARA first.")
    account_id = accounts[0]["id"]
    rows = []
    seen_fingerprints = set()
    for t in payload.trades:
        if t.fingerprint in seen_fingerprints:
            raise HTTPException(422, f"Duplicate fingerprint in batch: {t.fingerprint}")
        seen_fingerprints.add(t.fingerprint)
        rows.append({
            "user_id":owner, "account_id":account_id, "fingerprint":t.fingerprint,
            "source":"mt5", "position_id":t.position_id, "symbol":t.symbol, "side":t.side,
            "volume":t.volume, "open_time":t.open_time.isoformat(),
            "close_time":t.close_time.isoformat() if t.close_time else None,
            "entry_price":t.entry_price, "exit_price":t.exit_price,
            "initial_sl":t.initial_sl, "sl":t.sl, "tp":t.tp,
            "commission":t.commission, "swap":t.swap, "profit":t.profit,
            "risk_amount":t.risk_amount, "r_multiple":t.r_multiple, "strategy":t.strategy
        })
    if rows:
        client.table("trades").upsert(rows, on_conflict="user_id,fingerprint").execute()

    # Replace the account's open-position snapshot atomically. position_id is unique
    # only within an MT5 account, so the database key is (account_id, position_id).
    open_rows = [row for row in rows if row["close_time"] is None]
    client.rpc("imara_replace_open_positions", {
        "p_user_id": owner,
        "p_account_id": account_id,
        "p_positions": open_rows
    }).execute()

    client.table("mt5_account_snapshots").insert({
        "user_id":owner, "account_id":account_id, "balance":payload.balance,
        "equity":payload.equity, "margin":payload.margin,
        "free_margin":payload.free_margin, "currency":payload.currency
    }).execute()
    client.table("mt5_terminal_tokens").update({"last_seen_at":datetime.now(timezone.utc).isoformat()}).eq("id", terminal["id"]).execute()
    return {"account_id":account_id, "received":len(rows), "upserted":len(rows),
            "balance":payload.balance, "equity":payload.equity, "currency":payload.currency}

@app.post("/v1/tradesync/backfill")
def import_backfill(payload: BackfillBatch, terminal=Depends(resolve_terminal)):
    """Import simulated Engine history; this route never sends or modifies orders."""
    client = db()
    owner = terminal["user_id"]
    accounts = client.table("accounts").select("id").eq("user_id", owner).eq(
        "mt5_login", payload.mt5_login
    ).eq("mt5_server", payload.mt5_server).execute().data
    if not accounts:
        raise HTTPException(404, "MT5 account not registered for this terminal owner")
    account_id = accounts[0]["id"]
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=payload.period_days)
    rows = []
    seen = set()
    for trade in payload.trades:
        if not trade.fingerprint.startswith("backfill:"):
            raise HTTPException(422, "Backfill fingerprints must start with 'backfill:'")
        if trade.fingerprint in seen:
            raise HTTPException(422, "Duplicate fingerprint in backfill batch")
        seen.add(trade.fingerprint)
        opened, closed = trade.open_time, trade.close_time
        if opened.tzinfo is None or closed.tzinfo is None:
            raise HTTPException(422, "Backfill timestamps must include timezone information")
        if closed < cutoff or closed > now or opened > now or closed < opened:
            raise HTTPException(422, "Backfill trade timestamp outside valid history window")
        rows.append({
            "user_id": owner, "account_id": account_id, "fingerprint": trade.fingerprint,
            "source": "backfill", "position_id": None, "symbol": trade.symbol,
            "side": trade.side, "strategy": trade.strategy, "volume": None,
            "open_time": opened.isoformat(), "close_time": closed.isoformat(),
            "entry_price": trade.entry_price, "exit_price": trade.exit_price,
            "initial_sl": trade.initial_sl, "sl": trade.initial_sl, "tp": None,
            "commission": 0, "swap": 0, "profit": 0,
            "risk_amount": trade.risk_amount, "r_multiple": trade.r_multiple,
            "fonda_score": trade.score,
            "notes": trade.notes or "SIMULATED BACKFILL — Engine.process_new"
        })
    if rows:
        client.table("trades").upsert(rows, on_conflict="user_id,fingerprint").execute()
    client.table("mt5_terminal_tokens").update({"last_seen_at": now.isoformat()}).eq("id", terminal["id"]).execute()
    return {"account_id": account_id, "source": "backfill", "received": len(rows),
            "upserted": len(rows), "simulated": True}


@app.post("/v1/fonda/observations")
def save_observation(payload: MacroObservation, terminal=Depends(resolve_terminal)):
    db().table("fonda_observations").insert({
        "user_id":terminal["user_id"], **payload.model_dump(mode="json")
    }).execute()
    return {"saved":True}

@app.post("/v1/fonda/score")
def score_fonda(body: dict):
    pillars = body.get("pillars")
    if not isinstance(pillars, dict):
        raise HTTPException(400, "pillars object required")
    try:
        return build_report(pillars, str(body.get("notes","")))
    except ValueError as e:
        raise HTTPException(422, str(e))

@app.post("/v1/fonda/publish")
def publish_fonda(body: dict, terminal=Depends(resolve_terminal)):
    report = build_report(body.get("pillars", {}), str(body.get("notes","")))
    manual_touched = body.get("manual_touched")
    if not isinstance(manual_touched, list):
        # Legacy API clients: non-zero manual pillars are known; default zeroes are not.
        manual_fields = {
            "usd": {"fed", "risk"},
            "eur": {"ecb", "risk"},
            "gold": {"haven", "flows", "cb"},
            "gbp": {"policy", "spread", "risk"},
            "jpy": {"policy", "spread", "risk"},
        }
        manual_touched = [
            f"{asset}.{key}"
            for asset, fields in report["pillars"].items()
            if isinstance(fields, dict)
            for key, value in fields.items()
            if key in manual_fields.get(asset, set())
            and isinstance(value, (int, float))
            and float(value) != 0.0
        ]
    db().table("fonda_reports").upsert({
        "user_id":terminal["user_id"], "report_date":report["report_date"],
        "slot":body.get("slot","morning"), "slot_idx":int(body.get("slot_idx",0)),
        "pillars":report["pillars"], "scores":report["scores"], "notes":report["notes"],
        "manual_confirmed":True, "manual_touched":manual_touched
    }, on_conflict="user_id,report_date,slot").execute()
    return report


@app.get("/v1/tradesync/execution-config")
def execution_config(mt5_login: int, mt5_server: str, terminal=Depends(resolve_terminal)):
    """Return the policy for this exact owner + MT5 login/server; no global fallback."""
    client = db()
    accounts = client.table("accounts").select("id,kind").eq("user_id", terminal["user_id"]).eq("mt5_login", mt5_login).eq("mt5_server", mt5_server).execute().data
    if not accounts:
        raise HTTPException(404, "MT5 account not registered")
    account = accounts[0]

    policy_rows = client.table("mt5_account_policies").select(
        "policy,max_open_risk_pct,updated_at"
    ).eq("user_id", terminal["user_id"]).eq("account_id", account["id"]).execute().data
    policy_row = policy_rows[0] if policy_rows else None
    try:
        return build_execution_config(
            account_id=account["id"],
            account_kind=account.get("kind", "prop"),
            policy_row=policy_row,
        )
    except ValueError as exc:
        raise HTTPException(422, f"Invalid per-account execution policy: {exc}")

@app.get("/v1/tradesync/commands/next")
def next_execution_command(mt5_login: int, mt5_server: str, terminal=Depends(resolve_terminal)):
    """Atomically claim at most one unexpired command for this exact registered account."""
    client = db()
    rows = client.table("accounts").select("id,kind").eq("user_id", terminal["user_id"]).eq("mt5_login", mt5_login).eq("mt5_server", mt5_server).execute().data
    if not rows:
        raise HTTPException(404, "MT5 account not registered for this terminal owner")
    account = rows[0]
    # Enforce the account policy server-side before claiming any queued command.
    # A terminal approval alone must never bypass execution_enabled / kill_switch.
    policy_rows = client.table("mt5_account_policies").select(
        "policy,max_open_risk_pct,updated_at"
    ).eq("user_id", terminal["user_id"]).eq("account_id", account["id"]).execute().data
    policy_row = policy_rows[0] if policy_rows else None
    try:
        execution_policy = build_execution_config(
            account_id=account["id"],
            account_kind=account.get("kind", "prop"),
            policy_row=policy_row,
        )
    except ValueError as exc:
        raise HTTPException(422, f"Invalid per-account execution policy: {exc}")

    approvals = client.table("mt5_execution_approvals").select("demo_tests_passed").eq("user_id", terminal["user_id"]).eq("account_id", account["id"]).execute().data
    demo_approved = bool(account.get("kind") == "demo" and approvals and approvals[0].get("demo_tests_passed") is True)
    if not execution_policy["execution_enabled"] or execution_policy["kill_switch"]:
        return {
            "command": None, "account_id": account["id"],
            "account_kind": account.get("kind"), "demo_tests_passed": demo_approved,
            "execution_enabled": execution_policy["execution_enabled"],
            "kill_switch": execution_policy["kill_switch"],
            "reason": "execution_disabled" if not execution_policy["execution_enabled"] else "kill_switch_active",
        }
    if not demo_approved:
        return {
            "command": None, "account_id": account["id"],
            "account_kind": account.get("kind"), "demo_tests_passed": False,
            "execution_enabled": execution_policy["execution_enabled"],
            "kill_switch": execution_policy["kill_switch"],
            "reason": "demo_approval_required",
        }
    claimed = client.rpc("imara_claim_mt5_command", {"p_account_id": account["id"]}).execute().data or []
    if not claimed:
        return {"command": None, "account_id": account["id"], "account_kind": account.get("kind"), "demo_tests_passed": True}
    command = claimed[0]
    # Keep the nested object for API clients and mirror the fields at the root
    # because the current MT5 EA parser reads id/command_type/payload at root.
    return {
        **command,
        "command": command,
        "account_id": account["id"],
        "account_kind": account.get("kind"),
        "demo_tests_passed": True
    }

@app.post("/v1/tradesync/commands/{command_id}/ack")
def acknowledge_execution(command_id: str, payload: ExecutionAck,
                          mt5_login: int, mt5_server: str,
                          terminal=Depends(resolve_terminal)):
    client = db()
    accounts = client.table("accounts").select("id").eq("user_id", terminal["user_id"]).eq("mt5_login", mt5_login).eq("mt5_server", mt5_server).execute().data
    if not accounts:
        raise HTTPException(404, "MT5 account not registered")
    account_id = accounts[0]["id"]
    result = client.table("mt5_commands").update({
        "status": payload.status, "result": payload.result,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "terminal_result_at": datetime.now(timezone.utc).isoformat()
    }).eq("id", command_id).eq("user_id", terminal["user_id"]).eq("account_id", account_id).eq("status", "claimed").execute()
    if not result.data:
        raise HTTPException(409, "Command not found, not claimed, or already acknowledged")
    return {"acknowledged": True, "command_id": command_id, "status": payload.status}
