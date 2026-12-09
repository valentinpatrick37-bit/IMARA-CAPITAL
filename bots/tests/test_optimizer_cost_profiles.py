import json
import os
import sys
import unittest
from types import SimpleNamespace

# The bot uses sibling-module imports when launched from the bots directory.
# Add that directory explicitly when unittest imports the package from repo root.
BOTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BOTS_DIR not in sys.path:
    sys.path.insert(0, BOTS_DIR)

from bots.imara_bot_remote_switches_fixed import Cfg, optimizer_cost_profile


class OptimizerCostProfileTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Cfg()
        self.account = SimpleNamespace(
            server="FivePercentOnline-Real", login=123456, currency="USD"
        )

    def test_measured_broker_symbol_profile_is_resolved(self):
        profile = optimizer_cost_profile(self.cfg, self.account, "XAUUSD")
        self.assertIsNotNone(profile)
        self.assertAlmostEqual(profile["commission_per_lot_round_turn"], 7.3582)
        self.assertEqual(profile["account_currency"], "USD")

    def test_unknown_symbol_is_blocked_instead_of_assuming_zero(self):
        self.assertIsNone(optimizer_cost_profile(self.cfg, self.account, "USDJPY"))

    def test_unknown_broker_is_blocked(self):
        account = SimpleNamespace(server="UnknownBroker-Real", login=123456, currency="USD")
        self.assertIsNone(optimizer_cost_profile(self.cfg, account, "EURUSD"))

    def test_account_specific_profile_overrides_broker_profile(self):
        profiles = json.loads(self.cfg.optimizer_cost_profiles_json)
        profiles["FivePercentOnline-Real|123456"] = {
            "EURUSD": {
                "commission_per_lot_round_turn": 5.25,
                "account_currency": "USD",
                "commission_source": "account-specific test",
                "commission_confidence": "high",
            }
        }
        self.cfg.set("optimizer_cost_profiles_json", json.dumps(profiles))
        profile = optimizer_cost_profile(self.cfg, self.account, "EURUSD")
        self.assertAlmostEqual(profile["commission_per_lot_round_turn"], 5.25)
        self.assertEqual(profile["profile_key"], "FivePercentOnline-Real|123456")

    def test_currency_mismatch_is_blocked(self):
        profiles = json.loads(self.cfg.optimizer_cost_profiles_json)
        profiles["FivePercentOnline-Real"]["EURUSD"]["account_currency"] = "EUR"
        self.cfg.set("optimizer_cost_profiles_json", json.dumps(profiles))
        self.assertIsNone(optimizer_cost_profile(self.cfg, self.account, "EURUSD"))


if __name__ == "__main__":
    unittest.main()
