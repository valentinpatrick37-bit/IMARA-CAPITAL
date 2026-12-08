import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

# The production bot imports sibling modules by filename.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from imara_bot_remote_switches_fixed import Sim, ohlc_exit_fill, round_turn_slippage_r


class SimReplayFillTests(unittest.TestCase):
    def make_sim(self, side=1):
        sig = SimpleNamespace(
            side=side,
            entry=100.0,
            sl=99.0 if side == 1 else 101.0,
            tp=102.0 if side == 1 else 98.0,
            mgmt=SimpleNamespace(
                useBE=False, beT=1.0, beP=0.0,
                useTr=False, trT=2.0, trP=1.0,
                useFo=False, foT=3.0, foS=1.0, foL=1.0,
            ),
            rr=2.0,
            cost_r=0.0,
        )
        return Sim(sig, 10)

    def test_long_target_gap_fills_at_open_even_if_later_low_hits_stop(self):
        sim = self.make_sim(1)
        sim.manage(o=103.0, h=104.0, l=98.0, t=11)
        self.assertEqual(sim.stat, 1)
        self.assertAlmostEqual(sim.R, 3.0)

    def test_short_target_gap_fills_at_open_even_if_later_high_hits_stop(self):
        sim = self.make_sim(-1)
        sim.manage(o=97.0, h=102.0, l=96.0, t=11)
        self.assertEqual(sim.stat, 1)
        self.assertAlmostEqual(sim.R, 3.0)

    def test_intrabar_stop_and_target_without_open_gap_is_stop_first(self):
        sim = self.make_sim(1)
        sim.manage(o=100.0, h=103.0, l=98.0, t=11)
        self.assertEqual(sim.stat, -1)
        self.assertAlmostEqual(sim.R, -1.0)

    def test_stop_gap_fills_at_worse_open_price(self):
        sim = self.make_sim(1)
        sim.manage(o=97.5, h=100.0, l=97.0, t=11)
        self.assertEqual(sim.stat, -1)
        self.assertAlmostEqual(sim.R, -2.5)

    def test_wick_long_target_gap_wins_even_if_later_low_hits_stop(self):
        fill, reason = ohlc_exit_fill(1, 103.0, 104.0, 98.0, 99.0, 102.0)
        self.assertEqual(reason, "TP")
        self.assertEqual(fill, 103.0)

    def test_wick_short_target_gap_wins_even_if_later_high_hits_stop(self):
        fill, reason = ohlc_exit_fill(-1, 97.0, 102.0, 96.0, 101.0, 98.0)
        self.assertEqual(reason, "TP")
        self.assertEqual(fill, 97.0)

    def test_wick_intrabar_stop_has_priority_without_opening_gap(self):
        fill, reason = ohlc_exit_fill(1, 100.0, 103.0, 98.0, 99.0, 102.0)
        self.assertEqual(reason, "SL")
        self.assertEqual(fill, 99.0)

    def test_wick_stop_gap_fills_at_adverse_open(self):
        fill, reason = ohlc_exit_fill(-1, 102.5, 103.0, 97.0, 101.0, 98.0)
        self.assertEqual(reason, "SL")
        self.assertEqual(fill, 102.5)

    def test_slippage_is_charged_on_entry_and_exit(self):
        # 2 broker points per side, 0.00001 price per point, 0.001 stop distance.
        self.assertAlmostEqual(round_turn_slippage_r(2.0, 0.00001, 0.001), 0.04)

    def test_slippage_zero_disables_execution_cost(self):
        self.assertEqual(round_turn_slippage_r(0.0, 0.00001, 0.001), 0.0)


if __name__ == "__main__":
    unittest.main()
