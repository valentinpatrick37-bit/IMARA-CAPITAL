import os
from types import SimpleNamespace

import pytest

import bots.imara_bot_remote_switches_fixed as bot_module


def _matrix():
    return {
        "EURJPY": {
            "ema": {"enabled": True, "risk_pct": 0.25},
            "asian_reint": {"enabled": False, "risk_pct": 0.20},
            "asian_brk": {"enabled": True, "risk_pct": 0.40},
            "wick": {"enabled": False, "risk_pct": 0.25},
        },
        "EURUSD": {
            "ema": {"enabled": False, "risk_pct": 0.30},
            "asian_reint": {"enabled": False, "risk_pct": 0.30},
            "asian_brk": {"enabled": False, "risk_pct": 0.30},
            "wick": {"enabled": True, "risk_pct": 0.25},
        },
    }


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = bot_module.Cfg()
    cfg.set("rg_account_id", "account-demo")
    cfg.set("rg_risk_pct", 0.50)
    cfg.set("accARisk", 0.50)
    instance = bot_module.Bot(cfg, log=lambda _message: None)
    instance.remote_symbol_cache = {}
    return instance


def _apply(bot, *, risk=0.50, symbols=None, matrix=None):
    policy = {
        "risk_per_trade_pct": risk,
        "max_daily_loss_pct": 2.0,
        "max_drawdown_pct": 4.0,
        "max_simultaneous_positions": 5,
        "max_open_risk_pct": 2.0,
        "allowed_symbols": symbols or ["EURJPY", "EURUSD"],
        "execution_enabled": False,
        "kill_switch": True,
    }
    if matrix is not None:
        policy["pair_strategies"] = matrix
    bot.risk.apply_remote({
        "execution_policy_by_account": {"account-demo": policy}
    })


def test_eurjpy_is_in_riskguard_universe():
    assert "EURJPY" in bot_module.RG_UNIVERSE


def test_pair_matrix_enables_different_strategies_on_same_pair(bot):
    _apply(bot, matrix=_matrix())
    assert bot.pair_strategy_policy("EURJPYm", 1) == (True, 0.25)
    assert bot.pair_strategy_policy("EURJPYm", 2) == (False, 0.20)
    assert bot.pair_strategy_policy("EURJPYm", 3) == (True, 0.40)
    assert bot.pair_strategy_policy("EURJPYm", 4) == (False, 0.25)
    assert bot.pair_strategy_policy("EURUSD.a", 4) == (True, 0.25)
    assert bot.pair_strategy_policy("EURUSD.a", 1) == (False, 0.30)


def test_pair_risk_never_exceeds_account_risk_ceiling(bot):
    _apply(bot, risk=0.20, matrix=_matrix())
    assert bot.pair_strategy_policy("EURJPYm", 3) == (True, 0.20)


def test_unauthorized_pair_or_missing_pair_rule_is_disabled(bot):
    _apply(bot, symbols=["EURUSD"], matrix=_matrix())
    assert bot.pair_strategy_policy("EURJPYm", 1) == (False, 0.0)


def test_no_pair_matrix_keeps_legacy_strategy_settings(bot):
    bot.C.set("strat_wick_on", True)
    bot.C.set("strat_ema_on", False)
    bot.C.set("accARisk", 0.30)
    _apply(bot, risk=0.50, symbols=["EURJPY"], matrix=None)
    # Legacy mode remains account-wide until the user saves the new matrix.
    assert bot.pair_strategy_policy("EURJPYm", 4) == (True, 0.30)
    assert bot.pair_strategy_policy("EURJPYm", 1) == (False, 0.30)


def test_invalid_pair_matrix_keeps_last_valid_policy(bot):
    _apply(bot, matrix=_matrix())
    before = dict(bot.risk.remote)
    invalid = _matrix()
    invalid["EURJPY"]["ema"]["risk_pct"] = 99
    _apply(bot, matrix=invalid)
    assert bot.risk.remote == before


def test_symbol_resolution_caches_broker_suffix(monkeypatch, bot):
    calls = []

    class FakeMT5:
        @staticmethod
        def symbol_info(symbol):
            if symbol == "EURJPYm":
                return SimpleNamespace(name=symbol)
            return None

        @staticmethod
        def symbols_get(group):
            calls.append(group)
            return [SimpleNamespace(name="EURJPYm")]

    monkeypatch.setattr(bot_module, "mt5", FakeMT5())
    assert bot.resolve_symbol("EURJPY") == "EURJPYm"
    assert bot.resolve_symbol("EURJPY") == "EURJPYm"
    assert calls == ["EURJPY*"]

def test_engine_strategy_router_uses_pair_matrix_over_legacy_global_switches(bot):
    # Old global flags intentionally conflict with this EURJPY pair configuration.
    bot.C.set("strat_ema_on", False)
    bot.C.set("strat_asian_reint_on", True)
    bot.C.set("strat_asian_brk_on", False)
    bot.C.set("strat_wick_on", True)
    _apply(bot, matrix=_matrix())
    engine = bot_module.Engine(bot, "EURJPYm")
    engine.route()
    assert engine.pairMatrixMode is True
    assert engine.emaOn is True
    assert engine.arFakeOn is False
    assert engine.arBrkOn is True
    assert engine.wickOn is False
    assert engine.asianExtra is True
    assert engine.arActive is True


def test_engine_strategy_router_keeps_legacy_mode_without_matrix(bot):
    bot.C.set("strat_ema_on", False)
    bot.C.set("strat_wick_on", True)
    _apply(bot, symbols=["EURUSD"], matrix=None)
    engine = bot_module.Engine(bot, "EURUSD")
    engine.route()
    assert engine.pairMatrixMode is False
    assert engine.emaOn is False
    assert engine.wickOn is True



def test_empty_pair_matrix_is_not_treated_as_legacy(bot):
    _apply(bot, matrix=_matrix())
    before = dict(bot.risk.remote)
    policy = {
        "risk_per_trade_pct": 0.50,
        "max_daily_loss_pct": 2.0,
        "max_drawdown_pct": 4.0,
        "max_simultaneous_positions": 5,
        "max_open_risk_pct": 2.0,
        "allowed_symbols": ["EURJPY"],
        "execution_enabled": False,
        "kill_switch": True,
        "pair_strategies": {},
    }
    bot.risk.apply_remote({"execution_policy_by_account": {"account-demo": policy}})
    assert bot.risk.remote == before
