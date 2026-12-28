import unittest

from app.combined_tug import combine


class CombinedTugTests(unittest.TestCase):
    def sample(self, buy, sell, count_buy=1, count_sell=1):
        total = buy + sell
        return {"available": total > 0, "buy_usd": buy, "sell_usd": sell,
            "total_usd": total, "net_usd": buy-sell, "buy_count": count_buy,
            "sell_count": count_sell, "trades": count_buy+count_sell,
            "coverage_ratio": 1.0 if total else 0.0, "venues_live": 1 if total else 0}

    def test_spot_and_perps_become_one_notional_and_delta(self):
        spot = {"windows": {"1m": self.sample(600, 400)}, "venues_live": 2,
                "venues_total": 15, "buy_percent": 60, "sell_percent": 40}
        perp = {"windows": {"1m": self.sample(900, 100)}, "venues_live": 3,
                "venues_total": 7}
        out = combine(spot, perp)
        one = out["windows"]["1m"]
        self.assertEqual(one["buy_usd"], 1500)
        self.assertEqual(one["sell_usd"], 500)
        self.assertEqual(one["buy_count"], 2)
        self.assertEqual(one["sell_count"], 2)
        self.assertEqual(one["buy_percent"], 75.0)
        self.assertGreater(out["score"], 0)
        self.assertEqual(out["side"], "BUYERS")

    def test_no_perp_trades_preserves_spot_totals(self):
        spot = {"windows": {"1m": self.sample(100, 200)}, "venues_live": 1,
                "venues_total": 15}
        perp = {"windows": {}, "venues_live": 0, "venues_total": 7}
        out = combine(spot, perp)
        self.assertEqual(out["buy_usd"], 100)
        self.assertEqual(out["sell_usd"], 200)
        self.assertEqual(out["windows"]["1m"]["buy_percent"], 33.3)

    def test_empty_flow_does_not_create_fake_direction(self):
        out = combine({"windows": {}, "venues_live": 0, "venues_total": 15},
                      {"windows": {}, "venues_live": 0, "venues_total": 7})
        self.assertFalse(out["available"])
        self.assertIsNone(out["delta"])
        self.assertEqual(out["side"], "WAITING")


if __name__ == "__main__":
    unittest.main()
