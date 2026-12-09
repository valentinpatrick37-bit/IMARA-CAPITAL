import unittest
from bots.strategy_governor import StrategyGovernor
from bots.strategy_optimizer import (metrics, optimize, optimize_walk_forward,
                                     robustness_score, validate_proposal_params)

class OptimizerRiskMetricTests(unittest.TestCase):
    def test_metrics_include_standardized_equity_drawdown(self):
        rows = [
            {"stat": 1, "R": 2.0, "open": 1, "close": 2},
            {"stat": -1, "R": -1.0, "open": 3, "close": 4},
            {"stat": -1, "R": -1.0, "open": 5, "close": 6},
        ]
        result = metrics(rows)
        self.assertAlmostEqual(result["max_dd_pct_at_1pct_risk"], 1.99, places=2)
        self.assertIn("return_pct_at_1pct_risk", result)

    def test_entry_grid_size_matches_declared_parameter_dimensions(self):
        from bots.strategy_optimizer import GRIDS
        expected_sizes = {"ema": 64, "asian_reint": 64, "asian_brk": 64, "wick": 16}
        for strategy, grid in GRIDS.items():
            combinations = 1
            for values in grid.values():
                combinations *= len(values)
            self.assertEqual(combinations, expected_sizes[strategy], strategy)

    def test_ranking_penalizes_drawdown_and_small_samples(self):
        base = {
            "trades": 100, "expectancy_r": 0.2, "recovery": 2.0,
            "profit_factor": 1.6, "max_dd_r": 4.0,
            "max_dd_pct_at_1pct_risk": 4.0, "monthly_stability": 1.0,
            "max_loss_streak": 4,
        }
        high_dd = dict(base, max_dd_r=12.0, max_dd_pct_at_1pct_risk=12.0)
        small_sample = dict(base, trades=10)
        self.assertGreater(robustness_score(base), robustness_score(high_dd))
        self.assertGreater(robustness_score(base), robustness_score(small_sample))


class OptimizerProposalValidationTests(unittest.TestCase):
    def test_valid_grid_proposal_is_accepted(self):
        params = {"wk_iScoreMin": 70, "wk_iAtrMult": 0.3, "wk_iTrailR": 1.5}
        self.assertEqual(validate_proposal_params("wick", params), params)

    def test_out_of_grid_or_injected_parameters_are_rejected(self):
        self.assertIsNone(validate_proposal_params("wick", {
            "wk_iScoreMin": 0, "wk_iAtrMult": 0.3, "wk_iTrailR": 1.5,
        }))
        self.assertIsNone(validate_proposal_params("wick", {
            "wk_iScoreMin": 70, "wk_iAtrMult": 0.3, "wk_iTrailR": 1.5,
            "execute_trades": True,
        }))

    def test_non_finite_and_boolean_values_are_rejected(self):
        self.assertIsNone(validate_proposal_params("ema", {
            "qualityM5": True, "tpM5R": 2.0, "pbSLBufferPips": 8.0,
        }))
        self.assertIsNone(validate_proposal_params("ema", {
            "qualityM5": 70, "tpM5R": float("nan"), "pbSLBufferPips": 8.0,
        }))


