import unittest

from app.brain_coordinator import coordinate_brains


class BrainCoordinatorTests(unittest.TestCase):
    def test_correlated_chart_brains_are_one_family(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "technical_directional_score": 0.7,
            "market_path_forecast": {"available": True, "score": 0.8},
            "early_directional_signal": {"available": True, "score": 0.9},
            "strike_technical_lean": {"available": True, "side": "ABOVE", "strength": 80},
        }
        result = coordinate_brains(state, {"available": True, "score": 0.6}, {}, {})
        names = [row["name"] for row in result["families"]]
        self.assertEqual(names.count("Chart direction & timing"), 1)
        self.assertEqual(result["settlement_side"], "ABOVE")
        self.assertFalse(result["reversal_watch"])

    def test_statistical_context_is_not_counted_twice_in_chart_family(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "technical_directional_score": 0.20,
        }
        result = coordinate_brains(
            state, {}, {}, {},
            advanced_evidence={"statistical_context": {"available": True, "score": 1.0}},
        )
        chart = next(row for row in result["families"] if row["name"] == "Chart direction & timing")
        self.assertEqual(chart["score"], 0.20)
        self.assertNotIn("Rolling return statistics / VWAP distance", chart["sources"])

    def test_opposing_independent_families_raise_watch_without_flipping(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "BELOW"},
            "technical_directional_score": -0.5,
            "market_path_forecast": {"available": True, "score": -0.4},
            "early_directional_signal": {"available": True, "score": -0.3},
            "strike_technical_lean": {"available": True, "side": "ABOVE", "strength": 95},
        }
        result = coordinate_brains(state, {"available": True, "score": 0.9}, {}, {})
        self.assertEqual(result["settlement_side"], "BELOW")
        self.assertTrue(result["reversal_watch"])
        self.assertIn("Spot microstructure", result["opposing_brains"])
        self.assertIn("Strike-relative technical lean", result["opposing_brains"])

    def test_unsupported_settlement_call_raises_reversal_watch(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "technical_directional_score": -0.6,
        }
        flow = {"available": True, "score": -0.7}
        result = coordinate_brains(state, flow, {}, {})
        self.assertEqual(result["status"], "NO SUPPORT — OPPOSING EVIDENCE")
        self.assertEqual(result["supporting_brains"], [])
        self.assertTrue(result["reversal_watch"])

    def test_strike_clock_context_uses_live_1m_atr(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "frames": {"1m": {"atr": 10}},
        }
        result = coordinate_brains(state, {}, {}, {"floor_strike": 95, "seconds_remaining": 60}, spot=100)
        context = result["strike_settlement_context"]
        self.assertTrue(context["available"])
        self.assertEqual(context["spot_position"], "ABOVE")
        self.assertEqual(context["distance"], 5)
        self.assertEqual(context["estimated_remaining_move"], 10)
        self.assertTrue(context["settlement_position_matches_call"])

    def test_usable_auction_acceptance_against_settlement_reduces_confidence_without_flipping(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "technical_directional_score": 0.7,
        }
        baseline = coordinate_brains(state, {}, {}, {})
        auction = {
            "available": True, "data_quality": "USABLE",
            "status": "ACCEPTANCE BELOW ROUND VALUE",
            "value_migration": "VALUE MIGRATING DOWN",
            "acceptance_below": True, "acceptance_above": False,
            "round": {"available": True, "location": "BELOW VALUE", "poc": 90000,
                      "vah": 90020, "val": 89980},
            "hour": {"available": True, "poc": 90010},
        }
        result = coordinate_brains(state, {}, {}, {}, auction_intelligence=auction)
        self.assertEqual(result["settlement_side"], "ABOVE")
        self.assertTrue(result["reversal_watch"])
        self.assertLess(result["confidence_adjustment"], baseline["confidence_adjustment"])
        self.assertEqual(result["auction_context"]["confidence_adjustment"], -4)

    def test_thin_auction_profile_never_modifies_confidence(self):
        state = {
            "kalshi_prediction": {"available": True, "side": "ABOVE"},
            "technical_directional_score": 0.7,
        }
        baseline = coordinate_brains(state, {}, {}, {})
        auction = {"available": True, "data_quality": "THIN",
                   "status": "ACCEPTANCE BELOW ROUND VALUE",
                   "acceptance_below": True,
                   "round": {"available": True, "location": "BELOW VALUE"}}
        result = coordinate_brains(state, {}, {}, {}, auction_intelligence=auction)
        self.assertEqual(result["confidence_adjustment"], baseline["confidence_adjustment"])
        self.assertFalse(result["reversal_watch"])

    def test_missing_data_is_not_fabricated(self):
        result = coordinate_brains({"kalshi_prediction": {"available": True, "side": "ABOVE"}}, {}, {}, {})
        self.assertFalse(result["available"])
        self.assertEqual(result["families"], [])


if __name__ == "__main__":
    unittest.main()
