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

    def test_opposing_flow_reduces_conviction_symmetrically(self):
        aligned = build_prediction_conviction(
            self.prediction("ABOVE"), flow={"available": True, "score": 0.8},
            market_path={"available": True, "score": 0.7})
        opposed = build_prediction_conviction(
            self.prediction("ABOVE"), flow={"available": True, "score": -0.8},
            market_path={"available": True, "score": -0.7})
        self.assertGreater(aligned["score"], opposed["score"])

    def test_missing_direction_returns_unavailable(self):
        result = build_prediction_conviction({"available": True, "side": "NEUTRAL"})
        self.assertFalse(result["available"])


if __name__ == "__main__":
    unittest.main()
