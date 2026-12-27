"""Cross-exchange BTC spot aggressor flow. No Kalshi contracts or perpetual futures."""
import asyncio
import json
import time
from collections import deque
from datetime import datetime

import websockets

TRADES = deque(maxlen=50000)
VENUES = ("coinbase", "binance", "kraken", "okx", "bybit")
STATUS = {name: {"status": "CONNECTING", "last_trade": None, "trades": 0, "error": None} for name in VENUES}


def _timestamp(value):
    if value is None:
        return time.time()
    try:
        if isinstance(value, (int, float)):
            value = float(value)
            return value / 1000 if value > 10_000_000_000 else value
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OverflowError):
        return time.time()


def record_trade(venue, side, price, size, timestamp=None):
    """Record a normalized taker/aggressor side: buy means buyer crossed the spread."""
    venue = str(venue).lower()
    side = str(side).lower()
    try:
        price, size = float(price), float(size)
    except (TypeError, ValueError):
        return
    if venue not in STATUS or side not in ("buy", "sell") or price <= 0 or size <= 0:
        return
    stamp = _timestamp(timestamp)
    TRADES.append({"venue": venue, "side": side, "price": price, "size": size,
                   "usd": price * size, "time": stamp})
    STATUS[venue].update({"status": "LIVE", "last_trade": time.time(),
                          "trades": STATUS[venue]["trades"] + 1, "error": None})


def _connected(venue):
    STATUS[venue].update({"status": "CONNECTED", "error": None})


def _failed(venue, exc):
    STATUS[venue].update({"status": "RETRYING", "error": str(exc)[:180]})


def _venue_window(rows, venue):
    selected = [x for x in rows if x["venue"] == venue]
    buy = sum(x["usd"] for x in selected if x["side"] == "buy")
    sell = sum(x["usd"] for x in selected if x["side"] == "sell")
    total = buy + sell
    ordered = sorted(selected, key=lambda x: x["time"])
    first_price = ordered[0]["price"] if ordered else None
    last_price = ordered[-1]["price"] if ordered else None
    price_change_bps = ((last_price / first_price) - 1) * 10000 if first_price and last_price else None
    return {"trades": len(selected), "buy_usd": round(buy, 2), "sell_usd": round(sell, 2),
            "total_usd": round(total, 2), "delta": (buy - sell) / total if total else None,
            "price_change_bps": round(price_change_bps, 2) if price_change_bps is not None else None}


def _window(now, seconds, min_time=None):
    rows = [x for x in TRADES if 0 <= now - x["time"] <= seconds
            and (min_time is None or x["time"] >= min_time)]
    venues = {venue: _venue_window(rows, venue) for venue in VENUES}
    active = [(venue, data) for venue, data in venues.items() if data["trades"] >= 2 and data["delta"] is not None]
    buy_usd = sum(data["buy_usd"] for _, data in active)
    sell_usd = sum(data["sell_usd"] for _, data in active)
    raw_total = buy_usd + sell_usd
    # Primary delta and displayed percentages share the exact same USD-notional denominator.
    delta = (buy_usd - sell_usd) / raw_total if raw_total else None
    raw_buy_percent = buy_usd / raw_total * 100 if raw_total else None
    return {"available": delta is not None, "seconds": seconds, "delta": round(delta, 4) if delta is not None else None,
            "buy_percent": round(raw_buy_percent, 1) if raw_buy_percent is not None else None,
            "sell_percent": round(100 - raw_buy_percent, 1) if raw_buy_percent is not None else None,
            "buy_usd": round(buy_usd, 2), "sell_usd": round(sell_usd, 2),
            "total_usd": round(buy_usd + sell_usd, 2),
            "trades": sum(data["trades"] for _, data in active),
            "venues_live": len(active), "venues": venues,
            "price_change_bps": round(sum(data["price_change_bps"] * data["total_usd"] for _, data in active if data["price_change_bps"] is not None and data["total_usd"] > 0) / sum(data["total_usd"] for _, data in active if data["price_change_bps"] is not None and data["total_usd"] > 0), 2) if any(data["price_change_bps"] is not None and data["total_usd"] > 0 for _, data in active) else None}


