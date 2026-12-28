"""Live BTC perpetual/futures execution tape, isolated from spot flow.

All sides are normalized to taker/aggressor direction. Inverse USD contracts
(e.g. Deribit BTC-PERPETUAL and BitMEX XBTUSD) use contract face value as USD
notional; linear BTC contracts use price * BTC size.
"""
import asyncio
import json
import time
from collections import deque
from datetime import datetime
from math import isfinite

import websockets

VENUES = ("binance_futures", "bitmex", "deribit", "dydx", "hyperliquid", "bitunix", "whitebit")
TRADES = deque(maxlen=30000)
STATUS = {v: {"status": "CONNECTING", "last_trade": None, "first_seen_at": None,
              "trades": 0, "error": None} for v in VENUES}
LIQUIDATIONS = deque(maxlen=5000)
LIQUIDATION_STATUS = {"status": "CONNECTING", "last_event": None, "events": 0, "error": None}
LIQUIDATION_SEEN = deque(maxlen=5000)
LIQUIDATION_SEEN_SET = set()


def _ts(value):
    if value is None:
        return time.time()
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            n = float(value)
        else:
            raw = str(value).strip()
            try:
                n = float(raw)
            except ValueError:
                n = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        if not isfinite(n) or n <= 0:
            return None
        if n > 100_000_000_000_000:
            n /= 1_000_000
        elif n > 10_000_000_000:
            n /= 1000
        return n
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def record_trade(venue, side, price, size, timestamp=None, usd_notional=None):
    venue = str(venue).lower()
    side = str(side).lower()
    try:
        price, size = float(price), float(size)
        usd = float(usd_notional) if usd_notional is not None else price * size
    except (TypeError, ValueError):
        return
    stamp = _ts(timestamp)
    if (venue not in STATUS or side not in ("buy", "sell") or stamp is None
            or not all(isfinite(x) and x > 0 for x in (price, size, usd))):
        return
    TRADES.append({"venue": venue, "side": side, "price": price, "size": size,
                   "usd": usd, "time": stamp})
    item = STATUS[venue]
    item.update({"status": "LIVE", "last_trade": time.time(),
                 "first_seen_at": item.get("first_seen_at") or stamp,
                 "trades": item["trades"] + 1, "error": None})


def _connected(venue):
    STATUS[venue].update({"status": "CONNECTED",
                          "first_seen_at": STATUS[venue].get("first_seen_at") or time.time(),
                          "error": None})


def _failed(venue, exc):
    STATUS[venue].update({"status": "RETRYING", "error": str(exc)[:180]})


async def _retry(venue, runner):
    while True:
        try:
            await runner()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def binance_futures():
    venue = "binance_futures"
    async def run():
        # Current USD-M market stream routing: aggTrade belongs on /market.
        async with websockets.connect("wss://fstream.binance.com/market/ws/btcusdt@aggTrade",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            _connected(venue)
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("e") != "aggTrade":
                    continue
                # m=true means buyer was maker, so seller was taker/aggressor.
                side = "sell" if msg.get("m") is True else "buy"
                record_trade(venue, side, msg.get("p"), msg.get("q"), msg.get("T"))
    await _retry(venue, run)


async def bitmex():
    venue = "bitmex"
    async def run():
        async with websockets.connect("wss://ws.bitmex.com/realtime",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            await ws.send(json.dumps({"op": "subscribe", "args": ["trade:XBTUSD"]}))
            _connected(venue)
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("table") != "trade" or msg.get("action") not in ("insert", "partial"):
                    continue
                for t in msg.get("data", []):
                    side = str(t.get("side", "")).lower()
                    # XBTUSD is inverse: size is USD contract face value.
                    record_trade(venue, side, t.get("price"), t.get("size"),
                                 t.get("timestamp"), usd_notional=t.get("size"))
    await _retry(venue, run)


async def deribit():
    venue = "deribit"
    async def run():
        async with websockets.connect("wss://www.deribit.com/ws/api/v2",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "public/subscribe",
                "params": {"channels": ["trades.BTC-PERPETUAL.raw"]}}))
            _connected(venue)
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("method") != "subscription":
                    continue
                for t in (msg.get("params", {}).get("data") or []):
                    # BTC-PERPETUAL is inverse; amount is USD contract value.
                    record_trade(venue, t.get("direction"), t.get("price"), t.get("amount"),
                                 t.get("timestamp"), usd_notional=t.get("amount"))
    await _retry(venue, run)


