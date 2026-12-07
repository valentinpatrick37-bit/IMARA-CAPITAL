"""Test the The5ers identity guard and shared per-pair RiskGuard logic without broker access."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

HERE = Path(__file__).resolve().parent
BOT_PATH = HERE / "imara_bot_the5ers_account_guard.py"
SPEC = importlib.util.spec_from_file_location("imara_the5ers_guard_test", BOT_PATH)
BOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOT)

class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    def __init__(self, account):
        self.account = account
        self.initialized = False
        self.shutdown_called = False
    def initialize(self, **kwargs):
        self.initialized = True
        return True
    def account_info(self):
        return self.account
    def shutdown(self):
        self.shutdown_called = True
    def last_error(self):
        return (0, "fake")

class The5ersAccountGuardTests(unittest.TestCase):
    def setUp(self):
        self.previous_mt5 = BOT.mt5

    def tearDown(self):
        BOT.mt5 = self.previous_mt5

    def run_connect(self, account):
        fake = FakeMT5(account)
        BOT.mt5 = fake
        cfg = BOT.Cfg()
        cfg.set("mt5_login", 26917887)
        cfg.set("mt5_server", "FivePercentOnline-Real")
        bot = BOT.Bot(cfg, log=lambda _msg: None)
        return fake, bot

    def test_correct_login_and_server_are_accepted(self):
        fake, bot = self.run_connect(NS(
            login=26917887, server="FivePercentOnline-Real",
            equity=25000.0, currency="USD", trade_mode=2,
        ))
        bot.connect()
        self.assertTrue(fake.initialized)
        self.assertFalse(fake.shutdown_called)

    def test_wrong_login_fails_closed(self):
        fake, bot = self.run_connect(NS(
            login=12345678, server="FivePercentOnline-Real",
            equity=25000.0, currency="USD", trade_mode=2,
        ))
        with self.assertRaisesRegex(RuntimeError, "MAUVAIS COMPTE MT5"):
            bot.connect()
        self.assertTrue(fake.shutdown_called)

    def test_wrong_server_fails_closed(self):
        fake, bot = self.run_connect(NS(
            login=26917887, server="Other-Broker-Real",
            equity=25000.0, currency="USD", trade_mode=2,
        ))
        with self.assertRaisesRegex(RuntimeError, "MAUVAIS SERVEUR MT5"):
            bot.connect()
        self.assertTrue(fake.shutdown_called)

    def test_missing_account_info_fails_closed(self):
        fake, bot = self.run_connect(None)
        with self.assertRaisesRegex(RuntimeError, "Compte MT5 illisible"):
            bot.connect()
        self.assertTrue(fake.shutdown_called)

    def test_variant_contains_four_active_symbols_and_pair_risk_controls(self):
        self.assertEqual(BOT.RG_UNIVERSE, {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "EURJPY"})
        defaults = {key: value for _group, key, value, _label, _opts in BOT.SCHEMA}
        self.assertEqual(defaults["expected_mt5_login"], 26917887)
        self.assertEqual(defaults["expected_mt5_server"], "FivePercentOnline-Real")
        self.assertFalse(defaults["optimizer_on"])
        self.assertTrue(defaults["governor_on"])
        cfg = BOT.Cfg()
        cfg.set("rg_account_id", "the5ers-account")
        bot = BOT.Bot(cfg, log=lambda _msg: None)
        bot.risk.remote = {
            "risk_per_trade_pct": 0.50,
            "strategy_risk_pct": {"wick": 0.40},
            "symbol_strategies": {"GBPUSD": "wick"},
            "risk_by_symbol_strategy_pct": {"GBPUSD": {"wick": 0.25}},
        }
        self.assertEqual(bot.risk.symbol_strategy("GBPUSD.a"), "wick")
        self.assertAlmostEqual(bot.risk.effective_risk_pct("GBPUSD.a", 4), 0.25)
        self.assertIsNone(bot.fonda.asset("EURJPY"))
        self.assertEqual(bot.fonda.asset("USDJPY.pro"), "usdjpy")

if __name__ == "__main__":
    unittest.main()
