import unittest

from app.signal_intelligence import build_signal_intelligence


class SignalIntelligenceTests(unittest.TestCase):
    def test_regime_and_uncalibrated_reliability_are_explicit(self):
        state = {"kalshi_prediction": {"available": True, "side": "BELOW"},
                 "early_directional_signal": {"available": True, "direction": "DOWN"}}
        frames = {"15m": {"ready": True, "bias": "DOWN", "adx": 28,
                          "volatility_regime": "NORMAL",
                          "structure": {"trend": "DOWNTREND", "event": "BEARISH BOS",
                                        "score": -0.8, "detail": "Lower highs and lower lows"},
                          "advanced": {"squeeze": {"on": False},
                                       "exhaustion": {"downside_risk": 0, "upside_risk": 0}}},
                  "1h": {"ready": True}}
        result = build_signal_intelligence(state, frames, {"available": True, "side": "SELLERS"})
        self.assertEqual(result["market_regime"], "TRENDING DOWN")
        self.assertEqual(result["calibration"]["status"], "NOT CALIBRATED")
        self.assertEqual(result["reversal_pressure"]["opposing_count"], 0)

    def test_opposing_flow_and_momentum_raise_reversal_pressure(self):
        state = {"kalshi_prediction": {"available": True, "side": "BELOW"},
                 "early_directional_signal": {"available": True, "direction": "UP"},
                 "momentum_intelligence": {"available": True, "direction": "UP"}}
        frames = {"15m": {"ready": True, "bias": "UP", "adx": 12,
                          "volatility_regime": "NORMAL",
                          "structure": {"trend": "UPTREND", "event": "BULLISH BOS",
                                        "score": 0.8, "detail": "Higher highs and higher lows"},
                          "advanced": {"squeeze": {"on": False},
                                       "exhaustion": {"downside_risk": 50, "upside_risk": 0}}}}
        result = build_signal_intelligence(
            state, frames, {"available": True, "side": "BUYERS", "score": 0.6},
            quote={"price_available": True, "price_score": 0.7, "quote_age_seconds": 2},
        )
        self.assertEqual(result["reversal_pressure"]["opposing_count"], 3)
        self.assertEqual(result["reversal_pressure"]["score"], 100)
        self.assertEqual(result["reversal_pressure"]["level"], "HIGH")


if __name__ == "__main__":
    unittest.main()
