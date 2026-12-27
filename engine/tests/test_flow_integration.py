import time
import unittest

from app.intelligence import (
    _spot_flow_evidence,
    build_kalshi_prediction,
    build_market_path_forecast,
)
from app import spot_pressure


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
        "structure": {
            "score": 1.0 if bullish else -1.0,
            "label": "HH + HL" if bullish else "LH + LL",
            "event": "BULLISH BOS" if bullish else "BEARISH BOS",
            "swing_high": 100200.0, "swing_low": 99800.0,
        },
        "volume_ratio": 2.0, "candle_pressure": 0.8 if bullish else -0.8,
        "bb_width_pct": 0.5, "atr_pct": 0.05,
        "adx": 30.0, "plus_di": 35.0 if bullish else 8.0,
        "minus_di": 8.0 if bullish else 35.0,
        "candle_pattern": {"score": 0.5 if bullish else -0.5, "pattern": "TEST"},
        "divergence": {"score": 0.0}, "williams_r": -20.0 if bullish else -80.0,
    }


class SpotFlowIntegrationTests(unittest.TestCase):
    def test_prior_round_pressure_is_retained_as_decaying_context(self):
        result = _spot_flow_evidence({
            "available": True, "score": -0.50,
            "carryover_score": 1.0, "carryover_weight": 0.15,
            "venues_live": 3,
        })
        self.assertTrue(result["available"])
        self.assertAlmostEqual(result["score"], -0.275, places=3)
        self.assertEqual(result["carryover_weight"], 0.15)

    def test_absorption_dampens_flow_instead_of_treating_it_as_confirmation(self):
        result = _spot_flow_evidence({
            "available": True, "score": 0.80,
            "price_reaction_1m_bps": -3.0, "venues_live": 3,
        })
        self.assertTrue(result["absorption"])
        self.assertLess(result["score"], 0.80)

    def test_new_round_resets_immediate_windows_but_keeps_rolling_context(self):
        spot_pressure.TRADES.clear()
        now = time.time()
        spot_pressure.record_trade("coinbase", "buy", 100000, 1.0, now - 10)
        spot_pressure.record_trade("coinbase", "buy", 100001, 1.0, now - 9)
        result = spot_pressure.build_state(now, round_start_ts=now - 5)
        self.assertFalse(result["windows"]["15s"]["available"])
        self.assertFalse(result["windows"]["30s"]["available"])
        self.assertFalse(result["windows"]["1m"]["available"])
        self.assertTrue(result["windows"]["3m"]["available"])
        self.assertTrue(result["windows"]["5m"]["available"])

    def test_live_path_surfaces_strong_buying_against_bearish_charts(self):
        bearish = {tf: frame("DOWN") for tf in ("1m", "3m", "5m")}
        result = build_market_path_forecast(
            bearish, bearish, [], None, {"ticker": "TEST"}, 100000,
            {"side": "BELOW"}, 
            {"price_available": True, "price_score": 0.80},
            {"ticker": "TEST", "side": "DOWN"},
            {"available": True, "score": 0.90, "venues_live": 3,
             "price_reaction_1m_bps": 3.0},
        )
        self.assertTrue(result["flow_chart_conflict"])
        self.assertIn("BUYING PRESSURE + UP REPRICING VS BEARISH CHART", result["status"])
        self.assertEqual(result["thesis_status"], "FLOW + KALSHI / CHART DISAGREEMENT")


    def test_live_kalshi_extreme_up_quote_is_not_hidden_by_bearish_chart(self):
        bearish = {tf: frame("DOWN") for tf in ("1m", "3m", "5m")}
        result = build_market_path_forecast(
            bearish, bearish, [], None, {"ticker": "TEST"}, 100000,
            {"side": "BELOW"},
            {"price_available": True, "price_score": 1.0},
            {"ticker": "TEST", "side": "DOWN"},
            {"available": False},
        )
        self.assertTrue(result["kalshi_quote_conflict"])
        self.assertIn("UP CONTRACT REPRICING VS BEARISH CHART", result["status"])

    def test_settlement_model_assigns_substantial_weight_to_spot_flow(self):
        now = time.time()
        bearish = frame("DOWN")
        frames = {tf: dict(bearish) for tf in ("1m", "3m", "5m", "15m", "1h")}
        market = {
            "available": True, "ticker": "KXBTC15M-TEST",
            "floor_strike": 100000.0, "seconds_remaining": 300,
            "contract_quotes": {
                "available": True, "up_bid": 0.98, "up_ask": 0.999,
                "down_bid": 0.001, "down_ask": 0.02, "updated": now,
            },
        }
        result = build_kalshi_prediction(
            market, 100050.0, frames, -0.70, "DOWN", {}, 
            {"available": True, "score": 0.90, "venues_live": 3,
             "price_reaction_1m_bps": 3.0},
        )
        self.assertTrue(result["available"])
        self.assertGreaterEqual(result["spot_flow_weight"], 0.30)
        self.assertGreaterEqual(result["kalshi_quote_weight"], 0.10)


if __name__ == "__main__":
    unittest.main()
