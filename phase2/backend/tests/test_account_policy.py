import pytest
from app.execution_policy import normalize_account_policy


def test_normalizes_four_symbol_account_policy():
    p = normalize_account_policy({
        "risk_per_trade_pct": 0.5, "max_daily_loss_pct": 2,
        "max_drawdown_pct": 4, "max_simultaneous_positions": 5,
        "max_open_risk_pct": 2,
        "allowed_symbols": ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"],
        "execution_enabled": True, "kill_switch": False,
    })
    assert p["allowed_symbols"] == ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"]
    assert p["max_open_risk_pct"] == 2
    assert p["execution_enabled"] is True and p["kill_switch"] is False


def test_rejects_symbols_outside_riskguard_universe():
    with pytest.raises(ValueError):
        normalize_account_policy({"allowed_symbols": ["US30"]})


def test_rejects_invalid_risk_values():
    with pytest.raises(ValueError):
        normalize_account_policy({"risk_per_trade_pct": 0})
    with pytest.raises(ValueError):
        normalize_account_policy({"max_open_risk_pct": 11})


def test_defaults_are_fail_closed():
    p = normalize_account_policy({})
    assert p["execution_enabled"] is False
    assert p["kill_switch"] is True
    assert p["max_open_risk_pct"] == 2


def test_strategy_switches_are_preserved_and_boolean():
    out = normalize_account_policy({"strategies": {"ema": True, "wick": "yes", "inconnue": True}})
    assert out["strategies"] == {"ema": True, "wick": False}
    assert "strategies" not in normalize_account_policy({})