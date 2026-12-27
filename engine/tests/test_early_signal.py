import unittest
from unittest.mock import patch

from app.early_signal import build_early_directional_signal, build_momentum_intelligence


def fake_frame(score):
    return {"ready": True, "test_score": score}


class EarlyDirectionalSignalTests(unittest.TestCase):
    def setUp(self):
        self.market = {
            "available": True, "ticker": "KXBTC15M-TEST",
            "floor_strike": 90000, "seconds_remaining": 600,
        }

    @patch("app.early_signal.frame_evidence")
    @patch("app.early_signal._spot_flow_evidence")
    def test_one_strong_feed_is_emerging_not_confirmed(self, flow_mock, frame_mock):
        frame_mock.side_effect = lambda frame, tf: None
        flow_mock.return_value = {"available": True, "score": 0.90}
        result = build_early_directional_signal(
            {}, {}, {"available": True}, {}, self.market, 90010, {}, {}
        )
        self.assertEqual(result["direction"], "UP")
        self.assertEqual(result["status"], "EMERGING")

    @patch("app.early_signal.frame_evidence")
    @patch("app.early_signal._spot_flow_evidence")
    def test_chart_and_spot_flow_can_confirm_early_direction(self, flow_mock, frame_mock):
        frame_mock.side_effect = lambda frame, tf: {"score": frame["test_score"]} if frame.get("ready") else None
        flow_mock.return_value = {"available": True, "score": 0.80}
        frames = {tf: fake_frame(0.80) for tf in ("1m", "3m", "5m")}
        result = build_early_directional_signal(
            frames, frames, {"available": True}, {}, self.market, 90010, {}, {}
        )
        self.assertEqual(result["direction"], "UP")
        self.assertEqual(result["status"], "CONFIRMED")
        self.assertIn("FAST CHART + RSI/MACD", result["aligned_groups"])
        self.assertIn("LIVE SPOT BUYERS / SELLERS", result["aligned_groups"])

    @patch("app.early_signal.frame_evidence")
    @patch("app.early_signal._spot_flow_evidence")
    def test_opposing_chart_and_flow_remain_mixed(self, flow_mock, frame_mock):
        frame_mock.side_effect = lambda frame, tf: {"score": frame["test_score"]} if frame.get("ready") else None
        flow_mock.return_value = {"available": True, "score": -0.80}
        frames = {tf: fake_frame(0.80) for tf in ("1m", "3m", "5m")}
        result = build_early_directional_signal(
            frames, frames, {"available": True}, {}, self.market, 90010, {}, {}
        )
        self.assertEqual(result["direction"], "UP")
        self.assertEqual(result["status"], "EMERGING")
        self.assertIn("LIVE SPOT BUYERS / SELLERS", result["opposing_groups"])

    def test_momentum_is_one_minute_led_and_reports_failed_breakout(self):
        frames = {}
        completed = {}
        for tf in ("1m", "3m", "5m"):
            frames[tf] = {
                "ready": True, "close": 100.5, "high": 102, "low": 99,
                "ema9": 100.2, "ema21": 100.0, "ema50": 99.8,
                "atr": 1.0, "rsi": 54, "macd": 0.2,
                "macd_signal": 0.1, "macd_histogram": 0.1,
                "volume_ratio": 1.4,
            }
            completed[tf] = {
                "ready": True, "high": 101, "low": 98,
                "rsi": 51, "macd": 0.1, "macd_signal": 0.1,
                "macd_histogram": 0.0,
            }
        result = build_momentum_intelligence(frames, completed, {})
        self.assertEqual(result["primary_timeframe"], "1m")
        self.assertEqual(result["timeframe_weights"], {"1m": 0.65, "3m": 0.25, "5m": 0.10})
        self.assertEqual(result["one_minute_setup"], "UPSIDE BREAK REJECTING · LIVE")
        self.assertLess(result["timeframes"]["1m"]["setup_score"], 0)


    @patch("app.early_signal.frame_evidence")
    @patch("app.early_signal._spot_flow_evidence")
    def test_preliminary_chart_spot_lean_is_available_while_strike_pending(self, flow_mock, frame_mock):
        frame_mock.side_effect = lambda frame, tf: None
        flow_mock.return_value = {"available": True, "score": -0.90}
        result = build_early_directional_signal(
            {}, {}, {"available": True}, {}, {}, 90010, {}, {}
        )
        self.assertTrue(result["available"])
        self.assertEqual(result["direction"], "DOWN")
        self.assertTrue(result["preliminary"])
        self.assertEqual(result["market_status"], "STRIKE PENDING")
        self.assertIn("Preliminary chart/spot assessment only", result["reason"])

    @patch("app.early_signal.frame_evidence")
    @patch("app.early_signal._spot_flow_evidence")
    def test_active_market_early_signal_is_not_preliminary(self, flow_mock, frame_mock):
        frame_mock.side_effect = lambda frame, tf: None
        flow_mock.return_value = {"available": True, "score": 0.90}
        result = build_early_directional_signal(
            {}, {}, {"available": True}, {}, self.market, 90010, {}, {}
        )
        self.assertFalse(result["preliminary"])
        self.assertEqual(result["market_status"], "ACTIVE MARKET")

    def test_waits_without_active_round(self):
        result = build_early_directional_signal({}, market={}, spot=None)
        self.assertFalse(result["available"])
        self.assertEqual(result["status"], "WAITING")


if __name__ == "__main__":
    unittest.main()
