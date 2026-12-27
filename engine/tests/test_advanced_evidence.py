import unittest

from app.advanced_evidence import build_advanced_evidence


def candles(count=80, start=90000.0, drift=1.5):
    rows = []
    price = start
    for i in range(count):
        nxt = price + drift + ((i % 5) - 2) * 0.35
        rows.append({"time": i * 60, "open": price, "high": max(price, nxt) + 1.0,
                     "low": min(price, nxt) - 1.0, "close": nxt, "volume": 10 + i % 4})
        price = nxt
    return rows


class AdvancedEvidenceTests(unittest.TestCase):
    def test_statistical_context_is_available_and_bounded(self):
        rows = candles()
        frames = {"1m": {"ready": True, "close": rows[-1]["close"], "vwap": rows[-10]["close"],
                         "atr": 2.0, "atr_pct": 0.002, "ema9": rows[-1]["close"],
                         "ema21": rows[-5]["close"], "adx": 24, "advanced": {"squeeze": {"on": False}}}}
        result = build_advanced_evidence(frames, {"1m": rows}, [], now=5000)
        stat = result["statistical_context"]
        self.assertTrue(stat["available"])
        self.assertGreaterEqual(stat["score"], -1)
        self.assertLessEqual(stat["score"], 1)
        self.assertIsNotNone(stat["return_zscore"])

    def test_cross_exchange_requires_multiple_fresh_venues(self):
        trades = []
        for venue, base in (("coinbase", 90000), ("binance", 90001), ("kraken", 89999)):
            trades.extend([
                {"venue": venue, "time": 4990, "price": base, "size": .01},
                {"venue": venue, "time": 4998, "price": base + 20, "size": .01},
            ])
        result = build_advanced_evidence({}, {}, trades, now=5000)["cross_exchange_price"]
        self.assertTrue(result["available"])
        self.assertEqual(result["active_venues"], 3)
        self.assertEqual(result["status"], "BROAD UPSIDE PRICE CONFIRMATION")

    def test_stale_venue_prints_are_excluded(self):
        trades = [{"venue": "coinbase", "time": 4000, "price": 90000, "size": .01},
                  {"venue": "coinbase", "time": 4001, "price": 90020, "size": .01}]
        result = build_advanced_evidence({}, {}, trades, now=5000)["cross_exchange_price"]
        self.assertFalse(result["available"])

    def test_volatility_regime_is_context_not_direction(self):
        rows = candles()
        frames = {"1m": {"ready": True, "close": rows[-1]["close"], "atr": 2,
                         "atr_pct": .002, "ema9": rows[-1]["close"], "ema21": rows[-5]["close"],
                         "adx": 28, "advanced": {"squeeze": {"on": False}}},
                  "3m": {}, "5m": {}}
        result = build_advanced_evidence(frames, {"1m": rows}, [], now=5000)
        self.assertTrue(result["volatility_regime"]["available"])
        self.assertIn("volatility_regime", result["family_policy"])
        self.assertIn("CONTEXT ONLY", result["family_policy"]["volatility_regime"])


if __name__ == "__main__":
    unittest.main()
