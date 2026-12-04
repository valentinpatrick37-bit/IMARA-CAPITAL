"""Fail-closed IMARA execution policy. Monetary inputs are account-currency values."""
from dataclasses import dataclass
from math import isfinite
from typing import Iterable

ALLOWED_SYMBOLS = {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY"}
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
    return {
        "risk_per_trade_pct": risk, "max_daily_loss_pct": daily,
        "max_drawdown_pct": drawdown, "max_simultaneous_positions": positions,
        "max_open_risk_pct": open_risk, "allowed_symbols": allowed,
        "execution_enabled": policy.get("execution_enabled") is True,
        "kill_switch": policy.get("kill_switch") is not False,
        **({"strategies": {k: policy["strategies"][k] is True for k in ("ema", "asian_reint", "asian_brk", "wick") if k in policy["strategies"]}} if isinstance(policy.get("strategies"), dict) else {}),
    }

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