import unittest

from app.coinbase_feed import recoverable_missing_trades


class CoinbaseFeedTests(unittest.TestCase):
    def test_recovers_only_a_complete_contiguous_gap(self):
        rows = [
            {"trade_id": 12, "price": "90012", "size": "0.2"},
            {"trade_id": 10, "price": "90010", "size": "0.1"},
            {"trade_id": 11, "price": "90011", "size": "0.3"},
            {"trade_id": 13, "price": "90013", "size": "0.1"},
        ]
        recovered = recoverable_missing_trades(10, 13, rows)
        self.assertEqual([int(row["trade_id"]) for row in recovered], [11, 12])

    def test_refuses_partial_or_invalid_gap_recovery(self):
        rows = [{"trade_id": 11, "price": "90011", "size": "0.1"}]
        self.assertIsNone(recoverable_missing_trades(10, 13, rows))
        self.assertIsNone(recoverable_missing_trades(10, 2000, rows))
        self.assertIsNone(recoverable_missing_trades("bad", 13, rows))

    def test_ignores_invalid_and_out_of_range_rows(self):
        rows = [
            {"trade_id": 10, "price": "90010", "size": "0.1"},
            {"trade_id": 11, "price": "0", "size": "0.1"},
            {"trade_id": 12, "price": "90012", "size": "0.1"},
            {"trade_id": 13, "price": "90013", "size": "0.1"},
        ]
        self.assertIsNone(recoverable_missing_trades(10, 13, rows))


if __name__ == "__main__":
    unittest.main()
