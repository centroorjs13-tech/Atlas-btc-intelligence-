import time
import unittest

from app.opportunity import build_entry_opportunity, stabilize_prediction
from app.kalshi import fetch_market_orderbook


class OpportunityTests(unittest.TestCase):
    def market(self):
        return {
            "available": True,
            "ticker": "KXBTC15M-TEST",
            "floor_strike": 100.0,
            "seconds_remaining": 300,
            "quote_stale": False,
            "contract_quotes": {
                "available": True,
                "up_bid": 0.48, "up_ask": 0.50,
                "down_bid": 0.48, "down_ask": 0.50,
                "up_spread": 0.02, "down_spread": 0.02,
                "updated": time.time(),
            },
        }

    def prediction(self):
        return {
            "available": True,
            "side": "BELOW",
            "confirmed_side": "BELOW",
            "expected_remaining_move": 2.0,
            "projected_reference": 98.0,
            "evidence_score": -0.30,
            "fast_timeframe_scores": {"1m": -0.4, "3m": -0.3, "5m": -0.2},
        }

    def test_opportunity_uses_executable_down_ask(self):
        result = build_entry_opportunity(self.market(), self.prediction(), 99.0)
        self.assertTrue(result["available"])
        self.assertEqual(result["side"], "DOWN")
        self.assertEqual(result["entry_ask"], 0.50)
        self.assertEqual([x["target"] for x in result["targets"]], [0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 0.99])
        self.assertIn("confidence", result["targets"][0])
        self.assertGreaterEqual(result["targets"][0]["probability"], result["targets"][1]["probability"])
        self.assertGreaterEqual(result["targets"][1]["probability"], result["targets"][2]["probability"])
        self.assertIn("UNCALIBRATED", result["model_status"])
        self.assertTrue(result["advisory_only"])
        self.assertNotIn("entry_allowed", result)
        self.assertNotIn("entry_action", result)

    def test_target_ladder_includes_time_to_target_estimates(self):
        result = build_entry_opportunity(self.market(), self.prediction(), 99.0)
        self.assertTrue(result["available"])
        for target in result["targets"]:
            self.assertIn("time_to_target_seconds", target)
            self.assertIn("time_to_target_label", target)
            self.assertGreaterEqual(target["time_to_target_seconds"], 0)
            self.assertLessEqual(target["time_to_target_seconds"], result["seconds_remaining"])

    def test_target_ladder_extends_above_80_cents(self):
        result = build_entry_opportunity(self.market(), self.prediction(), 99.0)
        self.assertTrue(result["available"])
        self.assertTrue(any(item["target"] == 0.90 for item in result["targets"]))
        self.assertTrue(any(item["target"] == 0.99 for item in result["targets"]))
        self.assertEqual(result["projected_reach_cents"], 95)

    def test_stale_quotes_block_entry(self):
        market = self.market()
        market["quote_stale"] = True
        result = build_entry_opportunity(market, self.prediction(), 99.0)
        self.assertFalse(result["available"])
        self.assertIn("stale", result["reason"].lower())

    def test_future_dated_quotes_are_rejected(self):
        market = self.market()
        market["contract_quotes"]["updated"] = time.time() + 30
        result = build_entry_opportunity(market, self.prediction(), 99.0)
        self.assertFalse(result["available"])
        self.assertIn("stale", result["reason"].lower())

    def test_crossed_contract_book_is_rejected(self):
        market = self.market()
        market["contract_quotes"]["down_bid"] = 0.65
        market["contract_quotes"]["down_ask"] = 0.60
        result = build_entry_opportunity(market, self.prediction(), 99.0)
        self.assertFalse(result["available"])
        self.assertIn("crossed", result["reason"].lower())

    def test_prediction_holds_until_opposing_signal_repeats(self):
        down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW", "evidence_score": -0.4}
        stable, memory = stabilize_prediction(down, "round-1", None, 100)
        self.assertEqual(stable["side"], "BELOW")

        up = {"available": True, "side": "ABOVE", "confirmed_side": "ABOVE", "evidence_score": 0.30}
        first, memory = stabilize_prediction(up, "round-1", memory, 104)
        self.assertEqual(first["side"], "BELOW")
        self.assertTrue(first["reversal_watch"])

        second, memory = stabilize_prediction(up, "round-1", memory, 108)
        self.assertEqual(second["side"], "ABOVE")
        self.assertEqual(second["stability_status"], "REVERSAL CONFIRMED")



    def test_live_1m_3m_reversal_with_independent_flow_can_flip_settlement(self):
        down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW", "evidence_score": -0.4,
                "fast_technical_component": -0.35, "technical_evidence_score": -0.25}
        stable, memory = stabilize_prediction(down, "live-reversal", None, 100)
        up = {"available": True, "side": "ABOVE", "confirmed_side": "WAIT", "evidence_score": 0.20, "strength": 60,
              "fast_technical_component": -0.35, "technical_evidence_score": -0.25}
        path = {"available": True, "side": "UP", "score": 0.42, "technical_score": 0.42,
                "timeframe_scores": {"1m": 0.60, "3m": 0.35, "5m": -0.10}}
        lean = {"available": True, "side": "ABOVE", "strength": 68}
        flow = {"available": True, "delta": 0.20}
        first, memory = stabilize_prediction(up, "live-reversal", memory, 104, path, lean, flow, {}, {}, {})
        self.assertEqual(first["side"], "BELOW")
        second, memory = stabilize_prediction(up, "live-reversal", memory, 108, path, lean, flow, {}, {}, {})
        self.assertEqual(second["side"], "ABOVE")
        self.assertEqual(second["stability_status"], "REVERSAL CONFIRMED")
        self.assertTrue(second["reassessment_sources"]["path_1m_3m"])

    def test_live_path_can_challenge_raw_prediction_that_still_holds_old_side(self):
        down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW", "evidence_score": -0.40,
                "fast_technical_component": -0.35, "technical_evidence_score": -0.25}
        stable, memory = stabilize_prediction(down, "stubborn-raw", None, 100)
        path = {"available": True, "side": "UP", "score": 0.42, "technical_score": 0.42,
                "timeframe_scores": {"1m": 0.60, "3m": 0.35, "5m": -0.10}}
        lean = {"available": True, "side": "ABOVE", "strength": 68}
        flow = {"available": True, "delta": 0.20}
        # Raw model is still BELOW, exactly the lag this redesign is meant to catch.
        still_down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW", "evidence_score": -0.30, "strength": 62,
                      "fast_technical_component": -0.35, "technical_evidence_score": -0.25}
        first, memory = stabilize_prediction(still_down, "stubborn-raw", memory, 104, path, lean, flow, {}, {}, {})
        second, memory = stabilize_prediction(still_down, "stubborn-raw", memory, 108, path, lean, flow, {}, {}, {})
        self.assertEqual(first["side"], "BELOW")
        self.assertEqual(second["side"], "ABOVE")
        self.assertIn("Live 1m + 3m reversal", second["reassessment_reason"])


    def test_extreme_up_quote_plus_buyer_dominance_overrules_stale_bearish_settlement(self):
        down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW",
                "evidence_score": -0.50, "strength": 70,
                 "fast_technical_component": -0.35, "technical_evidence_score": -0.25}
        stable, memory = stabilize_prediction(down, "quote-flow-round", None, 100)
        path = {"available": True, "side": "DOWN", "score": -0.65, "technical_score": -0.65,
                "timeframe_scores": {"1m": -0.70, "3m": -0.60, "5m": -0.50}}
        lean = {"available": True, "side": "BELOW", "strength": 72}
        flow = {"available": True, "score": 0.90, "venues_live": 3,
                "price_reaction_1m_bps": 3.0}
        quote = {"price_available": True, "price_score": 1.0,
                 "quote_age_seconds": 1.0}
        first, memory = stabilize_prediction(
            down, "quote-flow-round", memory, 104, path, lean, flow, {}, quote, {}
        )
        second, memory = stabilize_prediction(
            down, "quote-flow-round", memory, 108, path, lean, flow, {}, quote, {}
        )
        self.assertEqual(first["side"], "BELOW")
        self.assertEqual(second["side"], "ABOVE")
        self.assertEqual(second["stability_status"], "REVERSAL CONFIRMED")
        self.assertIn("Extreme fresh Kalshi contract pricing", second["reassessment_reason"])

    def test_single_timeframe_spike_does_not_force_reversal(self):
        down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW", "evidence_score": -0.4}
        stable, memory = stabilize_prediction(down, "wick-test", None, 100)
        up = {"available": True, "side": "ABOVE", "confirmed_side": "WAIT", "evidence_score": 0.30}
        path = {"available": True, "side": "UP", "score": 0.70, "technical_score": 0.70,
                "timeframe_scores": {"1m": 0.90, "3m": -0.30, "5m": -0.20}}
        first, memory = stabilize_prediction(up, "wick-test", memory, 104, path, {}, {}, {}, {}, {})
        second, memory = stabilize_prediction(up, "wick-test", memory, 108, path, {}, {}, {}, {}, {})
        self.assertEqual(first["side"], "BELOW")
        self.assertEqual(second["side"], "BELOW")
        self.assertFalse(second["reassessment_sources"]["path_1m_3m"])

    def test_opposing_pressure_decays_confidence_before_direction_flips(self):
        down = {
            "available": True, "side": "BELOW", "confirmed_side": "BELOW",
            "evidence_score": -0.20, "strength": 72,
            "distance_component": 0.80, "distance_weight": 0.48,
            "fast_technical_component": 0.55, "fast_technical_weight": 0.22,
            "technical_evidence_score": -0.70, "technical_weight": 0.30,
        }
        established, memory = stabilize_prediction(
            {"available": True, "side": "BELOW", "confirmed_side": "BELOW", "evidence_score": -0.40, "strength": 72},
            "round-pressure", None, 100
        )
        flow = {"available": True, "score": -0.40, "venues_live": 3}
        first, memory = stabilize_prediction(down, "round-pressure", memory, 104,
                                              flow=flow)
        self.assertEqual(first["side"], "BELOW")
        self.assertLess(first["confidence_index"], 72)
        self.assertTrue(first["reversal_watch"])
        self.assertIn(first["reversal_warning"], ("REVERSAL PRESSURE HIGH", "OPPOSING PRESSURE BUILDING"))


    def test_stale_up_memory_is_cleared_when_only_opposing_evidence_remains(self):
        up = {
            "available": True, "side": "NEUTRAL", "confirmed_side": "WAIT",
            "evidence_score": 0.02, "strength": 51,
            "fast_technical_component": -0.45,
            "technical_evidence_score": -0.35,
        }
        memory = {"ticker": "gate-round", "side": "ABOVE", "candidate": None,
                  "samples": 0, "last_sample": 100}
        flow = {"available": True, "score": -0.75, "venues_live": 3}
        result, memory = stabilize_prediction(up, "gate-round", memory, 104,
                                              flow=flow)
        self.assertEqual(result["side"], "NEUTRAL")
        self.assertEqual(result["confirmed_side"], "WAIT")
        self.assertEqual(result["stability_status"], "WAITING FOR SUPPORT")
        self.assertFalse(result["directional_evidence_gate"]["passed"])
        self.assertEqual(memory["side"], "WAIT")

    def test_neutral_prediction_cannot_be_promoted_by_strike_and_path_memory_without_support(self):
        neutral = {"available": True, "side": "NEUTRAL", "confirmed_side": "WAIT",
                   "evidence_score": 0.0, "strength": 50,
                   "fast_technical_component": -0.30,
                   "technical_evidence_score": -0.25}
        path = {"available": True, "side": "UP", "technical_score": 0.45,
                "timeframe_scores": {"1m": 0.60, "3m": 0.35, "5m": 0.10}}
        lean = {"available": True, "side": "ABOVE", "strength": 70}
        flow = {"available": True, "score": -0.70, "venues_live": 3}
        result, memory = stabilize_prediction(neutral, "gate-promotion", None, 104,
                                              path, lean, flow, {}, {}, {})
        self.assertEqual(result["side"], "NEUTRAL")
        self.assertEqual(result["side"], "NEUTRAL")
        self.assertEqual(memory["side"], "WAIT")


    def test_final_gate_checks_displayed_stable_side_not_raw_candidate(self):
        down = {"available": True, "side": "BELOW", "confirmed_side": "BELOW",
                "evidence_score": -0.35, "strength": 66,
                "fast_technical_component": -0.45,
                "technical_evidence_score": -0.30}
        stable, memory = stabilize_prediction(down, "displayed-side-gate", None, 100)
        up_candidate = {"available": True, "side": "ABOVE", "confirmed_side": "WAIT",
                        "evidence_score": 0.02, "strength": 51,
                        "fast_technical_component": -0.40,
                        "technical_evidence_score": -0.30}
        result, memory = stabilize_prediction(up_candidate, "displayed-side-gate",
                                              memory, 104)
        self.assertEqual(result["side"], "BELOW")
        self.assertTrue(result["directional_evidence_gate"]["passed"])
        self.assertIn("chart", result["directional_evidence_gate"]["supporting_sources"])


    def test_prior_round_flow_carryover_cannot_be_the_only_current_support(self):
        up = {"available": True, "side": "ABOVE", "confirmed_side": "WAIT",
              "evidence_score": 0.25, "strength": 62,
              "directional_evidence_gate": {"passed": True, "supporting_sources": ["spot_flow"]}}
        flow = {"available": True, "score": 0.0, "carryover_score": 0.95,
                "carryover_weight": 0.15, "venues_live": 0}
        result, memory = stabilize_prediction(up, "carryover-only", None, 104,
                                              flow=flow)
        self.assertEqual(result["side"], "NEUTRAL")
        self.assertFalse(result["directional_evidence_gate"]["passed"])
        self.assertEqual(memory["side"], "WAIT")


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "orderbook_fp": {
                "yes_dollars": [["0.49", "10.00"], ["0.48", "5.00"]],
                "no_dollars": [["0.48", "20.00"], ["0.47", "10.00"]],
            }
        }


class FakeClient:
    async def get(self, *args, **kwargs):
        return FakeResponse()


class KalshiOrderbookTests(unittest.IsolatedAsyncioTestCase):
    async def test_binary_asks_are_derived_from_opposite_bids(self):
        result = await fetch_market_orderbook(FakeClient(), "KXBTC15M-TEST")
        self.assertTrue(result["available"])
        self.assertAlmostEqual(result["up_bid"], 0.49)
        self.assertAlmostEqual(result["up_ask"], 0.52)
        self.assertAlmostEqual(result["down_bid"], 0.48)
        self.assertAlmostEqual(result["down_ask"], 0.51)
        self.assertLess(result["depth_imbalance"], 0)


if __name__ == "__main__":
    unittest.main()
