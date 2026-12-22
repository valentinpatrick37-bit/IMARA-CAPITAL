import unittest

from bots.strategy_optimizer import optimize


class WhatIfScenarioTests(unittest.TestCase):
    def test_optimizer_returns_best_plus_three_alternatives(self):
        split = 100
        base = {"qualityM5": 50, "tpM5R": 1.0, "pbSLBufferPips": 3.0}

        def evaluate(params):
            # Baseline is deliberately weaker on the untouched test segment.
            strength = 0.1 if params == base else 0.5
            rows = []
            for i in range(40):
                rows.append({
                    "stat": 1,
                    "open": i * 10 + 1,
                    "close": i * 10 + 5,
                    "R": strength if i % 4 else -0.05,
                })
            return rows

        result = optimize(
            "ema", base, evaluate, split_time=split,
            min_train_trades=5, min_test_trades=5,
        )
        self.assertEqual(result["status"], "proposal")
        self.assertIn("best", result)
        self.assertEqual(len(result["alternatives"]), 3)
        self.assertEqual(len([result["best"], *result["alternatives"]]), 4)
        self.assertTrue(all(x["test"]["net_r"] > 0 for x in [result["best"], *result["alternatives"]]))


if __name__ == "__main__":
    unittest.main()
