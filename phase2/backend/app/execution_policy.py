"""Fail-closed IMARA execution policy. Monetary inputs are account-currency values."""
from dataclasses import dataclass
from math import isfinite
from typing import Iterable

ALLOWED_SYMBOLS = {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"}
RISK_PER_TRADE_PCT = 0.50
MAX_DAILY_LOSS_PCT = 2.00
MAX_DRAWDOWN_PCT = 4.00
MAX_SIMULTANEOUS_POSITIONS = 5


def normalize_account_policy(policy: dict) -> dict:
    """Validate and normalize one account's remote execution policy.

    This validates configuration only; it does not authorize execution.
    Prop/live execution remains disabled by the API approval gate.
    """
    if not isinstance(policy, dict):
        raise ValueError("policy must be an object")
    raw_allowed = policy.get("allowed_symbols", sorted(ALLOWED_SYMBOLS))
    if not isinstance(raw_allowed, list) or any(not isinstance(x, str) for x in raw_allowed):
        raise ValueError("allowed_symbols must be a list of strings")
    allowed = [x.strip().upper() for x in raw_allowed if x.strip().upper() in ALLOWED_SYMBOLS]
    try:
        risk = float(policy.get("risk_per_trade_pct", 0.50))
        daily = float(policy.get("max_daily_loss_pct", 2.00))
        drawdown = float(policy.get("max_drawdown_pct", 4.00))
        positions = int(policy.get("max_simultaneous_positions", 5))
        open_risk = float(policy.get("max_open_risk_pct", 2.00))
    except (TypeError, ValueError):
        raise ValueError("numeric policy values are invalid")
    if not (isfinite(risk) and 0 < risk <= 2): raise ValueError("risk_per_trade_pct out of range")
    if not (isfinite(daily) and 0 < daily <= 10): raise ValueError("max_daily_loss_pct out of range")
    if not (isfinite(drawdown) and 0 < drawdown <= 20): raise ValueError("max_drawdown_pct out of range")
    if not 1 <= positions <= 20: raise ValueError("max_simultaneous_positions out of range")
    if not (isfinite(open_risk) and 0 < open_risk <= 10): raise ValueError("max_open_risk_pct out of range")
    if not allowed: raise ValueError("allowed_symbols is empty or unsupported")
    normalized = {
        "risk_per_trade_pct": risk, "max_daily_loss_pct": daily,
        "max_drawdown_pct": drawdown, "max_simultaneous_positions": positions,
        "max_open_risk_pct": open_risk, "allowed_symbols": allowed,
        "execution_enabled": policy.get("execution_enabled") is True,
        "kill_switch": policy.get("kill_switch") is not False,
    }
    if isinstance(policy.get("strategies"), dict):
        normalized["strategies"] = {
            k: policy["strategies"][k] is True
            for k in ("ema", "asian_reint", "asian_brk", "wick")
            if k in policy["strategies"]
        }

    # Validate pair-specific switches and risk overrides even though the legacy
    # MQL5 contract only consumes the account-wide policy. The Python bot reads
    # the complete JSON policy directly from mt5_account_policies.
    if "pair_rules" in policy:
        raw_pairs = policy["pair_rules"]
        if not isinstance(raw_pairs, dict):
            raise ValueError("pair_rules must be an object")
        pair_rules = {}
        strategy_keys = {"ema", "asian_reint", "asian_brk", "wick"}
        for raw_symbol, raw_rule in raw_pairs.items():
            symbol = str(raw_symbol).strip().upper()
            if symbol not in ALLOWED_SYMBOLS:
                raise ValueError(f"pair_rules contains unsupported symbol: {symbol}")
            if not isinstance(raw_rule, dict):
                raise ValueError(f"pair_rules[{symbol}] must be an object")
            rule = {}
            switches = raw_rule.get("strategies", {})
            if switches is not None:
                if not isinstance(switches, dict) or set(switches) - strategy_keys:
                    raise ValueError(f"pair_rules[{symbol}].strategies is invalid")
                rule["strategies"] = {key: value is True for key, value in switches.items()}
            risks = raw_rule.get("strategy_risk_pct", {})
            if risks is not None:
                if not isinstance(risks, dict) or set(risks) - strategy_keys:
                    raise ValueError(f"pair_rules[{symbol}].strategy_risk_pct is invalid")
                parsed_risks = {}
                for key, raw_value in risks.items():
                    try:
                        value = float(raw_value)
                    except (TypeError, ValueError):
                        raise ValueError(f"pair_rules[{symbol}].strategy_risk_pct.{key} must be numeric")
                    if not isfinite(value) or not 0 < value <= 2:
                        raise ValueError(f"pair_rules[{symbol}].strategy_risk_pct.{key} out of range")
                    parsed_risks[key] = value
                rule["strategy_risk_pct"] = parsed_risks
            pair_rules[symbol] = rule
        normalized["pair_rules"] = pair_rules
    return normalized

@dataclass(frozen=True)
class AccountState:
    balance: float
    equity: float
    day_start_equity: float
    equity_high_watermark: float
    open_positions: int

@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    side: str
    entry: float
    stop_loss: float
    take_profit: float
    volume: float
    estimated_loss_at_sl: float


def _finite_positive(value: float) -> bool:
    return isfinite(value) and value > 0


def validate_order(intent: OrderIntent, state: AccountState, *, demo_account: bool,
                   execution_enabled: bool, kill_switch: bool = False) -> list[str]:
    """Return all rejection reasons. Empty list means policy checks passed only."""
    errors: list[str] = []
    if not execution_enabled: errors.append("execution_disabled")
    if kill_switch: errors.append("kill_switch_active")
    if not demo_account: errors.append("demo_account_required")
    if intent.symbol not in ALLOWED_SYMBOLS: errors.append("symbol_not_allowed")
    if intent.side not in {"BUY", "SELL"}: errors.append("invalid_side")
    if not all(_finite_positive(x) for x in (intent.entry, intent.stop_loss, intent.take_profit,
                                               intent.volume, intent.estimated_loss_at_sl)):
        errors.append("invalid_numeric_values")
    if intent.side == "BUY" and not (intent.stop_loss < intent.entry < intent.take_profit):
        errors.append("invalid_buy_sl_tp")
    if intent.side == "SELL" and not (intent.take_profit < intent.entry < intent.stop_loss):
        errors.append("invalid_sell_sl_tp")
    if not _finite_positive(state.balance) or not _finite_positive(state.equity):
        errors.append("invalid_account_state")
    if state.day_start_equity <= 0 or state.equity_high_watermark <= 0:
        errors.append("missing_risk_baseline")
    if state.open_positions >= MAX_SIMULTANEOUS_POSITIONS:
        errors.append("max_positions_reached")
    if state.day_start_equity > 0 and state.equity <= state.day_start_equity * (1 - MAX_DAILY_LOSS_PCT / 100):
        errors.append("daily_loss_limit_reached")
    if state.equity_high_watermark > 0 and state.equity <= state.equity_high_watermark * (1 - MAX_DRAWDOWN_PCT / 100):
        errors.append("max_drawdown_reached")
    if state.balance > 0 and intent.estimated_loss_at_sl > state.balance * RISK_PER_TRADE_PCT / 100 + 1e-8:
        errors.append("risk_per_trade_exceeded")
    return errors


def size_volume_by_risk(balance: float, risk_percent: float, loss_per_lot: float,
                        volume_min: float, volume_max: float, volume_step: float) -> float:
    """Calculate volume rounded DOWN to broker step; returns 0 if inputs invalid."""
    vals = (balance, risk_percent, loss_per_lot, volume_min, volume_max, volume_step)
    if not all(isfinite(v) for v in vals) or min(vals) <= 0 or volume_max < volume_min:
        return 0.0
    raw = balance * risk_percent / 100 / loss_per_lot
    steps = int((raw + 1e-12) / volume_step)
    volume = steps * volume_step
    if volume < volume_min:
        return 0.0
    return min(volume, volume_max)


def build_execution_config(account_id: str, account_kind: str, policy_row: dict | None) -> dict:
    """Build the legacy MQL5 EA response from the current per-account JSON policy.

    The production table stores settings in mt5_account_policies.policy (JSONB),
    with max_open_risk_pct also mirrored in a relational column. Never fall back
    to app_settings' legacy global execution policy.
    """
    row = policy_row if isinstance(policy_row, dict) else {}
    raw = row.get("policy")
    raw = dict(raw) if isinstance(raw, dict) else {}
    if "max_open_risk_pct" not in raw and row.get("max_open_risk_pct") is not None:
        raw["max_open_risk_pct"] = row["max_open_risk_pct"]

    normalized = normalize_account_policy(raw)
    risk = normalized["risk_per_trade_pct"]

    def strategy_risk(key: str) -> float:
        try:
            value = float(raw.get(key, risk))
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be numeric")
        if not isfinite(value) or not 0 < value <= 2:
            raise ValueError(f"{key} out of range")
        return value

    strategy_risks = {
        "ema_pullback": strategy_risk("risk_ema_pullback_pct"),
        "asian_range_breakout": strategy_risk("risk_asian_range_breakout_pct"),
        "asian_range_reintegration": strategy_risk("risk_asian_range_reintegration_pct"),
        "wick_impulse": strategy_risk("risk_wick_impulse_pct"),
    }
    try:
        max_trades_per_day = int(raw.get("max_trades_per_day", 5))
    except (TypeError, ValueError):
        raise ValueError("max_trades_per_day must be an integer")
    if not 1 <= max_trades_per_day <= 50:
        raise ValueError("max_trades_per_day out of range")

    # The current MQL5 execution bridge is demo-only. Never enable live/prop accounts here.
    execution_enabled = normalized["execution_enabled"] and str(account_kind).lower() == "demo"
    fonda_enabled = raw.get("fonda_enabled") is not False
    return {
        "account_id": account_id,
        "account_kind": account_kind,
        "risk_per_trade_pct": risk,
        "strategy_risk_pct": strategy_risks,
        "risk_ema_pullback_pct": strategy_risks["ema_pullback"],
        "risk_asian_range_breakout_pct": strategy_risks["asian_range_breakout"],
        "risk_asian_range_reintegration_pct": strategy_risks["asian_range_reintegration"],
        "risk_wick_impulse_pct": strategy_risks["wick_impulse"],
        "max_daily_loss_pct": normalized["max_daily_loss_pct"],
        "max_open_risk_pct": normalized["max_open_risk_pct"],
        "max_drawdown_pct": normalized["max_drawdown_pct"],
        "max_simultaneous_positions": normalized["max_simultaneous_positions"],
        "max_trades_per_day": max_trades_per_day,
        "allowed_symbols_csv": ",".join(normalized["allowed_symbols"]),
        "execution_enabled": execution_enabled,
        "kill_switch": normalized["kill_switch"],
        "fonda_enabled": fonda_enabled,
        "policy_configured": bool(policy_row),
    }