async def dydx():
    venue = "dydx"
    async def run():
        async with websockets.connect("wss://indexer.dydx.trade/v4/ws",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            await ws.send(json.dumps({"type": "subscribe", "channel": "v4_trades", "id": "BTC-USD"}))
            _connected(venue)
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("channel") != "v4_trades":
                    continue
                contents = msg.get("contents") or {}
                trades = contents.get("trades") or ([contents] if contents.get("side") else [])
                for t in trades:
                    record_trade(venue, t.get("side"), t.get("price"),
                                 t.get("size") or t.get("sizeHuman"),
                                 t.get("createdAt") or t.get("created_at"))
    await _retry(venue, run)


async def hyperliquid():
    venue = "hyperliquid"
    async def run():
        async with websockets.connect("wss://api.hyperliquid.xyz/ws",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            await ws.send(json.dumps({"method": "subscribe",
                "subscription": {"type": "trades", "coin": "BTC"}}))
            _connected(venue)
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("channel") != "trades":
                    continue
                for t in (msg.get("data") or []):
                    # Hyperliquid trade side B/A denotes buyer/seller aggressor.
                    raw_side = str(t.get("side", "")).upper()
                    side = "buy" if raw_side == "B" else "sell" if raw_side == "A" else None
                    record_trade(venue, side, t.get("px"), t.get("sz"), t.get("time"))
    await _retry(venue, run)


async def bitunix():
    venue = "bitunix"
    async def run():
        async with websockets.connect("wss://fapi.bitunix.com/public/",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            await ws.send(json.dumps({"op": "subscribe", "args": [{"symbol": "BTCUSDT", "ch": "trade"}]}))
            _connected(venue)
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("ch") != "trade" or msg.get("symbol") not in (None, "BTCUSDT"):
                    continue
                for t in (msg.get("data") or []):
                    record_trade(venue, t.get("s"), t.get("p"), t.get("v"), t.get("t") or msg.get("ts"))
    await _retry(venue, run)


async def whitebit():
    venue = "whitebit"
    async def run():
        async with websockets.connect("wss://wss.whitebit.com/ws",
                                      ping_interval=None, open_timeout=10) as ws:
            await ws.send(json.dumps({"id": 1, "method": "trades_subscribe", "params": ["BTC_PERP"]}))
            _connected(venue)
            async def keepalive():
                while True:
                    await asyncio.sleep(50)
                    await ws.send(json.dumps({"id": 0, "method": "ping", "params": []}))
            ping_task = asyncio.create_task(keepalive())
            try:
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("method") != "trades_update":
                        continue
                    params = msg.get("params") or []
                    for t in (params[1] if len(params) > 1 and isinstance(params[1], list) else []):
                        record_trade(venue, t.get("type"), t.get("price"), t.get("amount"), t.get("time"))
            finally:
                ping_task.cancel()
                await asyncio.gather(ping_task, return_exceptions=True)
    await _retry(venue, run)



async def binance_liquidations():
    """Separate Binance USD-M forced-order events; never mix them into trade flow."""
    venue = "binance_futures_liquidations"
    async def run():
        async with websockets.connect("wss://fstream.binance.com/market/ws/btcusdt@forceOrder",
                                      ping_interval=20, ping_timeout=20, open_timeout=10) as ws:
            LIQUIDATION_STATUS.update({"status": "CONNECTED", "error": None})
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("e") != "forceOrder":
                    continue
                order = msg.get("o") or {}
                event_id = str(order.get("i") or (str(order.get("s")) + ":" + str(order.get("T"))))
                if event_id in LIQUIDATION_SEEN_SET:
                    continue
                if len(LIQUIDATION_SEEN) == LIQUIDATION_SEEN.maxlen:
                    LIQUIDATION_SEEN_SET.discard(LIQUIDATION_SEEN.popleft())
                LIQUIDATION_SEEN.append(event_id)
                LIQUIDATION_SEEN_SET.add(event_id)
                side = "buy" if str(order.get("S", "")).upper() == "BUY" else "sell" if str(order.get("S", "")).upper() == "SELL" else None
                price = order.get("ap") or order.get("p")
                qty = order.get("z") or order.get("q")
                try:
                    notional = float(price) * float(qty)
                except (TypeError, ValueError):
                    continue
                stamp = _ts(order.get("T") or msg.get("E"))
                if side and stamp and isfinite(notional) and notional > 0:
                    LIQUIDATIONS.append({"venue": "binance_futures", "side": side,
                        "price": float(price), "size": float(qty), "usd": notional, "time": stamp})
                    LIQUIDATION_STATUS.update({"status": "LIVE", "last_event": time.time(),
                        "events": LIQUIDATION_STATUS["events"] + 1, "error": None})
    while True:
        try:
            await run()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LIQUIDATION_STATUS.update({"status": "RETRYING", "error": str(exc)[:180]})
            await asyncio.sleep(3)


def build_state(now=None):
    now = time.time() if now is None else float(now)
    snapshot = tuple(TRADES)
    windows = {}
    for label, seconds in (("15s", 15), ("30s", 30), ("1m", 60), ("3m", 180), ("5m", 300), ("10m", 600), ("15m", 900)):
        rows = [t for t in snapshot if 0 <= now - t["time"] <= seconds]
        buy = sum(t["usd"] for t in rows if t["side"] == "buy")
        sell = sum(t["usd"] for t in rows if t["side"] == "sell")
        total = buy + sell
        active_venues = {t["venue"] for t in rows}
        first_seen = [STATUS[v].get("first_seen_at") for v in active_venues if STATUS[v].get("first_seen_at") is not None]
        coverage_seconds = min(seconds, max(0.0, now - max(first_seen))) if first_seen else 0.0
        windows[label] = {"available": bool(rows), "seconds": seconds,
            "coverage_ratio": round(coverage_seconds / max(1.0, float(seconds)), 3), "trades": len(rows),
            "buy_count": sum(t["side"] == "buy" for t in rows),
            "sell_count": sum(t["side"] == "sell" for t in rows),
            "buy_usd": round(buy, 2), "sell_usd": round(sell, 2),
            "total_usd": round(total, 2), "net_usd": round(buy - sell, 2),
            "buy_percent": round(buy / total * 100, 1) if total else None,
            "sell_percent": round(sell / total * 100, 1) if total else None}
    feeds = {}
    for venue, original in STATUS.items():
        item = dict(original)
        age = now - item["last_trade"] if item.get("last_trade") else None
        item["age_seconds"] = round(age, 1) if age is not None else None
        if age is None:
            item["status"] = "WAITING" if item["status"] == "CONNECTING" else item["status"]
        elif age > 30:
            item["status"] = "STALE"
        else:
            item["status"] = "LIVE"
        feeds[venue] = item
    tape = sorted((t for t in snapshot if 0 <= now - t["time"] <= 90),
                  key=lambda t: t["time"], reverse=True)[:60]
    liq_rows = [x for x in tuple(LIQUIDATIONS) if 0 <= now - x["time"] <= 60]
    liq_buy = sum(x["usd"] for x in liq_rows if x["side"] == "buy")
    liq_sell = sum(x["usd"] for x in liq_rows if x["side"] == "sell")
    liq_status = dict(LIQUIDATION_STATUS)
    liq_age = now - liq_status["last_event"] if liq_status.get("last_event") else None
    liq_status["age_seconds"] = round(liq_age, 1) if liq_age is not None else None
    if liq_age is None:
        liq_status["status"] = "WAITING" if liq_status["status"] == "CONNECTING" else liq_status["status"]
    elif liq_age > 60:
        liq_status["status"] = "STALE"
    return {"available": windows["1m"]["available"], "market_type": "PERPETUALS / FUTURES",
        "venues_total": len(VENUES), "venues_live": sum(f["status"] == "LIVE" for f in feeds.values()),
        "windows": windows, "feeds": feeds,
        "liquidations": {"available": bool(liq_rows), "feed": liq_status, "events_1m": len(liq_rows),
            "buy_usd_1m": round(liq_buy, 2), "sell_usd_1m": round(liq_sell, 2),
            "recent": [{"venue": x["venue"], "side": x["side"], "price": round(x["price"], 2),
                "notional_usd": round(x["usd"], 2), "age_seconds": round(max(0, now-x["time"]), 1)}
                for x in sorted(liq_rows, key=lambda x: x["time"], reverse=True)[:10]]},
        "recent_trades": [{"venue": t["venue"], "side": t["side"], "price": round(t["price"], 2),
            "size": round(t["size"], 8), "notional_usd": round(t["usd"], 2),
            "age_seconds": round(max(0, now-t["time"]), 1), "timestamp": t["time"],
            "market_type": "PERP"} for t in tape],
        "source": "Live public BTC perpetual/futures execution streams; separated from spot.",
        "method": "Aggressor-side normalized per venue. Inverse USD contracts use USD face value; linear contracts use price × BTC size. Venue semantics and live feed availability are exposed separately."}
