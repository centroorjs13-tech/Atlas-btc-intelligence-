import unittest

from app.indicators import calculate
from app.intelligence import frame_evidence
from app.main import _history_needs_recovery


def rows(count):
    output = []
    for i in range(count):
        close = 100.0 + i * 0.1
        output.append({
            "time": i * 60,
            "open": close - 0.05,
            "high": close + 0.30,
            "low": close - 0.30,
            "close": close,
            "volume": 1.0 + (i % 7),
        })
    return output


class IndicatorHistoryTests(unittest.TestCase):
    def test_history_recovery_retries_failed_higher_timeframes(self):
        self.assertTrue(_history_needs_recovery({
            "1m": {"status": "LIVE"},
            "5m": {"status": "MISSING"},
            "15m": {"status": "LIVE"},
            "1h": {"status": "LIVE"},
        }))
        self.assertFalse(_history_needs_recovery({
            "1m": {"status": "LIVE"},
            "5m": {"status": "LIVE"},
            "15m": {"status": "LIVE"},
            "1h": {"status": "LIVE"},
        }))

    def test_short_history_does_not_fabricate_ema200(self):
        frame = calculate(rows(100))
        self.assertTrue(frame["ready"])
        self.assertIsNone(frame["ema200"])
        self.assertIsNotNone(frame_evidence(frame, "3m"))

    def test_ema200_is_available_only_after_200_bars(self):
        frame = calculate(rows(200))
        self.assertTrue(frame["ready"])
        self.assertIsNotNone(frame["ema200"])
        self.assertGreater(frame["ema200"], 0)


if __name__ == "__main__":
    unittest.main()
