import unittest
from bots.strategy_optimizer import metrics, optimize


class StrategyOptimizerWindowTests(unittest.TestCase):
    def setUp(self):
        self.start = 1_800_000_000
        self.split = self.start + 30 * 86400
        self.end = self.start + 60 * 86400
        self.rows = []
        for day in range(60):
            opened = self.start + day * 86400 + 60
            self.rows.append({
                "stat": 1, "open": opened, "close": opened + 300,
                "R": 0.10,
            })

    def test_metrics_include_win_rate_and_loss_streak(self):
        rows = [
            {"stat": 1, "open": 1, "close": 2, "R": 1.0},
            {"stat": -1, "open": 3, "close": 4, "R": -1.0},
            {"stat": -1, "open": 5, "close": 6, "R": -1.0},
            {"stat": 1, "open": 7, "close": 8, "R": 2.0},
        ]
        result = metrics(rows)
        self.assertEqual(result["trades"], 4)
        self.assertEqual(result["max_loss_streak"], 2)
        self.assertEqual(result["win_rate"], 0.5)

    def test_60d_window_is_split_into_30d_train_and_recent_30d_holdout(self):
        def evaluate(params):
            # Candidate parameters improve simulated expectancy vs current settings.
            uplift = 0.10 if params.get("qualityM5") != 70 else 0.0
            return [dict(row, R=row["R"] + uplift) for row in self.rows]

        result = optimize(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0},
            evaluate, window_start=self.start, split_time=self.split,
            window_end=self.end + 1, min_train_trades=20, min_test_trades=20,
        )
        self.assertEqual(result["status"], "proposal")
        best = result["best"]
        self.assertEqual(best["train"]["trades"], 30)
        self.assertEqual(best["test"]["trades"], 30)
        self.assertEqual(best["window_30d"]["trades"], 30)
        self.assertEqual(best["window_60d"]["trades"], 60)
        self.assertGreater(best["window_30d"]["net_r"], result["baseline"]["window_30d"]["net_r"])
        self.assertGreater(best["window_60d"]["net_r"], result["baseline"]["window_60d"]["net_r"])

    def test_rows_outside_requested_window_are_excluded(self):
        def evaluate(_params):
            return [
                {"stat": 1, "open": self.start - 86400, "close": self.start - 80000, "R": 50.0},
                *self.rows,
                {"stat": 1, "open": self.end + 100, "close": self.end + 200, "R": 50.0},
            ]

        result = optimize(
            "ema", {"qualityM5": 70, "tpM5R": 2.0, "pbSLBufferPips": 8.0},
            evaluate, window_start=self.start, split_time=self.split,
            window_end=self.end + 1, min_train_trades=20, min_test_trades=20,
        )
        self.assertEqual(result["baseline"]["window_60d"]["trades"], 60)
        self.assertAlmostEqual(result["baseline"]["window_60d"]["net_r"], 6.0)


if __name__ == "__main__":
    unittest.main()