class GovernorTests(unittest.TestCase):
    def test_manual_off_overrides_auto(self):
        g = StrategyGovernor()
        g.set_manual("XAUUSD", "ema", "OFF")
        allowed, risk, _ = g.effective("XAUUSD", "ema")
        self.assertFalse(allowed)
        self.assertEqual(risk, 0.0)

    def test_watch_after_persistent_negative_edge(self):
        g = StrategyGovernor(min_watch_trades=12)
        rows = [{"stat": -1, "R": -1.0, "open": i, "close": i + 1} for i in range(1, 13)]
        state, event = g.evaluate("XAUUSD", "ema", rows)
        self.assertEqual(state.state, "WATCH")
        self.assertEqual(event["to"], "WATCH")
        self.assertEqual(state.risk_multiplier, 0.5)

    def test_manual_off_requires_new_ghost_trades_before_reactivation(self):
        g = StrategyGovernor(min_reactivate_trades=20)
        prior = [{"stat": 1, "R": 0.5, "open": i, "close": i + 1} for i in range(1, 21)]
        state, _ = g.evaluate("XAUUSD", "ema", prior)
        g.set_manual("XAUUSD", "ema", "OFF")
        g.set_manual("XAUUSD", "ema", "AUTO")
        state, event = g.evaluate("XAUUSD", "ema", prior)
        self.assertEqual(state.state, "OFF")
        self.assertIsNone(event)

    def test_governor_reactivation_requires_post_off_ghost_edge(self):
        g = StrategyGovernor(min_watch_trades=12, min_off_trades=25,
                             min_reactivate_trades=5, probation_trades=2)
        rows = [{"id": i, "stat": -1, "R": -1.0, "open": i, "close": i + 1} for i in range(1, 13)]
        state, event = g.evaluate("GBPUSD", "wick", rows)
        self.assertEqual(state.state, "WATCH")
        for i in range(13, 26):
            rows.append({"id": i, "stat": -1, "R": -1.0, "open": i, "close": i + 1})
        state, event = g.evaluate("GBPUSD", "wick", rows)
        self.assertEqual(state.state, "OFF")
        for i in range(26, 31):
            rows.append({"id": i, "stat": 1, "R": 0.5, "open": i, "close": i + 1})
        state, event = g.evaluate("GBPUSD", "wick", rows)
        self.assertEqual(state.state, "PROBATION")
        for i in range(31, 33):
            rows.append({"id": i, "stat": 1, "R": 0.5, "open": i, "close": i + 1})
        state, event = g.evaluate("GBPUSD", "wick", rows)
        self.assertEqual(state.state, "ACTIVE")

    def test_new_trade_is_seen_when_history_window_length_is_constant(self):
        g = StrategyGovernor(min_watch_trades=12)
        rows = [{"id": i, "stat": -1, "R": -0.2, "open": i, "close": i + 1} for i in range(1, 13)]
        state, _ = g.evaluate("XAUUSD", "ema", rows)
        previous_key = state.last_evaluated_key
        rows = rows[1:] + [{"id": 13, "stat": -1, "R": -0.2, "open": 13, "close": 14}]
        state, _ = g.evaluate("XAUUSD", "ema", rows)
        self.assertNotEqual(state.last_evaluated_key, previous_key)

    def test_metric_drawdown(self):
        m = metrics([
            {"stat": 1, "R": 2.0, "open": 1, "close": 2},
            {"stat": -1, "R": -1.0, "open": 3, "close": 4},
            {"stat": -1, "R": -1.0, "open": 5, "close": 6},
        ])
        self.assertEqual(m["net_r"], 0.0)
        self.assertEqual(m["max_dd_r"], 2.0)
        self.assertTrue(robustness_score(m) < 10)

