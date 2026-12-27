import unittest
from unittest.mock import patch

from app.early_signal import build_early_directional_signal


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
        self.assertIn("FAST CHARTS", result["aligned_groups"])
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
        self.assertEqual(result["direction"], "NEUTRAL")
        self.assertEqual(result["status"], "MIXED")

    def test_waits_without_active_round(self):
        result = build_early_directional_signal({}, market={}, spot=None)
        self.assertFalse(result["available"])
        self.assertEqual(result["status"], "WAITING")


if __name__ == "__main__":
    unittest.main()
