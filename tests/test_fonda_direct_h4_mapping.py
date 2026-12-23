import importlib.util
import unittest
from pathlib import Path

ENGINE_PATH = Path(__file__).resolve().parents[1] / "fonda_engine_v1_3_0.py"
SPEC = importlib.util.spec_from_file_location("fonda_engine_h4_test", ENGINE_PATH)
ENGINE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(ENGINE)


class FondaDirectH4MappingTests(unittest.TestCase):
    @staticmethod
    def feed(symbol, score):
        return {"available": True, "symbol": symbol, "score": score}

    def test_each_instrument_uses_its_own_h4_feed(self):
        dxy = self.feed("DXY", 0.11)
        xau = self.feed("XAUUSD", 0.22)
        eur = self.feed("EURUSD", -0.33)
        gbp = self.feed("GBPUSD", 0.44)
        jpy = self.feed("USDJPY", -0.55)
        eurjpy = self.feed("EURJPY", 0.66)

        scores, details, quality = ENGINE._build_fonda_technical_mapping(dxy, xau, eur, gbp, jpy, eurjpy)

        self.assertEqual(scores["xauusd"], 0.22)
        self.assertEqual(scores["gold"], 0.22)
        self.assertEqual(scores["eurusd"], -0.33)
        self.assertEqual(scores["gbpusd"], 0.44)
        self.assertEqual(scores["usdjpy"], -0.55)
        self.assertEqual(scores["eurjpy"], 0.66)
        self.assertEqual(scores["usd"], 0.11)
        self.assertEqual(details["xauusd"]["symbol"], "XAUUSD")
        self.assertEqual(details["eurusd"]["symbol"], "EURUSD")
        self.assertEqual(details["eurjpy"]["symbol"], "EURJPY")
        self.assertEqual(quality, "FULL")

    def test_missing_direct_feed_is_not_replaced_by_dxy_proxy(self):
        dxy = self.feed("DXY", 0.7)
        unavailable = {"available": False, "score": None}
        gbp = self.feed("GBPUSD", 0.2)
        jpy = self.feed("USDJPY", -0.2)

        scores, details, quality = ENGINE._build_fonda_technical_mapping(
            dxy, unavailable, unavailable, gbp, jpy, unavailable
        )

        self.assertIsNone(scores["xauusd"])
        self.assertIsNone(scores["eurusd"])
        self.assertFalse(details["xauusd"]["available"])
        self.assertFalse(details["eurusd"]["available"])
        self.assertEqual(scores["usd"], 0.7)
        self.assertEqual(quality, "PARTIAL")


if __name__ == "__main__":
    unittest.main()