class OptimizerWindowTests(unittest.TestCase):
    def setUp(self):
        self.start = 1_800_000_000
        self.split = self.start + 30 * 86400
        self.end = self.start + 60 * 86400
        self.rows = []
        for day in range(60):
            opened = self.start + day * 86400 + 60
            self.rows.append({"stat": 1, "open": opened, "close": opened + 300, "R": 0.10})

    def test_60d_window_has_30d_train_and_30d_holdout(self):
        def evaluate(params):
            uplift = 0.10 if params.get("qualityM5") != 70 else 0.0
            return [dict(row, R=row["R"] + uplift) for row in self.rows]
        result = optimize(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0}, evaluate,
            window_start=self.start, split_time=self.split, window_end=self.end + 1,
            min_train_trades=20, min_test_trades=20,
        )
        self.assertEqual(result["status"], "proposal")
        best = result["best"]
        self.assertEqual(best["train"]["trades"], 30)
        self.assertEqual(best["test"]["trades"], 30)
        self.assertEqual(best["window_60d"]["trades"], 60)
        self.assertGreater(best["window_30d"]["net_r"], result["baseline"]["window_30d"]["net_r"])

    def test_walk_forward_uses_three_non_overlapping_forward_test_folds(self):
        def evaluate(params):
            uplift = 0.10 if params.get("qualityM5") != 70 else 0.0
            return [dict(row, R=row["R"] + uplift) for row in self.rows]
        result = optimize_walk_forward(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0},
            evaluate, window_start=self.start, window_end=self.end,
            train_days=30, test_days=10, step_days=10,
            min_train_trades=30, min_test_trades=10,
        )
        self.assertEqual(result["status"], "proposal")
        self.assertEqual(result["folds"], 3)
        self.assertEqual([m["trades"] for m in result["best"]["fold_test"]], [10, 10, 10])
        self.assertTrue(all(m["expectancy_r"] > 0 for m in result["best"]["fold_test"]))
        self.assertEqual(result["best"]["window_60d"]["trades"], 60)
        # Overlapping training folds must not inflate the aggregate training sample.
        self.assertEqual(result["best"]["train"]["trades"], 50)
        self.assertEqual(result["baseline"]["train"]["trades"], 50)

    def test_walk_forward_falls_back_to_next_ranked_candidate_after_oos_failure(self):
        def evaluate(params):
            quality = params.get("qualityM5", 70)
            rows = []
            for row in self.rows:
                day = int((row["open"] - self.start) // 86400)
                if quality == 60:
                    value = 0.50 if day < 30 else -0.50
                elif quality == 65:
                    value = 0.30 if day < 30 else 0.20
                else:
                    value = 0.10
                rows.append(dict(row, R=value))
            return rows
        result = optimize_walk_forward(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0},
            evaluate, window_start=self.start, window_end=self.end,
            train_days=30, test_days=10, step_days=10,
            min_train_trades=30, min_test_trades=10,
        )
        self.assertEqual(result["status"], "proposal")
        self.assertEqual(result["best"]["params"]["qualityM5"], 65)
        self.assertTrue(all(m["expectancy_r"] > 0 for m in result["best"]["fold_test"]))

    def test_walk_forward_rejects_candidate_with_negative_final_fold(self):
        def evaluate(_params):
            rows = []
            for row in self.rows:
                value = -0.5 if row["open"] >= self.start + 50 * 86400 else 0.2
                rows.append(dict(row, R=value))
            return rows
        result = optimize_walk_forward(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0},
            evaluate, window_start=self.start, window_end=self.end,
            train_days=30, test_days=10, step_days=10,
            min_train_trades=30, min_test_trades=10,
        )
        self.assertEqual(result["status"], "no_robust_candidate")
        self.assertIn("chaque fenêtre", result["reason"])

    def test_trades_outside_window_are_excluded(self):
        def evaluate(_params):
            return ([{"stat": 1, "open": self.start - 86400, "close": self.start - 80000, "R": 50.0}]
                    + self.rows +
                    [{"stat": 1, "open": self.end + 100, "close": self.end + 200, "R": 50.0}])
        result = optimize(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0}, evaluate,
            window_start=self.start, split_time=self.split, window_end=self.end + 1,
            min_train_trades=20, min_test_trades=20,
        )
        self.assertEqual(result["baseline"]["window_60d"]["trades"], 60)
        self.assertAlmostEqual(result["baseline"]["window_60d"]["net_r"], 6.0)

    def test_trades_crossing_split_are_excluded_from_both_segments(self):
        crossing = {"stat": 1, "open": self.split - 60, "close": self.split + 60, "R": 25.0}
        def evaluate(_params):
            return self.rows + [crossing]
        result = optimize(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0}, evaluate,
            window_start=self.start, split_time=self.split, window_end=self.end + 1,
            min_train_trades=20, min_test_trades=20,
        )
        self.assertEqual(result["baseline"]["train"]["trades"], 30)
        self.assertEqual(result["baseline"]["test"]["trades"], 30)
        self.assertEqual(result["baseline"]["window_60d"]["trades"], 61)  # full 60d sample includes split-crossing trade

    def test_trade_closed_after_window_end_is_excluded(self):
        late_close = {"stat": 1, "open": self.end - 60, "close": self.end + 600, "R": 25.0}
        def evaluate(_params):
            return self.rows + [late_close]
        result = optimize(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0}, evaluate,
            window_start=self.start, split_time=self.split, window_end=self.end + 1,
            min_train_trades=20, min_test_trades=20,
        )
        self.assertEqual(result["baseline"]["window_60d"]["trades"], 60)
        self.assertEqual(result["baseline"]["test"]["trades"], 30)


if __name__ == "__main__":
    unittest.main()