def _combine_windows(windows, weights):
    usable = [(name, windows[name]) for name in weights
              if name in windows and windows[name]["available"] and windows[name]["delta"] is not None]
    denom = sum(weights[name] for name, _ in usable)
    if not denom:
        return {"available": False, "delta": None, "buy_percent": None, "sell_percent": None,
                "buy_usd": 0, "sell_usd": 0, "trades": 0, "venues_live": 0,
                "windows": list(weights), "price_change_bps": None}
    # Time windows overlap; weighted averages avoid counting the same trade as unique volume.
    buy_usd = sum(data["buy_usd"] * weights[name] for name, data in usable) / denom
    sell_usd = sum(data["sell_usd"] * weights[name] for name, data in usable) / denom
    total_usd = buy_usd + sell_usd
    delta = (buy_usd - sell_usd) / total_usd if total_usd else 0.0
    buy_percent = buy_usd / total_usd * 100 if total_usd else None
    return {"available": True, "delta": round(delta, 4),
            "buy_percent": round(buy_percent, 1) if buy_percent is not None else None,
            "sell_percent": round(100 - buy_percent, 1) if buy_percent is not None else None,
            "buy_usd": round(buy_usd, 2), "sell_usd": round(sell_usd, 2),
            "trades": max((data["trades"] for _, data in usable), default=0),
            "venues_live": max((data["venues_live"] for _, data in usable), default=0),
            "windows": list(weights),
            "price_change_bps": round(sum(data["price_change_bps"] * weights[name]
                for name, data in usable if data["price_change_bps"] is not None) /
                sum(weights[name] for name, data in usable if data["price_change_bps"] is not None), 2)
                if any(data["price_change_bps"] is not None for _, data in usable) else None}


