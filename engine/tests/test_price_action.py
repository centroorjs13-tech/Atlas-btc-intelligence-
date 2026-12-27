import unittest

from app.price_action import build_price_action_intelligence, _fvg_read, _timeframe_read, _cluster_level, _level_metrics, _nearest


class PriceActionReaderTests(unittest.TestCase):
    def test_bullish_fvg_is_detected_and_tracks_mitigation(self):
        rows = [
            {"open": 100, "high": 101, "low": 99, "close": 100},
            {"open": 100, "high": 103, "low": 100, "close": 102},
            {"open": 103, "high": 105, "low": 102, "close": 104},
            {"open": 104, "high": 106, "low": 103, "close": 105},
        ]
        result = _fvg_read(rows, 104, 0.5)
        self.assertTrue(result["available"])
        self.assertTrue(any(zone["side"] == "BULLISH" for zone in result["zones"]))
        self.assertTrue(result["fresh_count"] >= 1)

    def test_bearish_fvg_is_detected(self):
        rows = [
            {"open": 105, "high": 106, "low": 104, "close": 105},
            {"open": 104, "high": 105, "low": 101, "close": 102},
            {"open": 100, "high": 103, "low": 99, "close": 100},
        ]
        result = _fvg_read(rows, 100, 0.5)
        self.assertTrue(result["available"])
        self.assertTrue(any(zone["side"] == "BEARISH" for zone in result["zones"]))

    def test_bullish_fvg_inversion_is_detected_after_close_through(self):
        rows = [
            {"open": 100, "high": 101, "low": 99, "close": 100},
            {"open": 100, "high": 103, "low": 100, "close": 102},
            {"open": 103, "high": 105, "low": 102, "close": 104},
            {"open": 101, "high": 102, "low": 98, "close": 99},
        ]
        result = _fvg_read(rows, 99, 0.5)
        zone = next(zone for zone in result["zones"] if zone["side"] == "BULLISH")
        self.assertTrue(zone["inverted"])
        self.assertEqual(zone["state"], "INVERTED")

    def test_reader_waits_without_spot(self):
        result = build_price_action_intelligence({}, {}, None)
        self.assertFalse(result["available"])
        self.assertEqual(result["status"], "WAITING FOR LIVE PRICE")

    def test_reader_uses_all_chart_timeframes_and_reports_weights(self):
        rows = []
        price = 100.0
        for i in range(50):
            close = price + (0.35 if i % 3 else -0.08)
            rows.append({"time": i, "open": price, "high": max(price, close) + 0.15,
                         "low": min(price, close) - 0.15, "close": close, "volume": 10})
            price = close
        completed = {tf: rows for tf in ("1m", "3m", "5m", "15m", "1h")}
        frames = {tf: {"ready": True, "atr": 0.5, "bias": "UP"}
                  for tf in completed}
        result = build_price_action_intelligence(completed, frames, price)
        self.assertTrue(result["available"])
        self.assertEqual(result["weights"]["1m"], 0.55)
        self.assertIn("1h", result["timeframes"])
        self.assertIn("fvg", result["timeframes"]["1m"])


    def test_repeated_one_minute_resistance_builds_a_rejection_zone(self):
        rows = []
        for i in range(40):
            if i in (10, 22):
                rows.append({"open": 108.8, "high": 110.0 + (i == 22)*0.05,
                             "low": 108.5, "close": 108.9, "volume": 20})
            else:
                rows.append({"open": 106.0, "high": 107.0, "low": 105.5,
                             "close": 106.2, "volume": 10})
        result = _timeframe_read(rows, {"atr": 1.0, "bias": "UP"}, 109.9, "1m")
        zone = result["resistance"]
        self.assertIsNotNone(zone)
        self.assertIn(zone["quality"], ("REPEATED", "CONFIRMED SWING ZONE"))
        self.assertGreaterEqual(zone["touches"], 2)
        self.assertGreaterEqual(zone["rejections"], 1)
        self.assertGreater(zone["strength"], 0.2)
        self.assertLessEqual(result["resistance_distance"], 0.75)

    def test_nearby_support_is_retained_as_active_zone(self):
        rows = []
        for i in range(40):
            if i in (10, 22):
                rows.append({"open": 101.2, "high": 101.5, "low": 100.0,
                             "close": 101.1, "volume": 20})
            else:
                rows.append({"open": 104.0, "high": 104.5, "low": 103.5,
                             "close": 104.1, "volume": 10})
        result = _timeframe_read(rows, {"atr": 1.0, "bias": "DOWN"}, 100.1, "1m")
        self.assertIsNotNone(result["support"])
        self.assertGreaterEqual(result["support"]["touches"], 2)
        self.assertLessEqual(result["support_distance"], 0.75)

    def test_unconfirmed_extreme_is_labeled_provisional_not_confirmed(self):
        rows = []
        for i in range(30):
            base = 100 + i*.1
            rows.append({"open": base, "high": base+.08, "low": base-.03,
                         "close": base+.05, "volume": 5})
        result = _timeframe_read(rows, {"atr": .5, "bias": "UP"}, 102.85, "1m")
        self.assertIsNotNone(result["resistance"])
        self.assertEqual(result["resistance"]["quality"], "PROVISIONAL EXTREME")
        self.assertLessEqual(result["resistance"]["strength"], .25)


    def test_nearest_swing_cluster_wins_over_more_frequently_tested_distant_level(self):
        pivots = [(1, 110.2), (4, 110.3),
                  (5, 120.0), (7, 120.1), (9, 120.2), (11, 120.3)]
        level = _cluster_level(pivots, 109.0, 1.0, "resistance")
        self.assertIsNotNone(level)
        self.assertLess(level["price"], 111.0)

    def test_pre_breakout_touch_does_not_count_as_accepted_retest(self):
        rows = [
            {"open": 100.8, "high": 101.5, "low": 100.7, "close": 101.2},
            {"open": 101.2, "high": 101.8, "low": 101.1, "close": 101.5},
            {"open": 101.5, "high": 101.9, "low": 101.2, "close": 101.6},
        ]
        result = _level_metrics(rows, {"low": 100.0, "high": 101.0},
                                "resistance", .2)
        self.assertEqual(result["status"], "BREAKOUT ABOVE ZONE — RETEST PENDING")
        self.assertFalse(result["breakout_retest"])
        self.assertNotEqual(result["status"], "BREAKOUT ACCEPTED / RETEST HELD")

    def test_retest_after_two_close_breakout_is_accepted(self):
        rows = [
            {"open": 100.8, "high": 101.5, "low": 100.7, "close": 101.2},
            {"open": 101.2, "high": 101.8, "low": 101.1, "close": 101.5},
            {"open": 101.5, "high": 101.7, "low": 100.9, "close": 101.2},
        ]
        result = _level_metrics(rows, {"low": 100.0, "high": 101.0},
                                "resistance", .2)
        self.assertTrue(result["breakout_retest"])
        self.assertEqual(result["status"], "BREAKOUT ACCEPTED / RETEST HELD")

    def test_failed_resistance_breakout_can_close_back_inside_zone(self):
        rows = [{"open": 100.8, "high": 102.0, "low": 100.4, "close": 100.8}]
        result = _level_metrics(rows, {"low": 100.0, "high": 101.0},
                                "resistance", .2)
        self.assertEqual(result["failed_breakouts"], 1)
        self.assertEqual(result["status"], "FAILED BREAKOUT / REJECTION")


    def test_nearest_swing_reports_distance_and_prefers_nearest_actionable_level(self):
        reads = [
            {"timeframe": "1m", "resistance": {"low": 105.0, "high": 106.0, "price": 105.5, "strength": .3}},
            {"timeframe": "3m", "resistance": {"low": 103.0, "high": 104.0, "price": 103.5, "strength": .2}},
        ]
        level = _nearest(reads, "resistance", 102.0)
        self.assertEqual(level["source_timeframe"], "3m")
        self.assertEqual(level["distance"], 1.0)

    def test_far_swing_does_not_become_active_price_obstacle(self):
        rows = []
        for i in range(40):
            base = 100.5 + (i % 5) * .1
            rows.append({"open": base, "high": base+.1, "low": base-.1,
                         "close": base, "volume": 5})
        result = build_price_action_intelligence(
            {tf: rows for tf in ("1m", "3m", "5m", "15m", "1h")},
            {tf: {"ready": True, "atr": .2, "bias": "UP"} for tf in ("1m", "3m", "5m", "15m", "1h")},
            100.0)
        self.assertEqual(result["obstacle_context"]["status"], "CLEAR")


    def test_high_relative_volume_confirms_swing_rejection(self):
        rows = [
            {"open": 100.5, "high": 101.0, "low": 100.2, "close": 100.6, "volume": 10}
            for _ in range(8)
        ]
        rows[6] = {"open": 100.5, "high": 102.0, "low": 100.2,
                   "close": 100.4, "volume": 30}
        result = _level_metrics(rows, {"low": 100.0, "high": 101.0},
                                "resistance", .2)
        self.assertEqual(result["volume_confirmed_rejections"], 1)
        self.assertGreater(result["strength"], .18)


if __name__ == "__main__":
    unittest.main()
