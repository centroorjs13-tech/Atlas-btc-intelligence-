import unittest

from app.path_intelligence import build_path_intelligence, build_entry_timing_intelligence


def level(price, strength=.8, status="ACTIVE"):
    return {"price": price, "low": price-.05, "high": price+.05,
            "strength": strength, "touches": 4, "rejections": 3,
            "failed_breakouts": 1, "volume_confirmed_rejections": 2,
            "last_touch_age_candles": 2, "status": status,
            "quality": "CONFIRMED SWING ZONE"}


class PathIntelligenceTests(unittest.TestCase):
    def test_nearby_resistance_is_obstacle_for_up_path(self):
        pa = {"available": True, "direction": "UP", "continuation_score": .45,
              "timeframes": {"1m": {"ready": True, "resistance": level(100.2),
                                     "support": level(99.4)}}}
        result = build_path_intelligence({"1m": {"atr": .2}}, {}, pa, {}, 
            {"available": True, "floor_strike": 100.5, "seconds_remaining": 300},
            100.0, 300, {"volatility_regime": {"regime": "TRENDING"}})
        self.assertTrue(result["available"])
        self.assertIn("RESISTANCE", result["obstacle"])
        self.assertEqual(result["obstacle_level"]["side"], "RESISTANCE")
        self.assertGreater(result["path_friction"], 0)
        self.assertEqual(result["next_destination"]["side"], "RESISTANCE")

    def test_resistance_zone_remains_an_obstacle_while_spot_is_inside_it(self):
        pa = {"available": True, "direction": "UP", "continuation_score": .45,
              "timeframes": {"1m": {"ready": True, "resistance": level(100.0)}}}
        result = build_path_intelligence({"1m": {"atr": .2}}, {}, pa, {},
            {"available": True, "floor_strike": 100.5, "seconds_remaining": 300},
            100.0, 300, {"volatility_regime": {"regime": "TRENDING"}})
        self.assertTrue(result["available"])
        self.assertEqual(result["obstacle_level"]["side"], "RESISTANCE")
        self.assertEqual(result["obstacle_level"]["distance"], 0)

    def test_level_freshness_uses_elapsed_minutes_across_timeframes(self):
        stale_15m = level(100.2)
        stale_15m["last_touch_age_candles"] = 1  # 15 minutes old
        fresh_1m = level(100.2)
        fresh_1m["last_touch_age_candles"] = 7  # 7 minutes old
        pa = {"available": True, "continuation_score": .4,
              "timeframes": {
                  "15m": {"ready": True, "resistance": stale_15m},
                  "1m": {"ready": True, "resistance": fresh_1m},
              }}
        result = build_path_intelligence({"1m": {"atr": .2}}, {}, pa, {},
            {"floor_strike": 100.5, "seconds_remaining": 300}, 100.0, 300,
            {"volatility_regime": {"regime": "TRENDING"}})
        self.assertEqual(result["resistance"]["timeframe"], "1m")
        self.assertEqual(result["resistance"]["freshness"], "FRESH")
        self.assertEqual(result["resistance"]["age_minutes"], 7.0)

    def test_flow_absorption_reduces_flow_score(self):
        windows = {k: {"available": True, "delta": .7} for k in ("15s", "30s", "1m", "3m", "5m")}
        flow = {"available": True, "score": .8, "windows": windows,
                "price_reaction_immediate_bps": -2.0}
        result = build_path_intelligence({"1m": {"atr": .2}}, {},
            {"available": True, "continuation_score": .4, "timeframes": {}},
            flow, {"floor_strike": 100.1, "seconds_remaining": 180},
            100.0, 180, {"volatility_regime": {"regime": "TRENDING"}})
        read = result["flow_interpretation"]
        self.assertTrue(read["absorption"])
        self.assertLess(read["adjusted_score"], read["raw_score"])
        self.assertEqual(read["status"], "AGGRESSION ABSORBED")

    def test_reachability_is_context_not_probability(self):
        result = build_path_intelligence({"1m": {"atr": .1}}, {},
            {"available": True, "continuation_score": .2, "timeframes": {}}, {},
            {"floor_strike": 102, "seconds_remaining": 60}, 100, 60,
            {"volatility_regime": {"regime": "COMPRESSION"}})
        reach = result["strike_reachability"]
        self.assertEqual(reach["status"], "DISTANT — LOW VOLATILITY REACHABILITY")
        self.assertIn("not a probability", reach["note"])
        self.assertNotIn("probability", reach)

    def test_reachability_distinguishes_target_side_from_recovery(self):
        result = build_path_intelligence({"1m": {"atr": .2}}, {},
            {"available": True, "continuation_score": -.3, "timeframes": {}}, {},
            {"floor_strike": 99.8, "seconds_remaining": 180}, 100, 180,
            {"volatility_regime": {"regime": "TRENDING"}},
            {"side": "ABOVE"})
        reach = result["strike_reachability"]
        self.assertTrue(reach["already_on_target_side"])
        self.assertEqual(reach["spot_position"], "ABOVE")
        self.assertEqual(reach["status"], "ON TARGET SIDE — CUSHION UNDER PRESSURE")
        self.assertEqual(reach["distance_to_target"], 0)

    def test_entry_timing_uses_micro_and_flow_confirmation_without_gating(self):
        early = {"available": True, "direction": "UP"}
        micro = {"timeframes": {"15s": {"direction": "UP"}, "30s": {"direction": "UP"}}}
        path = {"flow_interpretation": {"available": True, "direction": "UP",
                "price_confirmed": True, "persistence": .8, "absorption": False}}
        result = build_entry_timing_intelligence(early, micro, path,
            {"price_available": True, "quote_age_seconds": 8})
        self.assertEqual(result["status"], "MULTI-SPEED + FLOW CONFIRMATION")
        self.assertGreater(result["quality_index"], 70)
        self.assertIn("not an instruction or trade gate", result["note"])

    def test_entry_timing_flags_absorption(self):
        result = build_entry_timing_intelligence(
            {"available": True, "direction": "DOWN"},
            {"timeframes": {"15s": {"direction": "DOWN"}, "30s": {"direction": "DOWN"}}},
            {"flow_interpretation": {"available": True, "direction": "DOWN",
             "price_confirmed": False, "persistence": .8, "absorption": True}})
        self.assertEqual(result["status"], "FLOW ABSORPTION — WAIT FOR PRICE RESPONSE")

    def test_l2_depth_replenishment_is_context_not_a_directional_vote(self):
        depth = {"available": True, "status": "BID DEPTH REPLENISHING",
                 "bid_replenishment_pct": 32.0, "ask_replenishment_pct": 4.0,
                 "samples": 6, "note": "Context only"}
        result = build_path_intelligence({"1m": {"atr": .2}}, {},
            {"available": True, "continuation_score": .2, "timeframes": {}}, {},
            {"floor_strike": 100.1, "seconds_remaining": 120}, 100, 120,
            {"volatility_regime": {"regime": "TRENDING"}},
            {"side": "ABOVE"}, {"depth_replenishment": depth})
        self.assertEqual(result["book_depth_context"]["status"], "BID DEPTH REPLENISHING")
        self.assertEqual(result["direction"], "UP")
        self.assertIn("Context only", result["book_depth_context"]["note"])

    def test_settlement_and_immediate_path_can_disagree(self):
        result = build_path_intelligence({"1m": {"atr": .2}}, {},
            {"available": True, "continuation_score": -.3, "timeframes": {}}, {},
            {"floor_strike": 100.2, "seconds_remaining": 180}, 100, 180,
            {"volatility_regime": {"regime": "TRENDING"}},
            {"side": "ABOVE"})
        self.assertIn("SETTLEMENT VS IMMEDIATE CHART PATH", result["conflicts"])
        self.assertEqual(result["decision_separation"]["settlement"], "ABOVE")
        self.assertEqual(result["decision_separation"]["immediate_path"], "DOWN")


if __name__ == "__main__":
    unittest.main()
