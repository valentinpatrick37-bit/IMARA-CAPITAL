import unittest
from bots.strategy_governor import StrategyGovernor
from bots.strategy_optimizer import metrics, robustness_score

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

    def test_metric_drawdown(self):
        m = metrics([
            {"stat": 1, "R": 2.0, "open": 1, "close": 2},
            {"stat": -1, "R": -1.0, "open": 3, "close": 4},
            {"stat": -1, "R": -1.0, "open": 5, "close": 6},
        ])
        self.assertEqual(m["net_r"], 0.0)
        self.assertEqual(m["max_dd_r"], 2.0)
        self.assertTrue(robustness_score(m) < 10)

if __name__ == "__main__":
    unittest.main()
