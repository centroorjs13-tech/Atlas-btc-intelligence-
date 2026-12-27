import time
import unittest

from app.intelligence import build_kalshi_prediction


class SettlementWeightTests(unittest.TestCase):
    def test_chart_family_is_primary_and_1m_led_when_all_sources_are_live(self):
        market = {
            "available": True,
            "ticker": "KXBTC15M",
            "floor_strike": 100000.0,
            "seconds_remaining": 900,
            "contract_quotes": {
                "available": True,
                "updated": time.time(),
                "up_bid": 0.60,
                "up_ask": 0.62,
                "down_bid": 0.38,
                "down_ask": 0.40,
            },
        }
        flow = {"available": True, "score": 0.25, "side": "BUYERS", "venues_live": 3}
        prediction = build_kalshi_prediction(market, 100100.0, {}, 0.20, flow=flow)
        self.assertTrue(prediction["available"])
        self.assertAlmostEqual(prediction["chart_family_weight"], 0.45, places=3)
        self.assertAlmostEqual(
            prediction["fast_technical_weight"] + prediction["technical_weight"],
            prediction["chart_family_weight"],
            places=3,
        )
        self.assertAlmostEqual(prediction["distance_weight"], 0.15, places=3)
        self.assertAlmostEqual(prediction["spot_flow_weight"], 0.30, places=3)
        self.assertAlmostEqual(prediction["kalshi_quote_weight"], 0.10, places=3)
        self.assertEqual(prediction["expected_move_atr_weights"],
                         {"1m": 0.35, "3m": 0.30, "5m": 0.20, "15m": 0.15})

    def test_missing_external_feeds_do_not_remove_chart_family(self):
        market = {
            "available": True,
            "ticker": "KXBTC15M",
            "floor_strike": 100000.0,
            "seconds_remaining": 900,
        }
        prediction = build_kalshi_prediction(market, 100100.0, {}, 0.20)
        self.assertTrue(prediction["available"])
        self.assertGreater(prediction["chart_family_weight"], 0.45)
        self.assertEqual(prediction["spot_flow_weight"], 0.0)
        self.assertEqual(prediction["kalshi_quote_weight"], 0.0)


if __name__ == "__main__":
    unittest.main()
