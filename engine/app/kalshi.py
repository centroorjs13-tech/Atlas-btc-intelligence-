"""Read-only discovery and quote collection for the active Kalshi BTC 15-minute market."""
import time
from datetime import datetime, timezone

BASE = "https://external-api.kalshi.com/trade-api/v2"
SERIES = "KXBTC15M"

def _ts(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None

def _number(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None

async def fetch_current_market(client):
    now = time.time()
    checked = datetime.now(timezone.utc).isoformat()
    try:
        response = await client.get(f"{BASE}/markets", params={"series_ticker": SERIES, "status": "open", "limit": 50})
        response.raise_for_status()
        payload = response.json()
        markets = payload.get("markets", []) if isinstance(payload, dict) else []
        active, upcoming, diagnostics = [], [], []
        for market in markets:
            close_value = market.get("close_time") or market.get("expected_expiration_time") or market.get("latest_expiration_time") or market.get("expiration_time")
            close_ts = _ts(close_value)
            open_ts = _ts(market.get("open_time"))
            strike = _number(market.get("floor_strike"))
            diagnostics.append({"ticker": market.get("ticker"), "status": market.get("status"),
                                "open_time": market.get("open_time"), "close_time": close_value,
                                "floor_strike": market.get("floor_strike")})
            if close_ts is None or close_ts <= now or strike is None or strike <= 0:
                continue
            record = {
                "available": True, "series_ticker": SERIES, "ticker": market.get("ticker"),
                "title": market.get("title"), "status": market.get("status"), "floor_strike": strike,
                "strike_type": market.get("strike_type"), "rules_primary": market.get("rules_primary"),
                "open_time": market.get("open_time"), "close_time": close_value, "open_ts": open_ts,
                "close_ts": close_ts, "seconds_remaining": max(0, int(close_ts - now)),
                "yes_bid_dollars": market.get("yes_bid_dollars"), "yes_ask_dollars": market.get("yes_ask_dollars"),
                "no_bid_dollars": market.get("no_bid_dollars"), "no_ask_dollars": market.get("no_ask_dollars"),
                "last_price_dollars": market.get("last_price_dollars"), "volume_fp": market.get("volume_fp"),
                "open_interest_fp": market.get("open_interest_fp"), "checked_at": checked,
                "source": "Kalshi public market-data API", "market_count": len(markets)
            }
            if open_ts is None or open_ts <= now:
                active.append(record)
            else:
                upcoming.append(record)
        active.sort(key=lambda item: item["close_ts"])
        upcoming.sort(key=lambda item: item["open_ts"] or float("inf"))
        next_market = upcoming[0] if upcoming else None
        if active:
            result = active[0]
            result["next_market"] = next_market
            result["discovery_checked_at"] = time.time()
            return result
        return {
            "available": False, "series_ticker": SERIES,
            "reason": f"Kalshi API responded, but no active BTC 15-minute market had a published strike and valid time window. Returned {len(markets)} markets.",
            "market_count": len(markets), "sample_markets": diagnostics[:3],
            "checked_at": checked, "source": "Kalshi public market-data API",
            "next_market": next_market
        }
    except Exception as exc:
        return {"available": False, "series_ticker": SERIES,
                "reason": f"Kalshi market feed error: {type(exc).__name__}: {str(exc)[:180]}",
                "checked_at": checked, "source": "Kalshi public market-data API"}

def _levels(book, side, dollars=True):
    raw = book.get(side) or []
    if isinstance(raw, dict):
        raw = raw.get("bids") or raw.get("levels") or []
    levels = []
    for item in raw:
        try:
            price, quantity = item[0], item[1]
            price = float(price)
            if not dollars or price > 1:
                price /= 100.0
            quantity = float(quantity)
            if 0 < price < 1 and quantity > 0:
                levels.append((price, quantity))
        except (TypeError, ValueError, IndexError):
            continue
    return levels

async def fetch_market_orderbook(client, ticker):
    """Fetch one active market's bid-only book and derive the binary asks from opposite bids."""
    checked = time.time()
    try:
        response = await client.get(f"{BASE}/markets/{ticker}/orderbook", params={"depth": 10})
        response.raise_for_status()
        payload = response.json()
        book = payload.get("orderbook_fp") or payload.get("orderbook") or {}
        fp = "yes_dollars" in book or "no_dollars" in book
        yes = _levels(book, "yes_dollars" if fp else "yes", dollars=fp)
        no = _levels(book, "no_dollars" if fp else "no", dollars=fp)
        yes_bid = max((p for p, _ in yes), default=None)
        no_bid = max((p for p, _ in no), default=None)
        yes_ask = 1.0 - no_bid if no_bid is not None else None
        no_ask = 1.0 - yes_bid if yes_bid is not None else None
        yes_depth = sum(q for _, q in sorted(yes, reverse=True)[:5])
        no_depth = sum(q for _, q in sorted(no, reverse=True)[:5])
        total = yes_depth + no_depth
        return {
            "available": yes_bid is not None or no_bid is not None,
            "up_bid": yes_bid, "up_ask": yes_ask,
            "down_bid": no_bid, "down_ask": no_ask,
            "up_spread": round(yes_ask - yes_bid, 6) if yes_ask is not None and yes_bid is not None else None,
            "down_spread": round(no_ask - no_bid, 6) if no_ask is not None and no_bid is not None else None,
            "up_depth": yes_depth, "down_depth": no_depth,
            "depth_imbalance": (yes_depth - no_depth) / total if total else None,
            "up_levels": len(yes), "down_levels": len(no),
            "updated": checked, "source": "Kalshi public REST order book; 5-second polling",
            "reason": None if yes_bid is not None or no_bid is not None else "Kalshi returned an empty order book."
        }
    except Exception as exc:
        return {"available":False,"reason":f"Kalshi order-book error: {type(exc).__name__}: {str(exc)[:160]}","updated":checked,"source":"Kalshi public REST order book"}
