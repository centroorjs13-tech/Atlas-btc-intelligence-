import unittest

from app.cross_intelligence import build_cross_intelligence


class CrossIntelligenceTests(unittest.TestCase):
    def test_agreement_uses_distinct_evidence_groups(self):
        state = {
            "lean": "UP", "technical_directional_score": 0.6, "reason": "Higher highs and higher lows",
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "strike_technical_lean": {"available": True, "side": "ABOVE"},
            "early_directional_signal": {"available": True, "direction": "UP"},
            "momentum_intelligence": {"available": True, "direction": "UP"},
            "market_path_forecast": {"available": True, "side": "UP", "technical_score": 0.6},
            "price_action_intelligence": {"available": True, "direction": "UP"},
            "signal_intelligence": {"structure": {"trend": "UPTREND"}},
        }
        flow = {"available": True, "side": "BUYERS", "venues_live": 3}
        import time
        market = {"available": True, "contract_quotes": {
            "available": True, "updated": time.time(),
            "up_bid": 0.78, "up_ask": 0.82,
            "down_bid": 0.18, "down_ask": 0.22,
        }}
        result = build_cross_intelligence(state, {"15m": {"ready": True}, "1h": {"ready": True}}, flow, market)
        self.assertEqual(result["status"], "STRONG AGREEMENT")
        self.assertEqual(result["groups_considered"], 3)
        self.assertEqual(result["agreement_index"], 100)
        self.assertEqual(result["checks"]["strike"]["aligned_with_settlement"], True)

    def test_conflict_is_reported_without_flipping_settlement(self):
        state = {
            "lean": "UP", "technical_directional_score": 0.6,
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "strike_technical_lean": {"available": True, "side": "ABOVE"},
            "early_directional_signal": {"available": True, "direction": "DOWN"},
            "momentum_intelligence": {"available": True, "direction": "UP"},
            "market_path_forecast": {"available": True, "side": "UP", "technical_score": 0.5},
            "price_action_intelligence": {"available": True, "direction": "UP"},
        }
        result = build_cross_intelligence(state, {}, {"available": True, "side": "SELLERS", "venues_live": 3}, {"available": True})
        self.assertEqual(result["target_side"], "UP")
        self.assertEqual(result["status"], "MIXED EVIDENCE")
        self.assertIn("BTC spot aggressor flow", result["opposing_signals"])
        self.assertNotIn("Fast momentum", result["opposing_signals"])

    def test_no_support_when_every_decisive_group_opposes(self):
        state = {
            "lean": "UP",
            "technical_directional_score": -0.5,
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "early_directional_signal": {"available": True, "direction": "DOWN"},
            "momentum_intelligence": {"available": True, "direction": "DOWN"},
            "market_path_forecast": {"available": True, "side": "DOWN", "technical_score": -0.6},
            "price_action_intelligence": {"available": True, "direction": "UP"},
            "signal_intelligence": {"structure": {"trend": "DOWNTREND"}},
        }
        result = build_cross_intelligence(state, {}, {"available": False}, {})
        self.assertEqual(result["status"], "NO SUPPORT — OPPOSING EVIDENCE")
        self.assertEqual(result["supporting_signals"], [])
        self.assertEqual(result["agreement_index"], 0)
        self.assertIn("Multi-timeframe BTC technical trend", result["opposing_signals"])
        self.assertNotIn("Completed-candle price action", result["supporting_signals"])

    def test_technical_trend_uses_chart_only_score_not_blended_lean(self):
        state = {
            "lean": "UP",
            "technical_directional_score": -0.6,
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
        }
        result = build_cross_intelligence(state, {}, {"available": False}, {})
        self.assertEqual(result["opposing_signals"], ["Multi-timeframe BTC technical trend"])
        self.assertEqual(result["supporting_signals"], [])

    def test_fresh_kalshi_quotes_are_a_separate_evidence_group(self):
        import time
        state = {"kalshi_prediction": {"available": True, "side": "ABOVE"}}
        market = {"contract_quotes": {
            "available": True, "updated": time.time(),
            "up_bid": 0.78, "up_ask": 0.82,
            "down_bid": 0.18, "down_ask": 0.22,
        }}
        result = build_cross_intelligence(state, {}, {"available": False}, market)
        self.assertIn("kalshi_pricing", [row["group"] for row in result["sources"]])
        self.assertIn("Kalshi contract pricing", result["supporting_signals"])

    def test_bearish_support_evidence_stays_in_shared_chart_family(self):
        state = {
            "technical_directional_score": -0.58,
            "kalshi_prediction": {"available": True, "side": "BELOW"},
            "price_action_intelligence": {
                "available": True, "direction": "DOWN", "status": "TESTING SUPPORT",
                "support": {"price": 100000, "low": 99980, "high": 100020,
                    "distance": 8, "touches": 4, "rejections": 3,
                    "failed_breakouts": 2, "volume_confirmed_rejections": 2,
                    "strength": 0.82, "status": "FAILED BREAKOUT / REJECTION"},
                "structure_events": [{"timeframe": "1m", "event": "BEARISH BOS"}],
                "obstacle_context": {"status": "SUPPORT REJECTION / FAILED BREAKDOWN", "blocking_side": "DOWN"},
            },
        }
        result = build_cross_intelligence(state, {}, {"available": False}, {})
        self.assertEqual(result["target_side"], "DOWN")
        self.assertEqual(result["checks"]["settlement"]["direction"], "DOWN")
        chart_sources = [x for x in result["sources"] if x["group"] == "chart_structure"]
        self.assertTrue(any(x["name"] == "Completed-candle price action" for x in chart_sources))
        self.assertNotIn("prediction_readout", result)

    def test_cross_intelligence_does_not_reintroduce_removed_support_panel(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "BELOW"},
            "price_action_intelligence": {
                "available": True, "direction": "DOWN",
                "support": {"low": 100, "high": 101, "touches": 3, "rejections": 1,
                    "failed_breakouts": 0, "strength": 0.5,
                    "status": "BREAKOUT ABOVE ZONE — RETEST PENDING"},
                "obstacle_context": {"blocking_side": "DOWN"},
            },
        }
        result = build_cross_intelligence(state, {}, {"available": False}, {})
        self.assertEqual(result["target_side"], "DOWN")
        self.assertIn("checks", result)
        self.assertNotIn("prediction_readout", result)

    def test_missing_data_is_not_fabricated(self):
        result = build_cross_intelligence(
            {"kalshi_prediction": {"available": False, "side": "WAIT"}},
            {}, {"available": False}, {"available": False, "stale": True},
        )
        self.assertFalse(result["available"])
        self.assertIsNone(result["agreement_index"])
        self.assertEqual(result["target_side"], "WAIT")
        self.assertTrue(result["warnings"])


if __name__ == "__main__":
    unittest.main()
