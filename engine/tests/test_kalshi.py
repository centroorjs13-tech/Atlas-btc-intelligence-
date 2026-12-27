import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from app.kalshi import fetch_current_market


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, markets):
        self.get = AsyncMock(return_value=FakeResponse({"markets": markets}))


class KalshiPreloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_active_market_and_stages_next_published_round(self):
        now = datetime.now(timezone.utc)
        open_now = (now - timedelta(minutes=1)).isoformat()
        close_now = (now + timedelta(minutes=14)).isoformat()
        next_open = close_now
        next_close = (now + timedelta(minutes=29)).isoformat()
        client = FakeClient([
            {"ticker": "KXBTC15M-CURRENT", "status": "open",
             "open_time": open_now, "close_time": close_now, "floor_strike": "90000"},
            {"ticker": "KXBTC15M-NEXT", "status": "open",
             "open_time": next_open, "close_time": next_close, "floor_strike": "90100"},
        ])
        result = await fetch_current_market(client)
        self.assertTrue(result["available"])
        self.assertEqual(result["ticker"], "KXBTC15M-CURRENT")
        self.assertEqual(result["next_market"]["ticker"], "KXBTC15M-NEXT")
        self.assertEqual(result["next_market"]["floor_strike"], 90100.0)

    async def test_returns_preloaded_next_market_when_no_round_is_open(self):
        now = datetime.now(timezone.utc)
        next_open = (now + timedelta(minutes=1)).isoformat()
        next_close = (now + timedelta(minutes=16)).isoformat()
        client = FakeClient([
            {"ticker": "KXBTC15M-NEXT", "status": "open",
             "open_time": next_open, "close_time": next_close, "floor_strike": "90100"},
        ])
        result = await fetch_current_market(client)
        self.assertFalse(result["available"])
        self.assertEqual(result["next_market"]["ticker"], "KXBTC15M-NEXT")



if __name__ == "__main__":
    unittest.main()
