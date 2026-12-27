import unittest

from app.intelligence import build_market_path_forecast, build_swing_levels


def frame(direction):
    bullish = direction == "UP"
    return {
        "ready": True, "close": 100000.0, "atr": 50.0,
        "ema9": 100100.0 if bullish else 99900.0,
        "ema21": 100050.0 if bullish else 99950.0,
        "ema50": 100020.0 if bullish else 99980.0,
        "ema200": 99900.0 if bullish else 100100.0,
        "macd_histogram": 12.0 if bullish else -12.0,
        "rsi": 68.0 if bullish else 32.0,
        "roc": 0.25 if bullish else -0.25,
        "vwap": 99950.0 if bullish else 100050.0,
        "structure": {"score": 1.0 if bullish else -1.0, "label": "HH + HL" if bullish else "LH + LL", "event": "BULLISH BOS" if bullish else "BEARISH BOS"},
        "volume_ratio": 2.0, "candle_pressure": 0.8 if bullish else -0.8,
        "bb_width_pct": 0.5, "atr_pct": 0.05,
        "adx": 30.0, "plus_di": 35.0 if bullish else 8.0, "minus_di": 8.0 if bullish else 35.0,
        "candle_pattern": {"score": 0.5 if bullish else -0.5, "pattern": "TEST"},
        "divergence": {"score": 0.0}, "williams_r": -20.0 if bullish else -80.0,
    }


class MarketPathForecastTests(unittest.TestCase):
    def test_explosive_up_move_warns_against_down_settlement(self):
        frames = {tf: frame("UP") for tf in ("1m", "3m", "5m")}
        result = build_market_path_forecast(
            frames, frames,
            [{"open": 99900, "close": 99950}, {"open": 99950, "close": 100000}],
            {"open": 99850, "high": 100200, "low": 99850, "close": 100000, "volume": 5},
            {"floor_strike": 99800, "seconds_remaining": 300},
            100000,
            {"side": "BELOW"},
            {"available": True, "alert": True, "side": "UP"},
        )
        self.assertEqual(result["explosive_move"], "UP")
        self.assertEqual(result["side"], "UP")
        self.assertTrue(result["opposes_settlement_prediction"])
        self.assertEqual(result["thesis_status"], "KALSHI / SETTLEMENT DISAGREEMENT")
        self.assertEqual(result["timeframe_scores"].keys(), {"1m", "3m", "5m"})

    def test_swing_levels_collect_support_and_resistance_across_timeframes(self):
        frames = {
            "1m": {"structure": {"swing_high": 101.0, "swing_low": 99.0, "event": "NONE", "label": "MIXED"}},
            "3m": {"structure": {"swing_high": 102.0, "swing_low": 98.0, "event": "BULLISH BOS", "label": "HH + HL"}},
            "5m": {"structure": {"swing_high": 103.0, "swing_low": 97.0, "event": "NONE", "label": "MIXED"}},
            "15m": {"structure": {"swing_high": 104.0, "swing_low": 96.0, "event": "NONE", "label": "RANGE"}},
        }
        result = build_swing_levels(frames, 100.0)
        self.assertTrue(result["available"])
        self.assertEqual(result["nearest_support"]["price"], 99.0)
        self.assertEqual(result["nearest_resistance"]["price"], 101.0)
        self.assertEqual(result["levels_by_timeframe"]["3m"]["event"], "BULLISH BOS")

    def test_bearish_path_is_read_independently_of_up_settlement(self):
        frames = {tf: frame("DOWN") for tf in ("1m", "3m", "5m")}
        result = build_market_path_forecast(
            frames, frames, [],
            {"open": 100150, "high": 100150, "low": 99800, "close": 100000, "volume": 5},
            {"floor_strike": 100200, "seconds_remaining": 300},
            100000,
            {"side": "ABOVE"},
            {},
        )
        self.assertEqual(result["explosive_move"], "DOWN")
        self.assertTrue(result["opposes_settlement_prediction"])
        self.assertEqual(result["thesis_status"], "INVALIDATION PRESSURE")

    def test_single_countertrend_live_candle_does_not_flip_established_path(self):
        bullish = {tf: frame("UP") for tf in ("1m", "3m", "5m")}
        live = {tf: dict(value) for tf, value in bullish.items()}
        live["1m"] = frame("DOWN")
        for tf in live:
            live[tf]["rolling"] = {"ready": True, "score": 0.8}
        bars = [{"time": 60, "open": 100100, "close": 100000}]
        memory = {"ticker": "TEST", "side": "UP", "candidate": None,
                  "candidate_samples": 0, "last_sample": 0}
        result = build_market_path_forecast(
            live, bullish, bars, {"open": 100100, "close": 100000},
            {"ticker": "TEST"}, 100000, {}, {}, memory,
        )
        self.assertEqual(result["side"], "UP")
        self.assertEqual(result["candidate_confirmation_candles"], 0)

    def test_reversal_requires_two_distinct_completed_closes_and_tf_agreement(self):
        bearish = {tf: frame("DOWN") for tf in ("1m", "3m", "5m")}
        for tf in bearish:
            bearish[tf]["rolling"] = {"ready": True, "score": -0.9}
        memory = {"ticker": "TEST", "side": "UP", "candidate": None,
                  "candidate_samples": 0, "last_sample": 0}
        first = build_market_path_forecast(
            bearish, bearish, [{"time": 60, "open": 100100, "close": 100000}],
            None, {"ticker": "TEST"}, 100000, {}, {}, memory,
        )
        self.assertEqual(first["side"], "UP")
        self.assertEqual(first["candidate_confirmation_candles"], 1)
        second = build_market_path_forecast(
            bearish, bearish,
            [{"time": 60, "open": 100100, "close": 100000},
             {"time": 120, "open": 100000, "close": 99900}],
            None, {"ticker": "TEST"}, 99900, {}, {}, first["path_memory"],
        )
        self.assertEqual(second["side"], "DOWN")
        self.assertEqual(second["candidate_confirmation_candles"], 0)


if __name__ == "__main__":
    unittest.main()
