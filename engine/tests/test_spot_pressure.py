import unittest
import time
import threading

from app import spot_pressure


class SpotPressureTests(unittest.TestCase):
    def setUp(self):
        spot_pressure.TRADES.clear()
        for venue in spot_pressure.VENUES:
            spot_pressure.STATUS[venue].update({"status": "CONNECTING", "last_trade": None, "first_seen_at": None, "trades": 0, "error": None})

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

    def test_top_level_notional_and_trade_count_are_unique_one_minute_prints(self):
        now = time.time()
        for venue in ("coinbase", "binance"):
            spot_pressure.record_trade(venue, "buy", 90000, 1.0, now - 20)
            spot_pressure.record_trade(venue, "sell", 90000, 0.5, now - 10)
            spot_pressure.record_trade(venue, "sell", 90000, 1.5, now - 90)
            spot_pressure.record_trade(venue, "sell", 90000, 1.5, now - 89)
        result = spot_pressure.build_state(now)
        one_minute = result["windows"]["1m"]
        self.assertEqual(result["trades"], one_minute["trades"])
        self.assertAlmostEqual(result["buy_usd"], one_minute["buy_usd"])
        self.assertAlmostEqual(result["sell_usd"], one_minute["sell_usd"])
        self.assertNotAlmostEqual(result["weighted_sell_usd"], result["sell_usd"])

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

    def test_mexc_protobuf_decodes_aggressor_side_and_timestamp(self):
        def varint(value):
            out = bytearray()
            while value > 0x7f:
                out.append((value & 0x7f) | 0x80)
                value >>= 7
            out.append(value)
            return bytes(out)

        def length_field(number, value):
            return varint((number << 3) | 2) + varint(len(value)) + value

        now_ms = int(time.time() * 1000)
        trade = (length_field(1, b"100000") + length_field(2, b"0.125") +
                 varint((3 << 3) | 0) + varint(1) +
                 varint((4 << 3) | 0) + varint(now_ms))
        aggre_deals = length_field(1, trade) + length_field(2, b"spot@public.aggre.deals.v3.api.pb")
        wrapper = length_field(314, aggre_deals)
        decoded = spot_pressure._decode_mexc_aggre_deals(wrapper)
        self.assertEqual(len(decoded), 1)
        self.assertEqual(decoded[0]["tradeType"], 1)
        self.assertEqual(decoded[0]["price"], "100000")
        self.assertEqual(decoded[0]["quantity"], "0.125")
        self.assertAlmostEqual(spot_pressure._timestamp(decoded[0]["time"]), now_ms / 1000, delta=0.01)

    def test_added_spot_venues_accept_normalized_taker_sides(self):
        now = time.time()
        for venue in ("bitget", "mexc", "poloniex", "bitmart", "kucoin", "htx"):
            spot_pressure.record_trade(venue, "buy", 100000, 0.01, now)
            spot_pressure.record_trade(venue, "sell", 100000, 0.02, now)
        result = spot_pressure.build_state(now)
        self.assertEqual(result["venues_total"], 15)
        self.assertEqual(result["buy_count"], 6)
        self.assertEqual(result["sell_count"], 6)
        self.assertAlmostEqual(result["buy_usd"], 6000)
        self.assertAlmostEqual(result["sell_usd"], 12000)

    def test_recent_trade_tape_shows_up_to_fifty_newest_fresh_prints(self):
        now = time.time()
        for index in range(60):
            spot_pressure.record_trade(
                "coinbase", "buy" if index % 2 else "sell", 100000, 0.01,
                now - (60 - index) * 0.5
            )
        spot_pressure.record_trade("coinbase", "buy", 100000, 0.01, now - 120)
        result = spot_pressure.build_state(now)
        tape = result["recent_trades"]
        self.assertEqual(len(tape), 50)
        self.assertEqual([row["timestamp"] for row in tape],
                         sorted((row["timestamp"] for row in tape), reverse=True))
        self.assertEqual(tape[0]["side"], "buy")
        self.assertEqual(tape[0]["notional_usd"], 1000.0)
        self.assertTrue(all(row["age_seconds"] <= 90 for row in tape))

    def test_net_notional_and_flow_price_response_are_exposed(self):
        now = time.time()
        spot_pressure.record_trade("coinbase", "buy", 90000, 1, now - 2)
        spot_pressure.record_trade("coinbase", "buy", 89000, 1, now - 1)
        result = spot_pressure.build_state(now)
        self.assertAlmostEqual(result["net_usd"], result["buy_usd"] - result["sell_usd"])
        self.assertEqual(result["flow_price_read"], "BUYERS ABSORBED / PRICE NOT FOLLOWING")
        self.assertGreater(result["windows"]["1m"]["net_usd"], 0)

    def test_exchange_disagreement_is_reported_without_hiding_flow(self):
        now = time.time()
        for _ in range(3):
            spot_pressure.record_trade("coinbase", "buy", 90000, 0.1, now)
            spot_pressure.record_trade("binance", "sell", 90000, 0.1, now)
        result = spot_pressure.build_state(now)
        self.assertTrue(result["venue_consensus"]["disagreement"])
        self.assertEqual(result["venue_consensus"]["bullish"], 1)
        self.assertEqual(result["venue_consensus"]["bearish"], 1)
        self.assertTrue(result["available"])

    def test_malformed_exchange_timestamps_are_rejected_not_marked_fresh(self):
        before = len(spot_pressure.TRADES)
        for timestamp in ("not-a-timestamp", "", float("nan"), float("inf"), -1):
            spot_pressure.record_trade("coinbase", "buy", 90000, 1, timestamp)
        for price, size in ((float("nan"), 1), (float("inf"), 1),
                            (90000, float("nan")), (90000, float("inf"))):
            spot_pressure.record_trade("coinbase", "buy", price, size, time.time())
        self.assertEqual(len(spot_pressure.TRADES), before)
        self.assertEqual(spot_pressure.STATUS["coinbase"]["trades"], 0)

    def test_numeric_string_exchange_timestamps_are_accepted(self):
        now = time.time()
        milliseconds = str(int(now * 1000))
        microseconds = str(int(now * 1_000_000))
        self.assertAlmostEqual(spot_pressure._timestamp(milliseconds), now, delta=0.01)
        self.assertAlmostEqual(spot_pressure._timestamp(microseconds), now, delta=0.01)
        spot_pressure.record_trade("okx", "buy", 90000, 1, milliseconds)
        self.assertEqual(len(spot_pressure.TRADES), 1)
        self.assertEqual(spot_pressure.TRADES[-1]["venue"], "okx")

    def test_missing_timestamp_uses_receive_time_fallback(self):
        before = time.time()
        spot_pressure.record_trade("coinbase", "buy", 90000, 1, None)
        self.assertEqual(len(spot_pressure.TRADES), 1)
        self.assertGreaterEqual(spot_pressure.TRADES[-1]["time"], before)

    def test_partial_flow_window_reports_and_dampens_incomplete_coverage(self):
        now = time.time()
        spot_pressure.record_trade("coinbase", "buy", 90000, 1, now - 2)
        spot_pressure.record_trade("coinbase", "buy", 90000, 1, now - 1)
        result = spot_pressure.build_state(now)
        window = result["windows"]["1m"]
        self.assertTrue(window["available"])
        self.assertEqual(window["coverage_status"], "PARTIAL")
        self.assertLess(window["coverage_ratio"], .10)
        self.assertLess(abs(window["delta"]), abs(window["raw_delta"]))
        self.assertLess(abs(result["groups"]["immediate"]["delta"]),
                        abs(result["groups"]["immediate"]["raw_delta"]))

    def test_snapshot_is_safe_while_live_feed_appends_trades(self):
        now = time.time()
        errors = []

        def writer():
            try:
                for index in range(1500):
                    spot_pressure.record_trade(
                        "coinbase", "buy" if index % 2 else "sell", 90000, 0.001, now
                    )
            except Exception as exc:  # pragma: no cover - asserted below
                errors.append(exc)

        thread = threading.Thread(target=writer)
        thread.start()
        for _ in range(40):
            spot_pressure.build_state(now)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive(), "trade writer should finish")
        self.assertEqual(errors, [])

    def test_top_level_percentages_match_displayed_one_minute_notional(self):
        now = time.time()
        # $400k buyer-initiated versus $600k seller-initiated executions.
        spot_pressure.record_trade("coinbase", "buy", 100000, 2.0, now - 3)
        spot_pressure.record_trade("coinbase", "buy", 100000, 2.0, now - 2)
        spot_pressure.record_trade("coinbase", "sell", 100000, 3.0, now - 1)
        spot_pressure.record_trade("coinbase", "sell", 100000, 3.0, now)
        result = spot_pressure.build_state(now)
        self.assertAlmostEqual(result["buy_usd"], 400000)
        self.assertAlmostEqual(result["sell_usd"], 600000)
        self.assertEqual(result["buy_percent"], 40.0)
        self.assertEqual(result["sell_percent"], 60.0)
        self.assertEqual(result["buy_count"], 2)
        self.assertEqual(result["sell_count"], 2)
        self.assertEqual(result["buy_percent"] + result["sell_percent"], 100.0)

    def test_single_prints_from_each_live_venue_still_count_toward_volume(self):
        now = time.time()
        spot_pressure.record_trade("coinbase", "buy", 100000, 1, now)
        spot_pressure.record_trade("gemini", "sell", 100000, 2, now)
        spot_pressure.record_trade("bitstamp", "buy", 100000, 3, now)
        result = spot_pressure.build_state(now)
        self.assertEqual(result["buy_count"], 2)
        self.assertEqual(result["sell_count"], 1)
        self.assertAlmostEqual(result["buy_usd"], 400000)
        self.assertAlmostEqual(result["sell_usd"], 200000)
        self.assertEqual(result["windows"]["1m"]["venues_live"], 3)

    def test_venue_breakdown_exposes_buy_sell_print_counts_and_notional(self):
        now = time.time()
        spot_pressure.record_trade("gemini", "buy", 100000, 0.5, now)
        spot_pressure.record_trade("gemini", "sell", 100000, 1.5, now)
        result = spot_pressure.build_state(now)
        gemini = result["windows"]["1m"]["venues"]["gemini"]
        self.assertEqual(gemini["buy_count"], 1)
        self.assertEqual(gemini["sell_count"], 1)
        self.assertEqual(gemini["buy_usd"], 50000)
        self.assertEqual(gemini["sell_usd"], 150000)
        self.assertEqual(gemini["buy_percent"], 25.0)
        self.assertEqual(gemini["sell_percent"], 75.0)

    def test_empty_state_is_waiting_not_directional(self):
        result = spot_pressure.build_state(time.time())
        self.assertFalse(result["available"])
        self.assertEqual(result["side"], "WAITING")
        self.assertIsNone(result["delta"])


if __name__ == "__main__":
    unittest.main()
