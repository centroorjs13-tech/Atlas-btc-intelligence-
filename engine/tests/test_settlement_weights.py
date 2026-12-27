import time
import unittest

from app.intelligence import build_kalshi_prediction
from app.opportunity import stabilize_prediction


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


    def test_late_round_kalshi_quote_blocks_bullish_settlement_call_below_strike(self):
        market = {
            "available": True,
            "ticker": "KXBTC15M",
            "floor_strike": 100050.0,
            "seconds_remaining": 300,
            "contract_quotes": {
                "available": True,
                "updated": time.time(),
                "up_bid": 0.04,
                "up_ask": 0.06,
                "down_bid": 0.94,
                "down_ask": 0.96,
            },
        }
        flow = {"available": True, "score": 0.90, "side": "BUYERS"}
        prediction = build_kalshi_prediction(market, 100000.0, {}, 1.0, flow=flow)
        self.assertEqual(prediction["side"], "BELOW")
        self.assertEqual(prediction["confirmed_side"], "BELOW")
        self.assertTrue(prediction["settlement_feasibility_override"]["active"])
        self.assertIn("UP midpoint is only 5.0¢",
                      prediction["settlement_feasibility_override"]["reason"])

    def test_late_round_kalshi_quote_guard_is_symmetric_above_strike(self):
        market = {
            "available": True,
            "ticker": "KXBTC15M",
            "floor_strike": 99950.0,
            "seconds_remaining": 300,
            "contract_quotes": {
                "available": True,
                "updated": time.time(),
                "up_bid": 0.94,
                "up_ask": 0.96,
                "down_bid": 0.04,
                "down_ask": 0.06,
            },
        }
        flow = {"available": True, "score": -0.90, "side": "SELLERS"}
        prediction = build_kalshi_prediction(market, 100000.0, {}, -1.0, flow=flow)
        self.assertEqual(prediction["side"], "ABOVE")
        self.assertTrue(prediction["settlement_feasibility_override"]["active"])


    def test_late_round_override_bypasses_stale_round_memory_and_wait_gate(self):
        prediction = {
            "available": True,
            "side": "BELOW",
            "confirmed_side": "BELOW",
            "strength": 78,
            "evidence_score": -0.2,
            "settlement_feasibility_override": {
                "active": True,
                "side": "BELOW",
                "reason": "Spot is below strike and fresh Kalshi UP midpoint is 5.0¢.",
            },
        }
        memory = {
            "ticker": "KXBTC15M",
            "side": "ABOVE",
            "candidate": "BELOW",
            "samples": 1,
            "last_sample": 100.0,
        }
        displayed, updated_memory = stabilize_prediction(
            prediction, "KXBTC15M", memory, 123.0
        )
        self.assertEqual(displayed["side"], "BELOW")
        self.assertEqual(displayed["confirmed_side"], "BELOW")
        self.assertEqual(displayed["stability_status"], "SETTLEMENT FEASIBILITY OVERRIDE")
        self.assertEqual(updated_memory["side"], "BELOW")
        self.assertEqual(updated_memory["samples"], 0)


if __name__ == "__main__":
    unittest.main()
