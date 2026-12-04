import pytest
from app.execution_policy import (
    AccountState, OrderIntent, validate_order, size_volume_by_risk,
    RISK_PER_TRADE_PCT, MAX_DAILY_LOSS_PCT, MAX_DRAWDOWN_PCT,
    MAX_SIMULTANEOUS_POSITIONS, ALLOWED_SYMBOLS,
    normalize_account_policy, build_execution_config,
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
    assert ALLOWED_SYMBOLS == {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"}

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


def test_eurjpy_is_a_supported_order_symbol():
    order = OrderIntent("EURJPY", "BUY", 160.0, 159.8, 160.4, .1, 20)
    assert check(order) == []


def test_per_symbol_strategy_and_risk_are_normalized():
    policy = {
        "risk_per_trade_pct": 0.50,
        "allowed_symbols": ["EURJPY", "XAUUSD"],
        "symbol_strategies": {"EURJPY": "wick", "XAUUSD": "asian_reint"},
        "risk_by_symbol_strategy_pct": {
            "EURJPY": {"wick": 0.25},
            "XAUUSD": {"asian_reint": 0.40},
        },
    }
    normalized = normalize_account_policy(policy)
    assert normalized["symbol_strategies"] == {
        "EURJPY": "wick", "XAUUSD": "asian_reint"
    }
    assert normalized["risk_by_symbol_strategy_pct"] == {
        "EURJPY": {"wick": 0.25},
        "XAUUSD": {"asian_reint": 0.40},
    }


def test_execution_config_exposes_pair_strategy_and_risk():
    policy = {
        "risk_per_trade_pct": 0.50,
        "allowed_symbols": ["EURJPY", "XAUUSD"],
        "symbol_strategies": {"EURJPY": "wick"},
        "risk_by_symbol_strategy_pct": {"EURJPY": {"wick": 0.25}},
    }
    config = build_execution_config("acct-1", "prop", {"policy": policy})
    assert config["allowed_symbols_csv"] == "EURJPY,XAUUSD"
    assert config["symbol_strategies"]["EURJPY"] == "wick"
    assert config["risk_by_symbol_strategy_pct"]["EURJPY"]["wick"] == 0.25


@pytest.mark.parametrize("modes", [
    {"EURJPY": "martingale"},
    {"US30": "wick"},
])
def test_invalid_pair_strategy_is_rejected(modes):
    with pytest.raises(ValueError):
        normalize_account_policy({
            "allowed_symbols": ["EURJPY"],
            "symbol_strategies": modes,
        })


def test_invalid_pair_risk_is_rejected():
    with pytest.raises(ValueError):
        normalize_account_policy({
            "allowed_symbols": ["EURJPY"],
            "risk_by_symbol_strategy_pct": {"EURJPY": {"wick": 0}},
        })



def test_mql5_contract_flattens_pair_routes_risks_and_global_switches():
    policy = {
        "risk_per_trade_pct": 0.50,
        "risk_ema_pullback_pct": 0.75,
        "allowed_symbols": ["EURJPY", "XAUUSD"],
        "symbol_strategies": {"EURJPY": "wick", "XAUUSD": "asian_reint"},
        "risk_by_symbol_strategy_pct": {
            "EURJPY": {"wick": 0.25},
            "XAUUSD": {"asian_reint": 0.80},
        },
        "strategies": {"ema": False, "wick": True},
    }
    config = build_execution_config("account-prop", "prop", {"policy": policy})
    assert config["symbol_strategy_eurjpy"] == "wick"
    assert config["symbol_strategy_xauusd"] == "asian_reint"
    assert config["risk_eurjpy_wick_pct"] == 0.25
    assert config["risk_xauusd_asian_reint_pct"] == 0.50
    assert config["risk_ema_pullback_pct"] == 0.50
    assert config["strategy_enabled_ema"] is False
    assert config["strategy_enabled_wick"] is True
