import unittest

from app.auction_intelligence import build_auction_intelligence


class AuctionIntelligenceTests(unittest.TestCase):
    def test_builds_round_and_hour_profiles_from_fresh_spot_prints(self):
        now = 10000.0
        trades = []
        for i in range(45):
            price = 90000 + (i % 5) * 5
            trades.append({"time": now - 90 + i, "price": price, "size": .02,
                           "side": "buy" if i % 2 else "sell",
                           "venue": ("coinbase", "kraken", "binance")[i % 3]})
        result = build_auction_intelligence(trades, {"1m": []}, 90020, now, now - 300)
        self.assertTrue(result["available"])
        self.assertEqual(result["data_quality"], "USABLE")
        self.assertTrue(result["round"]["available"])
        self.assertTrue(result["hour"]["available"])
        self.assertIsNotNone(result["round"]["poc"])
        self.assertLessEqual(result["round"]["val"], result["round"]["poc"])
        self.assertGreaterEqual(result["round"]["vah"], result["round"]["poc"])

    def test_old_trades_do_not_contaminate_active_round_profile(self):
        now = 10000.0
        trades = [{"time": now - 1000, "price": 80000, "size": 1,
                   "side": "buy", "venue": "coinbase"}]
        result = build_auction_intelligence(trades, {}, 90000, now, now - 300)
        self.assertFalse(result["round"]["available"])
        self.assertTrue(result["hour"]["available"])

    def test_breakout_requires_completed_closes_beyond_value(self):
        now = 10000.0
        trades = []
        for i in range(40):
            trades.append({"time": now - 60 + i, "price": 90000 + (i % 3) * 5,
                           "size": .03, "side": "buy", "venue": ("coinbase", "kraken", "binance")[i % 3]})
        result = build_auction_intelligence(
            trades, {"1m": [{"close": 90100}, {"close": 90105}, {"close": 90110}]},
            90110, now, now - 300)
        self.assertTrue(result["acceptance_above"])
        self.assertEqual(result["status"], "ACCEPTANCE ABOVE ROUND VALUE")

    def test_missing_spot_is_not_fabricated(self):
        result = build_auction_intelligence([], {}, None, 10000, 9700)
        self.assertFalse(result["available"])
        self.assertEqual(result["status"], "WAITING FOR LIVE SPOT")


if __name__ == "__main__":
    unittest.main()
