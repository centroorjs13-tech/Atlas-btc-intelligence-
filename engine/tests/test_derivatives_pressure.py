import time
import unittest

from app import derivatives_pressure as dp


class DerivativesPressureTests(unittest.TestCase):
    def setUp(self):
        dp.TRADES.clear()
        dp.LIQUIDATIONS.clear()
        dp.LIQUIDATION_STATUS.update({"status": "CONNECTING", "last_event": None, "events": 0, "error": None})
        for venue in dp.VENUES:
            dp.STATUS[venue].update({"status": "CONNECTING", "last_trade": None,
                "first_seen_at": None, "trades": 0, "error": None})

    def test_linear_and_inverse_contract_notional_are_normalized(self):
        now = time.time()
        dp.record_trade("binance_futures", "buy", 100000, 0.25, now)
        # Inverse BTC perpetual amount is already USD contract face value.
        dp.record_trade("deribit", "sell", 100000, 25000, now, usd_notional=25000)
        state = dp.build_state(now)
        one = state["windows"]["1m"]
        self.assertAlmostEqual(one["buy_usd"], 25000)
        self.assertAlmostEqual(one["sell_usd"], 25000)
        self.assertEqual(one["trades"], 2)

    def test_bad_side_and_non_finite_values_are_rejected(self):
        before = len(dp.TRADES)
        dp.record_trade("hyperliquid", "unknown", 100000, 1, time.time())
        dp.record_trade("bitmex", "buy", float("nan"), 1, time.time())
        self.assertEqual(len(dp.TRADES), before)

    def test_tape_is_newest_first_and_limited_to_sixty(self):
        now = time.time()
        for i in range(70):
            dp.record_trade("bitunix", "buy" if i % 2 else "sell",
                            100000, .001, now - i * .5)
        tape = dp.build_state(now)["recent_trades"]
        self.assertEqual(len(tape), 60)
        self.assertEqual(tape, sorted(tape, key=lambda t: t["timestamp"], reverse=True))
        self.assertTrue(all(t["market_type"] == "PERP" for t in tape))

    def test_liquidations_are_exposed_separately_from_execution_pressure(self):
        now = time.time()
        dp.record_trade("binance_futures", "buy", 100000, .1, now)
        dp.LIQUIDATIONS.append({"venue": "binance_futures", "side": "sell",
            "price": 100000.0, "size": .5, "usd": 50000.0, "time": now})
        state = dp.build_state(now)
        self.assertAlmostEqual(state["windows"]["1m"]["buy_usd"], 10000)
        self.assertEqual(state["liquidations"]["events_1m"], 1)
        self.assertAlmostEqual(state["liquidations"]["sell_usd_1m"], 50000)

    def test_feed_status_is_reported_separately(self):
        now = time.time()
        dp.record_trade("whitebit", "buy", 100000, .01, now)
        state = dp.build_state(now)
        self.assertEqual(state["venues_total"], 7)
        self.assertEqual(state["feeds"]["whitebit"]["status"], "LIVE")
        self.assertEqual(state["venues_live"], 1)


if __name__ == "__main__":
    unittest.main()
