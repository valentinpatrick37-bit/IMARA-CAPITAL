import unittest
from bots.strategy_governor import StrategyGovernor
from bots.strategy_optimizer import GRIDS, metrics, robustness_score

class GovernorTests(unittest.TestCase):
    def test_asian_optimizer_parameters_do_not_overlap(self):
        reint = set(GRIDS["asian_reint"])
        breakout = set(GRIDS["asian_brk"])
        self.assertTrue(reint.isdisjoint(breakout))
        self.assertNotIn("arRRFixed", reint | breakout)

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

    def test_breakeven_rows_do_not_trigger_governor_win_or_loss_streaks(self):
        g = StrategyGovernor(min_watch_trades=12)
        rows = []
        for i in range(1, 13):
            rows.append({"id": i, "stat": 2, "R": -0.02, "open": i, "close": i + 1})
        state, event = g.evaluate("XAUUSD", "ema", rows)
        self.assertEqual(state.state, "ACTIVE")
        self.assertIsNone(event)
        self.assertEqual(state.metrics["trades"], 12)
        self.assertEqual(state.metrics["decisive_trades"], 0)
        self.assertEqual(state.metrics["breakeven_trades"], 12)
        self.assertEqual(state.metrics["win_rate"], 0.0)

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