def build_state(now=None, round_start_ts=None):
    now = time.time() if now is None else float(now)
    windows = {label: _window(now, seconds, round_start_ts if seconds <= 60 else None) for label, seconds in
               (("15s", 15), ("30s", 30), ("1m", 60), ("3m", 180),
                ("5m", 300), ("10m", 600), ("15m", 900))}
    groups = {
        "immediate": _combine_windows(windows, {"15s": 0.40, "30s": 0.30, "1m": 0.30}),
        "short_term": _combine_windows(windows, {"3m": 0.55, "5m": 0.45}),
        "round": _combine_windows(windows, {"10m": 0.50, "15m": 0.50}),
    }
    group_weights = {"immediate": 0.45, "short_term": 0.35, "round": 0.20}
    usable_groups = [(name, groups[name]) for name in group_weights if groups[name]["available"]]
    denom = sum(group_weights[name] for name, _ in usable_groups)
    buy_usd = sum(data["buy_usd"] * group_weights[name] for name, data in usable_groups) / denom if denom else 0.0
    sell_usd = sum(data["sell_usd"] * group_weights[name] for name, data in usable_groups) / denom if denom else 0.0
    total_usd = buy_usd + sell_usd
    delta = (buy_usd - sell_usd) / total_usd if total_usd else None

    live = []
    for venue in VENUES:
        item = dict(STATUS[venue])
        age = now - item["last_trade"] if item.get("last_trade") else None
        item["age_seconds"] = round(age, 1) if age is not None else None
        if age is None:
            item["status"] = "WAITING" if item["status"] == "CONNECTING" else item["status"]
        elif age > 30:
            item["status"] = "STALE"
        else:
            item["status"] = "LIVE"
        live.append((venue, item))
    live_count = sum(1 for _, item in live if item["status"] == "LIVE")
    if live_count == 0:
        delta = None

    immediate = groups["immediate"]["delta"]
    short_term = groups["short_term"]["delta"]
    round_delta = groups["round"]["delta"]
    seller_takeover = bool(live_count >= 2 and immediate is not None and short_term is not None and
                           immediate <= -0.20 and short_term <= -0.05)
    buyer_takeover = bool(live_count >= 2 and immediate is not None and short_term is not None and
                          immediate >= 0.20 and short_term >= 0.05)
    if delta is None:
        side = "WAITING"
    elif delta <= -0.12:
        side = "SELLERS"
    elif delta >= 0.12:
        side = "BUYERS"
    else:
        side = "BALANCED"

    reaction = groups["immediate"].get("price_change_bps")
    # Large-print context is a separate descriptive tape, not an extra vote in the
    # directional flow score (the same prints already contribute to notional delta).
    large_threshold_usd = 100000.0
    recent_five_min = [trade for trade in TRADES if 0 <= now - trade["time"] <= 300]
    large_prints = [trade for trade in recent_five_min if trade["usd"] >= large_threshold_usd]
    large_buy = [trade for trade in large_prints if trade["side"] == "buy"]
    large_sell = [trade for trade in large_prints if trade["side"] == "sell"]
    largest_print = max(large_prints, key=lambda trade: trade["usd"]) if large_prints else None
    large_trade_summary = {
        "available": True, "window_seconds": 300, "threshold_usd": large_threshold_usd,
        "count": len(large_prints), "buy_count": len(large_buy), "sell_count": len(large_sell),
        "buy_usd": round(sum(trade["usd"] for trade in large_buy), 2),
        "sell_usd": round(sum(trade["usd"] for trade in large_sell), 2),
        "largest": ({
            "side": largest_print["side"], "venue": largest_print["venue"],
            "notional_usd": round(largest_print["usd"], 2),
            "age_seconds": round(max(0, now - largest_print["time"]), 1)
        } if largest_print else None)
    }
    acceleration = "WAITING"
    if immediate is not None and short_term is not None:
        gap = immediate - short_term
        acceleration = "BUYING ACCELERATING" if gap >= 0.15 else "SELLING ACCELERATING" if gap <= -0.15 else "PRESSURE STABLE"
    return {"available": delta is not None, "side": side,
            "delta": round(delta, 4) if delta is not None else None,
            "buy_percent": round(buy_usd / total_usd * 100, 1) if total_usd else None,
            "sell_percent": round(sell_usd / total_usd * 100, 1) if total_usd else None,
            "buy_usd": round(buy_usd, 2), "sell_usd": round(sell_usd, 2), "total_usd": round(total_usd, 2),
            "score": round(max(-1, min(1, delta * 2.5)) * (0.55 + 0.45 * min(1.0, live_count / 3.0)), 3) if delta is not None else None,
            "windows": windows, "groups": groups, "seller_takeover": seller_takeover,
            "buyer_takeover": buyer_takeover, "acceleration": acceleration,
            "large_trades": large_trade_summary,
            "price_reaction_1m_bps": windows["1m"].get("price_change_bps"),
            "price_reaction_3m_bps": windows["3m"].get("price_change_bps"),
            "price_reaction_immediate_bps": reaction,
            "venues_live": live_count, "venues_total": len(VENUES),
            "trades": sum(data["trades"] for _, data in usable_groups),
            "feeds": {name: item for name, item in live},
            "source": "BTC spot taker trades only · Coinbase, Binance, Kraken, OKX, Bybit",
            "method": "Seven spot windows grouped as Immediate (15s/30s/1m), Short-term (3m/5m), and Round (10m/15m). Group weights 45%/35%/20%; unavailable windows are excluded and remaining weights normalized. No Kalshi contracts or perpetuals.",
            "updated": now}

async def kraken_spot():
    venue = "kraken"
    while True:
        try:
            async with websockets.connect("wss://ws.kraken.com/v2", ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"method": "subscribe", "params": {"channel": "trade", "symbol": ["BTC/USD"], "snapshot": False}}))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("channel") != "trade":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, trade.get("side"), trade.get("price"), trade.get("qty"), trade.get("timestamp"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def okx_spot():
    venue = "okx"
    while True:
        try:
            async with websockets.connect("wss://ws.okx.com/ws/v5/public", ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": [{"channel": "trades", "instId": "BTC-USDT"}]}))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("arg", {}).get("channel") != "trades":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, trade.get("side"), trade.get("px"), trade.get("sz"), trade.get("ts"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def bybit_spot():
    venue = "bybit"
    while True:
        try:
            async with websockets.connect("wss://stream.bybit.com/v5/public/spot", ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": ["publicTrade.BTCUSDT"]}))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("topic") != "publicTrade.BTCUSDT":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, str(trade.get("S", "")).lower(), trade.get("p"), trade.get("v"), trade.get("T"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)
