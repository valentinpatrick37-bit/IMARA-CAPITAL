import pytest
from app.execution_policy import normalize_account_policy


def test_normalizes_five_symbol_account_policy():
    p = normalize_account_policy({
        "risk_per_trade_pct": 0.5, "max_daily_loss_pct": 2,
        "max_drawdown_pct": 4, "max_simultaneous_positions": 5,
        "max_open_risk_pct": 2,
        "allowed_symbols": ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"],
        "execution_enabled": True, "kill_switch": False,
    })
    assert p["allowed_symbols"] == ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"]
    assert p["max_open_risk_pct"] == 2
    assert p["execution_enabled"] is True and p["kill_switch"] is False


def test_pair_rules_are_validated_and_preserved():
    p = normalize_account_policy({
        "allowed_symbols": ["EURJPY"],
        "risk_per_trade_pct": 0.50,
        "pair_rules": {
            "EURJPY": {
                "strategies": {"ema": True, "asian_brk": False},
                "strategy_risk_pct": {"ema": 0.25, "wick": 0.15},
            }
        },
    })
    assert p["pair_rules"]["EURJPY"]["strategies"] == {"ema": True, "asian_brk": False}
    assert p["pair_rules"]["EURJPY"]["strategy_risk_pct"] == {"ema": 0.25, "wick": 0.15}


def test_pair_rules_reject_unsupported_symbols_and_risk():
    with pytest.raises(ValueError):
        normalize_account_policy({"pair_rules": {"US30": {"strategies": {"ema": True}}}})
    with pytest.raises(ValueError):
        normalize_account_policy({"pair_rules": {"EURJPY": {"strategy_risk_pct": {"ema": 0}}}})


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


def test_execution_config_reads_json_policy_and_returns_mql5_contract():
    from app.execution_policy import build_execution_config

    config = build_execution_config(
        "account-demo",
        "demo",
        {
            "policy": {
                "risk_per_trade_pct": 0.5,
                "max_daily_loss_pct": 2,
                "max_drawdown_pct": 4,
                "max_open_risk_pct": 2,
                "max_simultaneous_positions": 5,
                "allowed_symbols": ["XAUUSD", "EURUSD"],
                "execution_enabled": True,
                "kill_switch": False,
            },
            "max_open_risk_pct": 2,
        },
    )
    assert config["account_id"] == "account-demo"
    assert config["execution_enabled"] is True
    assert config["kill_switch"] is False
    assert config["allowed_symbols_csv"] == "XAUUSD,EURUSD"
    assert config["risk_ema_pullback_pct"] == 0.5
    assert config["max_trades_per_day"] == 5
    assert config["policy_configured"] is True


def test_execution_config_forces_non_demo_execution_off():
    from app.execution_policy import build_execution_config

    config = build_execution_config(
        "account-live",
        "prop",
        {"policy": {"execution_enabled": True, "kill_switch": False}},
    )
    assert config["execution_enabled"] is False
    assert config["kill_switch"] is False


def test_execution_config_rejects_invalid_strategy_risk():
    from app.execution_policy import build_execution_config

    with pytest.raises(ValueError):
        build_execution_config(
            "account-demo",
            "demo",
            {"policy": {"risk_wick_impulse_pct": 3}},
        )



def test_execution_config_preserves_strategy_risks_trade_quota_and_fonda():
    from app.execution_policy import build_execution_config

    config = build_execution_config(
        "account-demo",
        "demo",
        {
            "policy": {
                "risk_per_trade_pct": 0.50,
                "risk_ema_pullback_pct": 0.25,
                "risk_asian_range_breakout_pct": 0.30,
                "risk_asian_range_reintegration_pct": 0.35,
                "risk_wick_impulse_pct": 0.20,
                "max_trades_per_day": 3,
                "fonda_enabled": False,
            }
        },
    )
    assert config["risk_ema_pullback_pct"] == 0.25
    assert config["risk_asian_range_breakout_pct"] == 0.30
    assert config["risk_asian_range_reintegration_pct"] == 0.35
    assert config["risk_wick_impulse_pct"] == 0.20
    assert config["max_trades_per_day"] == 3
    assert config["fonda_enabled"] is False
