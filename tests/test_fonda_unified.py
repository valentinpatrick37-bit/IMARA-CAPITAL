import unittest
from datetime import datetime, timedelta, timezone

from fonda_engine_v1_3_0 import (
    _fonda_h4_z_from_bars,
    _grouped_surprise_sum,
    _surprise_family,
    build_final_macro,
    build_fusion_record,
    _publication_errors,
    _normalize_calendar_country,
)


class UnifiedFondaTests(unittest.TestCase):
    def test_publication_failure_in_final_fusion_is_not_reported_as_success(self):
        self.assertEqual(_publication_errors({"fonda_auto": "ok", "fusion_error": "permission denied"}),
                         ["fusion_error: permission denied"])
        self.assertEqual(_publication_errors({"fonda_auto": "ok", "fonda_scores": "ok"}), [])
        self.assertEqual(_publication_errors({"publish_error": "context query failed"}),
                         ["publish_error: context query failed"])

    def test_gb_jp_calendar_publication_names_map_to_expected_macro_families(self):
        self.assertEqual(_surprise_family("UK CPI y/y"), ("inflation", 1, 0.25))
        self.assertEqual(_surprise_family("UK Claimant Count Change"), ("labor", -1, 0.10))
        self.assertEqual(_surprise_family("UK Average Weekly Earnings 3m/y"), ("labor", 1, 0.20))
        self.assertEqual(_surprise_family("Japan Labour Cash Earnings y/y"), ("labor", 1, 0.20))
        self.assertEqual(_surprise_family("Japan Household Spending y/y"), ("growth", 1, 0.20))
        self.assertEqual(_surprise_family("Japan GDP q/q"), ("growth", 1, 0.20))
        self.assertIsNone(_surprise_family("BoJ monetary policy statement"))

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

    def test_original_h4_fonda_formula_uses_only_closed_bars(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        bars = []
        for i in range(100):
            close = 2000.0 + i * 0.35
            bars.append({
                "openTime": (start + timedelta(hours=4 * i)).isoformat(),
                "high": close + 0.8,
                "low": close - 0.8,
                "close": close,
            })
        # A provider's still-open H4 candle must not alter the published score.
        bars.append({
            "openTime": (start + timedelta(hours=4 * 100)).isoformat(),
            "high": 3000.0, "low": 1000.0, "close": 2900.0, "isOpen": True,
        })
        score = _fonda_h4_z_from_bars(bars)
        self.assertIsNotNone(score)
        self.assertGreater(score, 0.0)
        self.assertLessEqual(score, 1.0)
        self.assertIsNone(_fonda_h4_z_from_bars(bars[:79]))

    def test_absence_of_published_surprises_is_not_scored_as_neutral(self):
        no_events = {"labor": []}
        in_line_event = {"labor": [{"name": "Nonfarm Payrolls", "surprise_z": 0.0}]}
        self.assertIsNone(_grouped_surprise_sum({"labor": 0.0}, no_events, ("labor",)))
        self.assertEqual(_grouped_surprise_sum({"labor": 0.0}, in_line_event, ("labor",)), 0.0)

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
            "manual_pillars": {"usd": {"fed": 2}},
            "manual_touched": ["usd.fed"],
        }
        result = build_final_macro(v13, manual)
        self.assertEqual(result["coverage_pct"]["usd"], 70.0)
        self.assertIsNotNone(result["scores"]["usd"])
        self.assertEqual(result["pillars"]["usd"]["fed"], 2)

    def test_global_quality_is_partial_when_some_core_assets_are_gateable(self):
        # December 7 live snapshot: USD and Gold have >=50% verified pillar
        # coverage, while EUR has only 40%. Valid legs must remain publishable.
        v13 = {
            "auto_pillars": {
                "usd": {"inflation": 0, "labor": -1, "yields": 2},
                "eur": {"hicp": 0, "growth": 0},
                "gold": {"real": -2, "usd": -2},
            },
            "coverage_weight_pct": {"usd": 60, "eur": 40, "gold": 60},
        }
        result = build_final_macro(v13, {"manual_confirmed": False, "manual_pillars": {}})
        self.assertEqual(result["quality"], "PARTIAL")
        self.assertIsNotNone(result["scores"]["usd"])
        self.assertIsNotNone(result["scores"]["xauusd"])
        self.assertIsNone(result["scores"]["eur"])
        self.assertEqual(result["biases"]["eur"], "UNAVAILABLE")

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

    def test_explicit_manual_neutral_is_covered_but_untouched_zero_is_not(self):
        v13 = {
            "auto_pillars": {
                "usd": {"inflation": None, "labor": None, "yields": None},
                "eur": {"hicp": 1, "growth": 1, "spread": 1},
                "gold": {"real": 1, "usd": 1},
            },
            "coverage_weight_pct": {"usd": 0, "eur": 60, "gold": 60},
        }
        manual = {
            "manual_confirmed": True,
            "manual_pillars": {"usd": {"fed": 0, "risk": 0}},
            "manual_touched": ["usd.fed"],
        }
        result = build_final_macro(v13, manual)
        self.assertEqual(result["coverage_pct"]["usd"], 30.0)
        self.assertIsNone(result["scores"]["usd"])
        self.assertEqual(result["pillars"]["usd"]["fed"], 0)

    def test_legacy_zero_defaults_are_not_assumed_to_be_manual_neutral(self):
        v13 = {
            "auto_pillars": {
                "usd": {"inflation": None, "labor": None, "yields": None},
                "eur": {"hicp": 1, "growth": 1, "spread": 1},
                "gold": {"real": 1, "usd": 1},
            },
            "coverage_weight_pct": {"usd": 0, "eur": 60, "gold": 60},
        }
        manual = {
            "manual_confirmed": True,
            "manual_pillars": {"usd": {"fed": 0, "risk": 0}},
        }
        result = build_final_macro(v13, manual)
        self.assertEqual(result["coverage_pct"]["usd"], 0.0)
        self.assertIsNone(result["scores"]["usd"])
        self.assertEqual(result["biases"]["usd"], "UNAVAILABLE")

    def test_gbp_and_jpy_require_currency_coverage_before_pair_scores(self):
        v13 = {
            "auto_pillars": {
                "usd": {"inflation": 0, "labor": 0, "yields": 0},
                "eur": {"hicp": 1, "growth": 1, "spread": 1},
                "gold": {"real": 1, "usd": 1},
                "gbp": {"inflation": 2, "labor": 2, "growth": 2},
                "jpy": {"inflation": -2, "labor": -2, "growth": -2},
            },
        }
        manual = {
            "manual_confirmed": True,
            "manual_pillars": {
                "gbp": {"policy": 2, "spread": 2, "risk": 2},
                "jpy": {"policy": -2, "spread": -2, "risk": -2},
            },
            "manual_touched": [
                "gbp.policy", "gbp.spread", "gbp.risk",
                "jpy.policy", "jpy.spread", "jpy.risk",
            ],
        }
        result = build_final_macro(v13, manual)
        self.assertEqual(result["coverage_pct"]["gbp"], 100.0)
        self.assertEqual(result["coverage_pct"]["jpy"], 100.0)
        self.assertGreater(result["scores"]["gbpusd"], 0)
        self.assertGreater(result["scores"]["usdjpy"], 0)
        self.assertEqual(result["biases"]["gbpusd"], "BULL")
        self.assertEqual(result["biases"]["usdjpy"], "BULL")

    def test_gbp_jpy_untouched_defaults_are_not_neutral_or_gateable(self):
        result = build_final_macro(
            self._v13(),
            {"manual_confirmed": True, "manual_pillars": {"gbp": {"policy": 0}, "jpy": {"policy": 0}},
             "manual_touched": []},
        )
        self.assertIsNone(result["scores"]["gbp"])
        self.assertIsNone(result["scores"]["jpy"])
        self.assertIsNone(result["scores"]["gbpusd"])
        self.assertIsNone(result["scores"]["usdjpy"])
        self.assertEqual(result["biases"]["gbpusd"], "UNAVAILABLE")
        self.assertEqual(result["biases"]["usdjpy"], "UNAVAILABLE")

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



    def test_phase2_fonda_module_matches_unified_engine_for_complete_pillars(self):
        # The Phase 2 API scorer and local FONDA publisher must agree when all
        # five asset pillar sets are complete. This protects the bridge between
        # /v1/fonda/publish (fonda_reports) and the unified publisher.
        import sys
        from pathlib import Path

        backend_path = str(Path(__file__).resolve().parents[1] / "phase2" / "backend")
        if backend_path not in sys.path:
            sys.path.insert(0, backend_path)
        from app.fonda import calculate_scores

        auto = {
            "usd": {"inflation": 2, "labor": 1, "yields": -1},
            "eur": {"hicp": 1, "growth": -1, "spread": 2},
            "gold": {"real": 2, "usd": -2},
            "gbp": {"inflation": 2, "labor": 1, "growth": -1},
            "jpy": {"inflation": -2, "labor": -1, "growth": 1},
        }
        manual = {
            "usd": {"fed": 1, "risk": -1},
            "eur": {"ecb": -1, "risk": 1},
            "gold": {"haven": 1, "flows": -1, "cb": 2},
            "gbp": {"policy": 1, "spread": -1, "risk": 2},
            "jpy": {"policy": -1, "spread": 1, "risk": -2},
        }
        merged = {asset: {**auto[asset], **manual[asset]} for asset in auto}
        touched = [f"{asset}.{pillar}" for asset, fields in manual.items() for pillar in fields]

        unified = build_final_macro(
            {"auto_pillars": auto},
            {"manual_confirmed": True, "manual_pillars": manual, "manual_touched": touched},
        )
        phase2 = calculate_scores(merged)

        for key in ("usd", "eur", "gold", "gbp", "jpy", "xauusd", "eurusd", "gbpusd", "usdjpy"):
            self.assertEqual(unified["scores"][key], phase2[key], msg=f"score mismatch: {key}")


    def test_biquote_country_aliases_map_to_requested_macro_regions(self):
        self.assertEqual(_normalize_calendar_country("UK", "GB"), "GB")
        self.assertEqual(_normalize_calendar_country("GBR", "GB"), "GB")
        self.assertEqual(_normalize_calendar_country("United Kingdom", "GB"), "GB")
        self.assertEqual(_normalize_calendar_country("JPN", "JP"), "JP")
        self.assertEqual(_normalize_calendar_country("Japan", "JP"), "JP")
        self.assertEqual(_normalize_calendar_country("FR", "EU,DE,FR"), "EU")

    def test_biquote_country_aliases_do_not_leak_into_wrong_region(self):
        self.assertIsNone(_normalize_calendar_country("UK", "JP"))
        self.assertIsNone(_normalize_calendar_country("JPN", "GB"))
        self.assertIsNone(_normalize_calendar_country("US", "GB"))
        self.assertIsNone(_normalize_calendar_country("unknown", "EU"))

if __name__ == "__main__":
    unittest.main()
