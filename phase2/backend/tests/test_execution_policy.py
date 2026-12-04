import pytest
from app.execution_policy import (
    AccountState, OrderIntent, validate_order, size_volume_by_risk,
    RISK_PER_TRADE_PCT, MAX_DAILY_LOSS_PCT, MAX_DRAWDOWN_PCT,
    MAX_SIMULTANEOUS_POSITIONS, ALLOWED_SYMBOLS, build_execution_config,
)

GOOD_STATE = AccountState(10000, 10000, 10000, 10000, 0)
GOOD_ORDER = OrderIntent("XAUUSD", "BUY", 2000, 1990, 2020, 0.1, 50)

def check(order=GOOD_ORDER, state=GOOD_STATE, **kw):
    return validate_order(order, state, demo_account=True, execution_enabled=True, **kw)

def test_configured_limits_are_exact():
    assert RISK_PER_TRADE_PCT == 0.50
    assert MAX_DAILY_LOSS_PCT == 2.00
    assert MAX_DRAWDOWN_PCT == 4.00
    assert MAX_SIMULTANEOUS_POSITIONS == 5
    assert ALLOWED_SYMBOLS == {"XAUUSD", "EURUSD", "EURJPY", "GBPUSD", "USDJPY"}

def test_valid_demo_order_passes_policy():
    assert check() == []

def test_live_account_is_rejected():
    assert "demo_account_required" in validate_order(GOOD_ORDER, GOOD_STATE, demo_account=False, execution_enabled=True)

def test_execution_off_and_kill_switch_fail_closed():
    errs = validate_order(GOOD_ORDER, GOOD_STATE, demo_account=True, execution_enabled=False, kill_switch=True)
    assert "execution_disabled" in errs and "kill_switch_active" in errs

def test_symbol_allowlist_enforced():
    order = OrderIntent("US30", "BUY", 2000, 1990, 2020, .1, 50)
    assert "symbol_not_allowed" in check(order)

def test_daily_loss_limit_enforced():
    state = AccountState(10000, 9799, 10000, 10000, 0)
    assert "daily_loss_limit_reached" in check(state=state)

def test_drawdown_limit_enforced():
    state = AccountState(10000, 9599, 10000, 10000, 0)
    assert "max_drawdown_reached" in check(state=state)

def test_max_positions_enforced():
    state = AccountState(10000, 10000, 10000, 10000, 5)
    assert "max_positions_reached" in check(state=state)

def test_risk_per_trade_enforced():
    order = OrderIntent("EURUSD", "BUY", 1.1, 1.09, 1.12, .1, 50.01)
    assert "risk_per_trade_exceeded" in check(order)

def test_invalid_sl_tp_rejected():
    order = OrderIntent("GBPUSD", "BUY", 1.25, 1.26, 1.27, .1, 20)
    assert "invalid_buy_sl_tp" in check(order)

def test_volume_rounds_down_and_never_exceeds_risk():
    v = size_volume_by_risk(10000, .5, 1000, .01, 100, .01)
    assert v == pytest.approx(.05)
    assert v * 1000 <= 50

def test_volume_below_minimum_returns_zero():
    assert size_volume_by_risk(100, .5, 10000, .01, 10, .01) == 0


def test_eurjpy_is_an_allowed_configurable_instrument():
    assert "EURJPY" in ALLOWED_SYMBOLS

def test_pair_strategy_policy_is_normalized_and_exported_to_mql():
    config = build_execution_config(
        "acct-demo",
        "demo",
        {"policy": {
            "risk_per_trade_pct": 0.50,
            "max_daily_loss_pct": 2.0,
            "max_drawdown_pct": 4.0,
            "max_simultaneous_positions": 5,
            "max_open_risk_pct": 2.0,
            "allowed_symbols": ["EURJPY", "XAUUSD"],
            "execution_enabled": False,
            "kill_switch": True,
            "pair_strategies": {
                "EURJPY": {
                    "ema": {"enabled": True, "risk_pct": 0.25},
                    "asian_reint": {"enabled": False, "risk_pct": 0.20},
                    "asian_brk": {"enabled": True, "risk_pct": 0.40},
                    "wick": {"enabled": False, "risk_pct": 0.25},
                }
            },
        }}
    )
    assert config["execution_enabled"] is False
    assert "EURJPY" in config["allowed_symbols_csv"]
    assert "EURJPY|ema_pullback|1|0.2500" in config["pair_strategy_rules_csv"]
    assert "EURJPY|asian_range_reintegration|0|0.2000" in config["pair_strategy_rules_csv"]
    assert "EURJPY|asian_range_breakout|1|0.4000" in config["pair_strategy_rules_csv"]
    assert "EURJPY|wick_impulse|0|0.2500" in config["pair_strategy_rules_csv"]

def test_pair_strategy_risk_is_capped_by_account_risk():
    config = build_execution_config(
        "acct-demo",
        "demo",
        {"policy": {
            "risk_per_trade_pct": 0.25,
            "allowed_symbols": ["EURJPY"],
            "pair_strategies": {
                "EURJPY": {
                    "ema": {"enabled": True, "risk_pct": 0.75}
                }
            }
        }}
    )
    assert "EURJPY|ema_pullback|1|0.2500" in config["pair_strategy_rules_csv"]

def test_invalid_pair_strategy_symbol_is_rejected():
    with pytest.raises(ValueError, match="unsupported pair"):
        build_execution_config(
            "acct-demo", "demo",
            {"policy": {
                "allowed_symbols": ["EURUSD"],
                "pair_strategies": {"USDCHF": {"ema": {"enabled": True, "risk_pct": 0.25}}}
            }}
        )

def test_pair_strategy_missing_rule_is_disabled_in_full_matrix():
    config = build_execution_config(
        "acct-demo",
        "demo",
        {"policy": {
            "allowed_symbols": ["EURJPY"],
            "pair_strategies": {"EURJPY": {"ema": {"enabled": True, "risk_pct": 0.25}}},
        }}
    )
    assert "EURJPY|ema_pullback|1|0.2500" in config["pair_strategy_rules_csv"]
    assert "EURJPY|wick_impulse|0|0.5000" in config["pair_strategy_rules_csv"]

def test_legacy_policy_without_pair_matrix_keeps_legacy_bridge():
    config = build_execution_config(
        "acct-demo", "demo",
        {"policy": {"allowed_symbols": ["EURUSD"], "risk_per_trade_pct": 0.25}}
    )
    assert config["pair_strategy_rules_csv"] == ""


def test_empty_pair_strategy_matrix_is_rejected():
    with pytest.raises(ValueError, match="must not be empty"):
        build_execution_config(
            "acct-demo", "demo",
            {"policy": {"allowed_symbols": ["EURJPY"], "pair_strategies": {}}}
        )
