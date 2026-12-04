"""Fail-closed IMARA execution policy. Monetary inputs are account-currency values."""
from dataclasses import dataclass
from math import isfinite
from typing import Iterable

ALLOWED_SYMBOLS = {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"}
PAIR_STRATEGIES = {"auto", "off", "ema", "asian_reint", "asian_brk", "wick"}
STRATEGY_RISK_KEYS = {"ema", "asian_reint", "asian_brk", "wick"}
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

    raw_modes = policy.get("symbol_strategies", {})
    if not isinstance(raw_modes, dict):
        raise ValueError("symbol_strategies must be an object")
    symbol_strategies = {}
    for symbol, mode in raw_modes.items():
        symbol = str(symbol).strip().upper()
        mode = str(mode).strip().lower()
        if symbol not in ALLOWED_SYMBOLS:
            raise ValueError(f"unsupported symbol_strategies symbol: {symbol}")
        if mode not in PAIR_STRATEGIES:
            raise ValueError(f"unsupported strategy for {symbol}: {mode}")
        symbol_strategies[symbol] = mode

    raw_pair_risks = policy.get("risk_by_symbol_strategy_pct", {})
    if not isinstance(raw_pair_risks, dict):
        raise ValueError("risk_by_symbol_strategy_pct must be an object")
    pair_risks = {}
    for symbol, values in raw_pair_risks.items():
        symbol = str(symbol).strip().upper()
        if symbol not in ALLOWED_SYMBOLS:
            raise ValueError(f"unsupported risk pair: {symbol}")
        if not isinstance(values, dict):
            raise ValueError(f"risk settings for {symbol} must be an object")
        clean = {}
        for strategy, value in values.items():
            strategy = str(strategy).strip().lower()
            if strategy not in STRATEGY_RISK_KEYS:
                raise ValueError(f"unsupported risk strategy for {symbol}: {strategy}")
            try:
                pct = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"risk for {symbol}/{strategy} must be numeric")
            if not (isfinite(pct) and 0 < pct <= 2):
                raise ValueError(f"risk for {symbol}/{strategy} out of range")
            clean[strategy] = pct
        if clean:
            pair_risks[symbol] = clean

    return {
        "risk_per_trade_pct": risk, "max_daily_loss_pct": daily,
        "max_drawdown_pct": drawdown, "max_simultaneous_positions": positions,
        "max_open_risk_pct": open_risk, "allowed_symbols": allowed,
        "symbol_strategies": symbol_strategies,
        "risk_by_symbol_strategy_pct": pair_risks,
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

    # Strategy defaults are always capped by the account-level trade-risk ceiling.
    strategy_risks = {
        "ema_pullback": min(strategy_risk("risk_ema_pullback_pct"), risk),
        "asian_range_breakout": min(strategy_risk("risk_asian_range_breakout_pct"), risk),
        "asian_range_reintegration": min(strategy_risk("risk_asian_range_reintegration_pct"), risk),
        "wick_impulse": min(strategy_risk("risk_wick_impulse_pct"), risk),
    }
    strategy_key_map = {
        "ema": "ema_pullback",
        "asian_brk": "asian_range_breakout",
        "asian_reint": "asian_range_reintegration",
        "wick": "wick_impulse",
    }
    # Flatten the nested per-pair settings for the small MQL5 JSON reader.
    # This preserves the JSONB contract while allowing the EA to validate each command.
    pair_config = {}
    configured_strategies = normalized.get("strategies", {})
    for strategy_key in strategy_key_map:
        pair_config["strategy_enabled_" + strategy_key] = configured_strategies.get(strategy_key, True)
    for symbol in sorted(ALLOWED_SYMBOLS):
        lower_symbol = symbol.lower()
        pair_config["symbol_strategy_" + lower_symbol] = normalized["symbol_strategies"].get(symbol, "auto")
        pair_values = normalized["risk_by_symbol_strategy_pct"].get(symbol, {})
        for strategy_key, risk_key in strategy_key_map.items():
            inherited = strategy_risks[risk_key]
            pair_value = float(pair_values.get(strategy_key, inherited))
            pair_config[f"risk_{lower_symbol}_{strategy_key}_pct"] = min(pair_value, risk)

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
        "symbol_strategies": normalized["symbol_strategies"],
        "risk_by_symbol_strategy_pct": normalized["risk_by_symbol_strategy_pct"],
        **pair_config,
        "execution_enabled": execution_enabled,
        "kill_switch": normalized["kill_switch"],
        "fonda_enabled": fonda_enabled,
        "policy_configured": bool(policy_row),
    }
