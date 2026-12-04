import unittest
from datetime import datetime, timezone

from fonda_engine_v1_3_0 import (
    build_final_macro,
    build_fusion_record,
    shared_market_momentum_score,
)


class UnifiedFondaTests(unittest.TestCase):
    def _v13(self):
        return {
            "quality": "FULL",
            "auto_pillars": {
                "usd": {"inflation": 1, "labor": 1, "yields": 1},
                "eur": {"hicp": 1, "growth": 1, "spread": 1},
                "gold": {"real": 1, "usd": 1},
            },
            "coverage_weight_pct": {"usd": 60, "eur": 60, "gold": 60},
        }

    def test_auto_macro_coverage_is_explicit_when_manual_inputs_absent(self):
        result = build_final_macro(self._v13(), {"manual_confirmed": False, "manual_pillars": {}})
        self.assertEqual(result["coverage_pct"]["usd"], 60.0)
        self.assertEqual(result["coverage_pct"]["eur"], 60.0)
        self.assertEqual(result["coverage_pct"]["gold"], 60.0)
        self.assertEqual(result["quality"], "PARTIAL")
        self.assertEqual(result["scores"]["usd"], 50.0)
        self.assertEqual(result["scores"]["xauusd"], 50.0)

    def test_confirmed_app_inputs_complete_macro_coverage(self):
        manual = {
            "manual_confirmed": True,
            "manual_pillars": {
                "usd": {"fed": 1, "risk": 1},
                "eur": {"ecb": 1, "risk": 1},
                "gold": {"haven": 1, "flows": 1, "cb": 1},
            },
        }
        result = build_final_macro(self._v13(), manual)
        self.assertEqual(result["coverage_pct"]["usd"], 100.0)
        self.assertEqual(result["coverage_pct"]["eur"], 100.0)
        self.assertEqual(result["coverage_pct"]["gold"], 100.0)
        self.assertEqual(result["quality"], "FULL")
        self.assertEqual(result["scores"]["usd"], 50.0)
        self.assertEqual(result["scores"]["eurusd"], 0.0)
        self.assertEqual(result["scores"]["xauusd"], 50.0)

    def test_auto_pillars_override_only_automated_manual_fields(self):
        manual = {
            "manual_confirmed": True,
            "manual_pillars": {
                "usd": {"fed": -2, "inflation": -2, "labor": -2, "yields": -2, "risk": 2},
                "eur": {"ecb": 1, "hicp": -2, "growth": -2, "spread": -2, "risk": 1},
                "gold": {"real": -2, "usd": -2, "haven": 2, "flows": 1, "cb": 1},
            },
        }
        result = build_final_macro(self._v13(), manual)
        self.assertEqual(result["pillars"]["usd"]["fed"], -2)
        self.assertEqual(result["pillars"]["usd"]["risk"], 2)
        self.assertEqual(result["pillars"]["usd"]["inflation"], 1)
        self.assertEqual(result["pillars"]["gold"]["real"], 1)

    def test_market_momentum_requires_fresh_shared_candles(self):
        stale = {"trend_available": True, "history_age_calendar_days": 8, "change_5d_pct": 1.0, "change_1d_pct": 0.2}
        missing = {"trend_available": False, "history_age_calendar_days": 1, "change_5d_pct": 1.0}
        fresh = {"trend_available": True, "history_age_calendar_days": 1, "change_5d_pct": 1.0, "change_1d_pct": 0.2}
        self.assertIsNone(shared_market_momentum_score(stale))
        self.assertIsNone(shared_market_momentum_score(missing))
        self.assertGreater(shared_market_momentum_score(fresh), 0)

    def test_manual_confirmed_value_fills_a_missing_automatic_pillar(self):
        v13 = {
            "auto_pillars": {
                "usd": {"inflation": None, "labor": 1, "yields": 1},
                "eur": {"hicp": 1, "growth": 1, "spread": 1},
                "gold": {"real": 1, "usd": 1},
            },
            "coverage_weight_pct": {"usd": 40, "eur": 60, "gold": 60},
        }
        manual = {
            "manual_confirmed": True,
            "manual_pillars": {"usd": {"inflation": 2}},
        }
        result = build_final_macro(v13, manual)
        self.assertEqual(result["coverage_pct"]["usd"], 60.0)
        self.assertIsNotNone(result["scores"]["usd"])
        self.assertEqual(result["pillars"]["usd"]["inflation"], 2)

    def test_low_macro_coverage_is_unavailable_not_neutral(self):
        v13 = {
            "auto_pillars": {
                "usd": {"inflation": 1},
                "eur": {"hicp": 1},
                "gold": {"real": 1},
            },
            "coverage_weight_pct": {"usd": 20, "eur": 20, "gold": 35},
        }
        result = build_final_macro(v13, {"manual_confirmed": False, "manual_pillars": {}})
        self.assertIsNone(result["scores"]["usd"])
        self.assertEqual(result["biases"]["usd"], "UNAVAILABLE")
        self.assertEqual(result["quality"], "MINIMAL")

    def test_fusion_is_60_40_and_marks_missing_component_partial(self):
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        full = build_fusion_record(
            "user", "XAUUSD", 60.0, 60.0, 0.20, "PARTIAL", 35.0,
            {"provider": "BiQuote", "history_as_of": "2026-12-04"}, now,
        )
        self.assertEqual(full["final_score"], 0.44)
        self.assertEqual(full["bias"], "BULL")
        self.assertEqual(full["fusion_quality"], "FULL")

        macro_only = build_fusion_record("user", "EURUSD", -20.0, 60.0, None, "PARTIAL", 35.0, {}, now)
        self.assertEqual(macro_only["final_score"], -0.2)
        self.assertEqual(macro_only["fusion_quality"], "PARTIAL")

        unavailable = build_fusion_record("user", "EURUSD", None, 0.0, None, "NONE", 35.0, {}, now)
        self.assertIsNone(unavailable["final_score"])
        self.assertEqual(unavailable["bias"], "UNAVAILABLE")
        self.assertEqual(unavailable["fusion_quality"], "NONE")


if __name__ == "__main__":
    unittest.main()
