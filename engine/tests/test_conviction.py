import unittest

from app.conviction import build_prediction_conviction


class PredictionConvictionTests(unittest.TestCase):
    def prediction(self, side="ABOVE"):
        return {"available": True, "side": side, "evidence_score": 0.55, "strength": 78}

    def test_aligned_inputs_raise_conviction_and_do_not_call_it_probability(self):
        result = build_prediction_conviction(
            self.prediction(),
            {"available": True, "direction": "UP", "strength": 82},
            {"available": True, "side": "UP", "score": 0.65},
            {"available": True, "score": 0.72},
            {"1m": {"ready": True, "bias": "UP"}, "3m": {"ready": True, "bias": "UP"}},
            {"available": True, "side": "ABOVE", "strength": 80},
            {"available": True, "imbalance": 0.35},
        )
        self.assertTrue(result["available"])
        self.assertGreaterEqual(result["score"], 75)
        self.assertEqual(result["side"], "ABOVE")
        self.assertIn("not settlement probability", result["meaning"])
        names = [item["name"] for item in result["evidence"]]
        self.assertEqual(names.count("Chart & momentum"), 1)
        self.assertEqual(names.count("Spot microstructure"), 1)
        self.assertNotIn("Early directional signal", names)
        self.assertNotIn("Strike technical lean", names)

    def test_opposing_flow_reduces_conviction_symmetrically(self):
        aligned = build_prediction_conviction(
            self.prediction("ABOVE"), flow={"available": True, "score": 0.8},
            market_path={"available": True, "score": 0.7})
        opposed = build_prediction_conviction(
            self.prediction("ABOVE"), flow={"available": True, "score": -0.8},
            market_path={"available": True, "score": -0.7})
        self.assertGreater(aligned["score"], opposed["score"])

    def test_composite_entry_and_strike_checks_are_not_counted_as_votes(self):
        result = build_prediction_conviction(
            self.prediction(),
            early_signal={"available": True, "direction": "UP", "strength": 95},
            strike_lean={"available": True, "side": "ABOVE", "strength": 95},
        )
        self.assertFalse(result["available"])

    def test_fresh_kalshi_pricing_is_a_separate_family_but_stale_is_excluded(self):
        quote = {"price_available": True, "price_score": 0.8, "quote_age_seconds": 2}
        fresh = build_prediction_conviction(self.prediction(), quote=quote)
        self.assertTrue(fresh["available"])
        self.assertEqual([item["name"] for item in fresh["evidence"]], ["Kalshi market pricing"])
        self.assertEqual(fresh["label"], "SINGLE-FAMILY READ")
        quote["quote_age_seconds"] = 35
        stale = build_prediction_conviction(self.prediction(), quote=quote)
        self.assertFalse(stale["available"])

    def test_chart_and_spot_inputs_are_grouped_not_counted_as_separate_votes(self):
        result = build_prediction_conviction(
            self.prediction(),
            early_signal={"available": True, "direction": "UP", "strength": 90},
            market_path={"available": True, "technical_score": 0.7},
            flow={"available": True, "score": 0.8},
            frames={"1m": {"ready": True, "bias": "UP"}, "3m": {"ready": True, "bias": "UP"}},
            strike_lean={"available": True, "side": "ABOVE", "strength": 90},
            book={"available": True, "imbalance": 0.4},
            momentum={"available": True, "score": 0.6},
        )
        names = [item["name"] for item in result["evidence"]]
        self.assertEqual(names.count("Chart & momentum"), 1)
        self.assertEqual(names.count("Spot microstructure"), 1)
        self.assertNotIn("Early directional signal", names)
        self.assertNotIn("Strike technical lean", names)
        self.assertEqual(result["supporting_inputs"], 2)

    def test_missing_direction_returns_unavailable(self):
        result = build_prediction_conviction({"available": True, "side": "NEUTRAL"})
        self.assertFalse(result["available"])


if __name__ == "__main__":
    unittest.main()
