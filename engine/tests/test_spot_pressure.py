import unittest
import time

from app import spot_pressure


class SpotPressureTests(unittest.TestCase):
    def setUp(self):
        spot_pressure.TRADES.clear()
        for venue in spot_pressure.VENUES:
            spot_pressure.STATUS[venue].update({"status": "CONNECTING", "last_trade": None, "trades": 0, "error": None})

    def test_taker_sides_are_aggregated_as_buy_and_sell(self):
        now = time.time()
        spot_pressure.record_trade("coinbase", "buy", 90000, 1, now)
        spot_pressure.record_trade("coinbase", "sell", 90000, 2, now)
        result = spot_pressure.build_state(now)
        window = result["windows"]["1m"]
        self.assertTrue(window["available"])
        self.assertAlmostEqual(window["buy_percent"], 33.3, places=1)
        self.assertAlmostEqual(window["sell_percent"], 66.7, places=1)

    def test_old_trades_do_not_leak_into_short_windows(self):
        now = time.time()
        spot_pressure.record_trade("binance", "sell", 90000, 1, now - 90)
        spot_pressure.record_trade("binance", "sell", 90000, 1, now - 89)
        result = spot_pressure.build_state(now)
        self.assertFalse(result["windows"]["15s"]["available"])
        self.assertFalse(result["windows"]["1m"]["available"])
        self.assertTrue(result["windows"]["3m"]["available"])

    def test_takeover_requires_two_live_venues(self):
        now = time.time()
        for venue in ("coinbase", "binance"):
            for _ in range(4):
                spot_pressure.record_trade(venue, "sell", 90000, 0.5, now)
        result = spot_pressure.build_state(now)
        self.assertTrue(result["seller_takeover"])
        self.assertEqual(result["venues_live"], 2)

    def test_large_trade_tape_summarizes_notional_and_aggressor_side(self):
        now = time.time()
        spot_pressure.record_trade("coinbase", "buy", 100000, 1.5, now)
        spot_pressure.record_trade("binance", "sell", 100000, 2.0, now)
        spot_pressure.record_trade("kraken", "buy", 90000, 0.5, now)
        result = spot_pressure.build_state(now)
        large = result["large_trades"]
        self.assertEqual(large["count"], 2)
        self.assertEqual(large["buy_count"], 1)
        self.assertEqual(large["sell_count"], 1)
        self.assertAlmostEqual(large["buy_usd"], 150000)
        self.assertAlmostEqual(large["sell_usd"], 200000)
        self.assertEqual(large["largest"]["side"], "sell")

    def test_empty_state_is_waiting_not_directional(self):
        result = spot_pressure.build_state(time.time())
        self.assertFalse(result["available"])
        self.assertEqual(result["side"], "WAITING")
        self.assertIsNone(result["delta"])


if __name__ == "__main__":
    unittest.main()
