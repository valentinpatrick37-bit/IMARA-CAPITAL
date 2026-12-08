import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from imara_bot_remote_switches_fixed import Fonda


class DummyBot:
    def __init__(self):
        self.C = SimpleNamespace(fonda_thr=0.30, tg_ev_fonda=False)
        self.started = False
        self.logs = []

    def log(self, message):
        self.logs.append(message)

    def tg(self, message):
        self.logs.append(message)


class FondaPerSymbolGateTests(unittest.TestCase):
    def make_fonda(self, symbols, ages=None):
        bot = DummyBot()
        fonda = Fonda(bot)
        now = datetime.now(timezone.utc).isoformat()
        score_rows = [
            {
                "symbol": symbol,
                "final_score": score,
                "fusion_quality": "PARTIAL",
                "engine_version": "test",
                "created_at": (datetime.now(timezone.utc) - timedelta(minutes=(ages or {}).get(symbol, 0))).isoformat(),
            }
            for symbol, score in symbols.items()
        ]
        auto_row = {
            "final_scores": {"usd": 25},
            "final_quality": "PARTIAL",
            "generated_at": now,
            "engine_version": "test",
        }

        def fake_get(table, params):
            if table == "app_settings":
                return [{"data": {"gate_enabled": True, "gate_threshold": 30}}]
            if table == "fonda_scores":
                return score_rows
            if table == "fonda_auto":
                return [auto_row]
            return []

        fonda._cfg = lambda: ("https://example.invalid", "key", "uid", {})
        fonda._get = fake_get
        fonda.refresh()
        return fonda

    def test_all_four_central_scores_are_loaded_and_used(self):
        fonda = self.make_fonda({
            "XAUUSD": 0.10,
            "EURUSD": -0.80,
            "GBPUSD": -0.75,
            "USDJPY": 0.70,
        })

        self.assertEqual(fonda.direction("GBPUSD.a"), "BEAR")
        self.assertEqual(fonda.direction("USDJPYm"), "BULL")
        self.assertFalse(fonda.allows("GBPUSD.a", 1)[0])
        self.assertTrue(fonda.allows("GBPUSD.a", -1)[0])
        self.assertFalse(fonda.allows("USDJPYm", -1)[0])
        self.assertTrue(fonda.allows("USDJPYm", 1)[0])

    def test_missing_symbol_score_fails_closed_for_that_symbol(self):
        fonda = self.make_fonda({"XAUUSD": 0.10, "EURUSD": -0.80})

        self.assertEqual(fonda.direction("GBPUSD"), "INDISPONIBLE")
        allowed, reason = fonda.allows("GBPUSD", 1)
        self.assertFalse(allowed)
        self.assertIn("sans score exploitable", reason)

    def test_recap_includes_all_four_instruments_and_reports_oldest_score_age(self):
        fonda = self.make_fonda(
            {"XAUUSD": 0.10, "EURUSD": -0.80, "GBPUSD": -0.75, "USDJPY": 0.70},
            {"XAUUSD": 2, "EURUSD": 10, "GBPUSD": 5, "USDJPY": 7},
        )

        self.assertAlmostEqual(fonda.age_min, 10.0, delta=0.2)
        recap = fonda.recap_text()
        self.assertIn("XAUUSD", recap)
        self.assertIn("EURUSD", recap)
        self.assertIn("GBPUSD", recap)
        self.assertIn("USDJPY", recap)
        self.assertIn("Fraîcheur max", recap)

    def test_symbols_without_a_central_fonda_mapping_remain_unmapped(self):
        fonda = self.make_fonda({"XAUUSD": 0.10})
        self.assertIsNone(fonda.asset("EURJPYm"))


if __name__ == "__main__":
    unittest.main()
