import unittest

from app import micro_timeframes as micro


class MicroTimeframeTests(unittest.TestCase):
    def setUp(self):
        for bars in micro.MICRO_BARS.values():
            bars.clear()

    def test_micro_candles_are_built_from_live_ticks_and_keep_separate_timeframes(self):
        for stamp, price in ((100, 100.0), (115, 100.1), (130, 100.2), (145, 100.3), (160, 100.4)):
            micro.update_micro_candles(price, stamp, 0.01)
        self.assertGreaterEqual(len(micro.MICRO_BARS["15s"]), 4)
        self.assertGreaterEqual(len(micro.MICRO_BARS["30s"]), 2)
        self.assertEqual(micro.MICRO_BARS["15s"][-1]["close"], 100.4)

    def test_micro_context_is_advisory_and_reports_warming_when_insufficient(self):
        result = micro.build_micro_timeframe_intelligence(200)
        self.assertEqual(result["role"], "ADVISORY ONLY")
        self.assertIn("15s", result["timeframes"])
        self.assertIn("30s", result["timeframes"])
        self.assertEqual(result["timeframes"]["30s"]["direction"], "WARMING")
        self.assertIn("cannot flip settlement", result["policy"])

    def test_15s_and_30s_need_completed_fresh_candles(self):
        ticks = ((100, 100.0), (115, 100.1), (130, 100.2), (145, 100.3),
                 (160, 100.4), (175, 100.5), (190, 100.6), (205, 100.7), (220, 100.8))
        for stamp, price in ticks:
            micro.update_micro_candles(price, stamp)
        result = micro.build_micro_timeframe_intelligence(240)
        self.assertTrue(result["timeframes"]["15s"]["available"])
        self.assertTrue(result["timeframes"]["30s"]["available"])
        self.assertIn(result["alignment"], ("ALIGNED", "CONFLICTING", "NO CLEAR DIRECTION"))


if __name__ == "__main__":
    unittest.main()
