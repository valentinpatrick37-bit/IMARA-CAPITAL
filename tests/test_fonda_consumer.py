import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bots"))
from imara_bot_remote_switches_fixed import Fonda


class FakeBot:
    def __init__(self):
        self.C = SimpleNamespace(
            fonda_on=True,
            fonda_gate_on=True,
            fonda_block_neutral=False,
        )
        self.started = False
        self.messages = []

    def log(self, message):
        self.messages.append(message)

    def tg(self, message):
        self.messages.append(message)


class FondaConsumerTests(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()
        self.fonda = Fonda(self.bot)
        self.fonda.gate_enabled = True
        self.fonda.gate_threshold = 0.35

    def test_shared_score_label_uses_app_threshold(self):
        self.assertEqual(self.fonda._label(0.36), "BULL")
        self.assertEqual(self.fonda._label(-0.36), "BEAR")
        self.assertEqual(self.fonda._label(0.20), "NEUTRE")

    def test_unavailable_shared_score_blocks_new_entry(self):
        allowed, reason = self.fonda.allows("EURUSD", 1)
        self.assertFalse(allowed)
        self.assertIn("indisponible", reason.lower())

    def test_same_shared_bias_is_applied_to_long_and_short(self):
        self.fonda.available = True
        self.fonda.st["eur"] = "BEAR"
        allowed_long, _ = self.fonda.allows("EURUSD", 1)
        allowed_short, _ = self.fonda.allows("EURUSD", -1)
        self.assertFalse(allowed_long)
        self.assertTrue(allowed_short)

    def test_app_gate_switch_can_disable_the_filter(self):
        self.fonda.gate_enabled = False
        allowed, _ = self.fonda.allows("EURUSD", 1)
        self.assertTrue(allowed)

    def test_gate_settings_are_reloaded_within_30_seconds(self):
        self.bot.C.fonda_refresh_min = 15  # legacy local value must not slow down central gate sync
        self.bot.C.fonda_recap_times = ""
        self.bot.C.dispTz = "UTC"
        self.bot.C.tg_ev_fonda = False
        self.fonda.upd = 0.0
        self.fonda.ev_upd = __import__("time").time()
        calls = []
        self.fonda.refresh = lambda: calls.append("refresh")
        self.fonda.tick()
        self.assertEqual(calls, ["refresh"])

    def test_neutral_is_handled_identically_even_if_legacy_local_switch_differs(self):
        self.fonda.available = True
        self.fonda.st["eur"] = "NEUTRE"
        self.bot.C.fonda_block_neutral = True
        allowed_long, _ = self.fonda.allows("EURUSD", 1)
        allowed_short, _ = self.fonda.allows("EURUSD", -1)
        self.assertTrue(allowed_long)
        self.assertTrue(allowed_short)


if __name__ == "__main__":
    unittest.main()
