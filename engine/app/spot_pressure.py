"""Cross-exchange BTC spot aggressor flow. No Kalshi contracts or perpetual futures."""
import asyncio
import json
import gzip
import time
from collections import deque
from datetime import datetime
from math import isfinite
from threading import RLock

import websockets

TRADES = deque(maxlen=50000)
TRADES_LOCK = RLock()


def _trade_snapshot():
    """Copy the live feed deque under lock before background calculations iterate it."""
    with TRADES_LOCK:
        return tuple(TRADES)
VENUES = ("coinbase", "binance", "kraken", "okx", "bybit", "bitstamp", "gemini", "gateio", "bitfinex", "bitget", "mexc", "poloniex", "bitmart", "kucoin", "htx")
STATUS = {name: {"status": "CONNECTING", "last_trade": None, "first_seen_at": None, "trades": 0, "error": None} for name in VENUES}


def _timestamp(value):
    # Missing exchange timestamps may use local receive time. A malformed or
    # non-finite timestamp must be rejected, never promoted into a fresh print.
    if value is None:
        return time.time()
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            stamp = float(value)
            if not isfinite(stamp) or stamp <= 0:
                return None
        else:
            raw = str(value).strip()
            # OKX and Gate.io send Unix milliseconds as numeric strings.
            # Parse those numerically instead of treating them as ISO dates.
            try:
                stamp = float(raw)
            except ValueError:
                stamp = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            if not isfinite(stamp) or stamp <= 0:
                return None
        stamp = stamp / 1_000_000 if stamp > 100_000_000_000_000 else (
            stamp / 1000 if stamp > 10_000_000_000 else stamp)
        return stamp if stamp > 0 and stamp < float("inf") else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def record_trade(venue, side, price, size, timestamp=None):
    """Record a normalized taker/aggressor side: buy means buyer crossed the spread."""
    venue = str(venue).lower()
    side = str(side).lower()
    try:
        price, size = float(price), float(size)
    except (TypeError, ValueError):
        return
    if (venue not in STATUS or side not in ("buy", "sell")
            or not isfinite(price) or not isfinite(size) or price <= 0 or size <= 0):
        return
    stamp = _timestamp(timestamp)
    if stamp is None:
        return
    with TRADES_LOCK:
        TRADES.append({"venue": venue, "side": side, "price": price, "size": size,
                       "usd": price * size, "time": stamp})
    STATUS[venue].update({"status": "LIVE", "last_trade": time.time(),
                          "first_seen_at": STATUS[venue].get("first_seen_at") or stamp,
                          "trades": STATUS[venue]["trades"] + 1, "error": None})


def _connected(venue):
    STATUS[venue].update({"status": "CONNECTED", "first_seen_at": STATUS[venue].get("first_seen_at") or time.time(), "error": None})


def _failed(venue, exc):
    STATUS[venue].update({"status": "RETRYING", "error": str(exc)[:180]})


def _venue_window(selected, venue):
    buy = sum(x["usd"] for x in selected if x["side"] == "buy")
    sell = sum(x["usd"] for x in selected if x["side"] == "sell")
    total = buy + sell
    first_trade = min(selected, key=lambda x: x["time"]) if selected else None
    last_trade = max(selected, key=lambda x: x["time"]) if selected else None
    first_price = first_trade["price"] if first_trade else None
    last_price = last_trade["price"] if last_trade else None
    price_change_bps = ((last_price / first_price) - 1) * 10000 if first_price and last_price else None
    buy_count = sum(1 for x in selected if x["side"] == "buy")
    sell_count = sum(1 for x in selected if x["side"] == "sell")
    return {"trades": len(selected), "buy_count": buy_count, "sell_count": sell_count,
            "buy_usd": round(buy, 2), "sell_usd": round(sell, 2),
            "total_usd": round(total, 2),
            "buy_percent": round(buy / total * 100, 1) if total else None,
            "sell_percent": round(sell / total * 100, 1) if total else None,
            "delta": (buy - sell) / total if total else None,
            "price_change_bps": round(price_change_bps, 2) if price_change_bps is not None else None}


def _window(now, seconds, min_time=None, trades=None):
    source = trades if trades is not None else _trade_snapshot()
    rows = [x for x in source if 0 <= now - x["time"] <= seconds
            and (min_time is None or x["time"] >= min_time)]
    grouped = {venue: [] for venue in VENUES}
    for trade in rows:
        grouped[trade["venue"]].append(trade)
    venues = {venue: _venue_window(grouped[venue], venue) for venue in VENUES}
    # Every valid execution contributes to notional and print counts. A two-print
    # minimum is reserved for venue-direction consensus, never for volume totals.
    active = [(venue, data) for venue, data in venues.items() if data["trades"] >= 1]
    buy_usd = sum(data["buy_usd"] for _, data in active)
    sell_usd = sum(data["sell_usd"] for _, data in active)
    buy_count = sum(data["buy_count"] for _, data in active)
    sell_count = sum(data["sell_count"] for _, data in active)
    raw_total = buy_usd + sell_usd
    # Primary delta and displayed percentages share the exact same USD-notional denominator.
    delta = (buy_usd - sell_usd) / raw_total if raw_total else None
    raw_buy_percent = buy_usd / raw_total * 100 if raw_total else None
    # Coverage reflects collector history, not merely the presence of two prints.
    active_first_seen = [STATUS[venue].get("first_seen_at") for venue, _ in active
                         if STATUS[venue].get("first_seen_at") is not None]
    coverage_seconds = min(seconds, max(0.0, now - max(active_first_seen))) if active_first_seen else 0.0
    coverage_ratio = min(1.0, coverage_seconds / max(1.0, float(seconds)))
    coverage_factor = .35 + .65 * coverage_ratio
    adjusted_delta = delta * coverage_factor if delta is not None else None
    return {"available": delta is not None, "seconds": seconds,
            "coverage_seconds": round(coverage_seconds, 1), "coverage_ratio": round(coverage_ratio, 3),
            "coverage_status": "COMPLETE" if coverage_ratio >= .80 else "PARTIAL",
            "delta": round(adjusted_delta, 4) if adjusted_delta is not None else None,
            "raw_delta": round(delta, 4) if delta is not None else None,
            "buy_percent": round(raw_buy_percent, 1) if raw_buy_percent is not None else None,
            "sell_percent": round(100 - raw_buy_percent, 1) if raw_buy_percent is not None else None,
            "buy_usd": round(buy_usd, 2), "sell_usd": round(sell_usd, 2),
            "buy_count": buy_count, "sell_count": sell_count,
            "total_usd": round(buy_usd + sell_usd, 2), "net_usd": round(buy_usd - sell_usd, 2),
            "trades": buy_count + sell_count,
            "venues_live": len(active), "venues": venues,
            "price_change_bps": round(sum(data["price_change_bps"] * data["total_usd"] for _, data in active if data["price_change_bps"] is not None and data["total_usd"] > 0) / sum(data["total_usd"] for _, data in active if data["price_change_bps"] is not None and data["total_usd"] > 0), 2) if any(data["price_change_bps"] is not None and data["total_usd"] > 0 for _, data in active) else None}


def _combine_windows(windows, weights):
    usable = [(name, windows[name]) for name in weights
              if name in windows and windows[name]["available"] and windows[name]["delta"] is not None]
    denom = sum(weights[name] for name, _ in usable)
    if not denom:
        return {"available": False, "delta": None, "buy_percent": None, "sell_percent": None,
                "buy_usd": 0, "sell_usd": 0, "buy_count": 0, "sell_count": 0,
                "net_usd": 0, "trades": 0, "venues_live": 0,
                "windows": list(weights), "price_change_bps": None}
    # Time windows overlap; weighted averages avoid counting the same trade as unique volume.
    buy_usd = sum(data["buy_usd"] * weights[name] for name, data in usable) / denom
    sell_usd = sum(data["sell_usd"] * weights[name] for name, data in usable) / denom
    total_usd = buy_usd + sell_usd
    raw_delta = (buy_usd - sell_usd) / total_usd if total_usd else 0.0
    buy_percent = buy_usd / total_usd * 100 if total_usd else None
    coverage_ratio = sum(data.get("coverage_ratio", 0.0) * weights[name] for name, data in usable) / denom
    # Incomplete windows remain visible, but their directional influence is
    # pulled toward neutral until the collector has observed the horizon.
    coverage_factor = .35 + .65 * coverage_ratio
    delta = raw_delta * coverage_factor
    return {"available": True, "delta": round(delta, 4),
            "raw_delta": round(raw_delta, 4), "coverage_ratio": round(coverage_ratio, 3),
            "coverage_status": "COMPLETE" if coverage_ratio >= .80 else "PARTIAL",
            "buy_percent": round(buy_percent, 1) if buy_percent is not None else None,
            "sell_percent": round(100 - buy_percent, 1) if buy_percent is not None else None,
            "buy_usd": round(buy_usd, 2), "sell_usd": round(sell_usd, 2),
            "net_usd": round(buy_usd - sell_usd, 2),
            "trades": max((data["trades"] for _, data in usable), default=0),
            "venues_live": max((data["venues_live"] for _, data in usable), default=0),
            "windows": list(weights),
            "price_change_bps": round(sum(data["price_change_bps"] * weights[name]
                for name, data in usable if data["price_change_bps"] is not None) /
                sum(weights[name] for name, data in usable if data["price_change_bps"] is not None), 2)
                if any(data["price_change_bps"] is not None for _, data in usable) else None}


def build_state(now=None, round_start_ts=None):
    now = time.time() if now is None else float(now)
    # A single immutable view keeps all windows and large-print diagnostics on
    # the same feed snapshot while websocket tasks continue appending trades.
    trades_snapshot = _trade_snapshot()
    windows = {label: _window(now, seconds, round_start_ts if seconds <= 60 else None,
                              trades_snapshot) for label, seconds in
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
    raw_delta = (buy_usd - sell_usd) / total_usd if total_usd else None
    group_coverage = (sum(groups[name].get("coverage_ratio", 0.0) * group_weights[name]
                          for name, _ in usable_groups) / denom) if denom else 0.0
    coverage_factor = .35 + .65 * group_coverage
    delta = raw_delta * coverage_factor if raw_delta is not None else None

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
    recent_five_min = [trade for trade in trades_snapshot if 0 <= now - trade["time"] <= 300]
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
    # Compact live tape: recent unique executions, sorted newest first.
    # Prints remain descriptive; they are already included in the rolling notional totals.
    recent_tape = sorted(
        (trade for trade in trades_snapshot if 0 <= now - trade["time"] <= 90),
        key=lambda trade: trade["time"], reverse=True
    )[:50]
    recent_tape = [{
        "venue": trade["venue"], "side": trade["side"],
        "price": round(trade["price"], 2), "size": round(trade["size"], 8),
        "notional_usd": round(trade["usd"], 2),
        "age_seconds": round(max(0.0, now - trade["time"]), 1),
        "timestamp": trade["time"],
    } for trade in recent_tape]

    acceleration = "WAITING"
    acceleration_gap = None
    if immediate is not None and short_term is not None:
        acceleration_gap = immediate - short_term
        acceleration = "BUYING ACCELERATING" if acceleration_gap >= 0.15 else "SELLING ACCELERATING" if acceleration_gap <= -0.15 else "PRESSURE STABLE"

    # Exchange agreement is a quality check, not another independent directional vote.
    one_minute_venues = windows["1m"].get("venues", {})
    venue_deltas = [item["delta"] for item in one_minute_venues.values()
                    if item.get("trades", 0) >= 2 and item.get("delta") is not None]
    bullish_venues = sum(1 for value in venue_deltas if value >= 0.08)
    bearish_venues = sum(1 for value in venue_deltas if value <= -0.08)
    neutral_venues = max(0, len(venue_deltas) - bullish_venues - bearish_venues)
    venue_disagreement = bullish_venues > 0 and bearish_venues > 0
    venue_consensus = {
        "available": bool(venue_deltas), "active": len(venue_deltas),
        "bullish": bullish_venues, "bearish": bearish_venues, "neutral": neutral_venues,
        "disagreement": venue_disagreement,
        "label": "EXCHANGES SPLIT" if venue_disagreement else
                 "BUYERS LEAD ACROSS VENUES" if bullish_venues > bearish_venues else
                 "SELLERS LEAD ACROSS VENUES" if bearish_venues > bullish_venues else
                 "NO CLEAR VENUE LEADER" if venue_deltas else "WAITING",
    }

    # Price response is deliberately a watch label, not proof of absorption.
    flow_price_read = "WAITING"
    if immediate is not None and reaction is not None:
        if immediate >= 0.15:
            flow_price_read = ("BUYERS ABSORBED / PRICE NOT FOLLOWING" if reaction <= -0.75
                               else "BUYERS LIFTING PRICE" if reaction >= 0.75
                               else "BUYERS LEAD · PRICE FLAT")
        elif immediate <= -0.15:
            flow_price_read = ("SELLERS ABSORBED / PRICE NOT FOLLOWING" if reaction >= 0.75
                               else "SELLERS PRESSING PRICE LOWER" if reaction <= -0.75
                               else "SELLERS LEAD · PRICE FLAT")
        else:
            flow_price_read = "MIXED FLOW / PRICE RESPONSE"

    return {"available": delta is not None, "side": side,
            "delta": round(delta, 4) if delta is not None else None,
            "buy_percent": windows["1m"].get("buy_percent"),
            "sell_percent": windows["1m"].get("sell_percent"),
            "composite_buy_percent": round(buy_usd / total_usd * 100, 1) if total_usd else None,
            "composite_sell_percent": round(sell_usd / total_usd * 100, 1) if total_usd else None,
            "buy_count": windows["1m"].get("buy_count", 0),
            "sell_count": windows["1m"].get("sell_count", 0),
            # Percentages / delta are the weighted multi-window pressure blend.
            # Dollar notional and trade count are actual, unique rolling 1m prints.
            "buy_usd": round(windows["1m"]["buy_usd"], 2) if windows["1m"].get("available") else 0,
            "sell_usd": round(windows["1m"]["sell_usd"], 2) if windows["1m"].get("available") else 0,
            "total_usd": round(windows["1m"]["total_usd"], 2) if windows["1m"].get("available") else 0,
            "weighted_buy_usd": round(buy_usd, 2), "weighted_sell_usd": round(sell_usd, 2),
            "weighted_total_usd": round(total_usd, 2),
            "score": round(max(-1, min(1, delta * 2.5)) * (0.55 + 0.45 * min(1.0, live_count / 3.0)), 3) if delta is not None else None,
            "coverage_ratio": round(group_coverage, 3),
            "coverage_status": "COMPLETE" if group_coverage >= .80 else "PARTIAL",
            "windows": windows, "groups": groups, "seller_takeover": seller_takeover,
            "buyer_takeover": buyer_takeover, "acceleration": acceleration,
            "acceleration_gap": round(acceleration_gap, 4) if acceleration_gap is not None else None,
            "flow_price_read": flow_price_read, "venue_consensus": venue_consensus,
            "net_usd": round(windows["1m"].get("net_usd", 0), 2),
            "large_trades": large_trade_summary,
            "recent_trades": recent_tape,
            "price_reaction_1m_bps": windows["1m"].get("price_change_bps"),
            "price_reaction_3m_bps": windows["3m"].get("price_change_bps"),
            "price_reaction_immediate_bps": reaction,
            "venues_live": live_count, "venues_total": len(VENUES),
            "trades": windows["1m"]["trades"] if windows["1m"].get("available") else 0,
            "feeds": {name: item for name, item in live},
            "source": "BTC spot taker trades only · Coinbase, Binance.US, Kraken, OKX, Bybit, Bitstamp, Gemini, Gate.io, Bitfinex, Bitget, MEXC, Poloniex, BitMart, KuCoin, HTX",
            "method": "Top-level buy/sell percentages, dollar notional and print counts all use the same unique rolling 1m spot executions. Group percentages are weighted pressure blends across overlapping windows: Immediate (15s/30s/1m), Short-term (3m/5m), and Longer-term (10m/15m). Per-venue counts show observed taker-side prints. No Kalshi contracts or perpetual futures.",
            "updated": now}

async def _text_ping(ws, interval=20):
    """Some public exchange sockets require application-level text pings."""
    while True:
        await asyncio.sleep(interval)
        await ws.send("ping")


async def kucoin_spot():
    venue = "kucoin"
    while True:
        try:
            async with websockets.connect("wss://x-push-spot.kucoin.com",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({
                    "id": str(int(time.time() * 1000)), "action": "SUBSCRIBE",
                    "channel": "trade", "tradeType": "SPOT", "symbol": "BTC-USDT"
                }))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("T") != "trade.SPOT":
                        continue
                    trade = msg.get("d") or {}
                    stamp = trade.get("M") or trade.get("E")
                    # KuCoin's matching timestamp is nanoseconds; normalize to seconds.
                    stamp = float(stamp) / 1_000_000_000 if stamp is not None else None
                    record_trade(venue, trade.get("S"), trade.get("p"),
                                 trade.get("q"), stamp)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def htx_spot():
    venue = "htx"
    while True:
        try:
            async with websockets.connect("wss://api.huobi.pro/ws",
                                          ping_interval=None, open_timeout=10) as ws:
                await ws.send(json.dumps({"sub": "market.btcusdt.trade.detail",
                                          "id": str(int(time.time() * 1000))}))
                _connected(venue)
                async for raw in ws:
                    if isinstance(raw, bytes):
                        msg = json.loads(gzip.decompress(raw))
                    else:
                        msg = json.loads(raw)
                    if msg.get("ping") is not None:
                        await ws.send(json.dumps({"pong": msg["ping"]}))
                        continue
                    if msg.get("ch") != "market.btcusdt.trade.detail":
                        continue
                    for trade in (msg.get("tick") or {}).get("data", []):
                        record_trade(venue, trade.get("direction"), trade.get("price"),
                                     trade.get("amount"), trade.get("ts"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def bitget_spot():
    venue = "bitget"
    while True:
        ping_task = None
        try:
            async with websockets.connect("wss://ws.bitget.com/v2/ws/public",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": [
                    {"instType": "SPOT", "channel": "trade", "instId": "BTCUSDT"}
                ]}))
                _connected(venue)
                ping_task = asyncio.create_task(_text_ping(ws, 25))
                async for raw in ws:
                    if raw == "pong":
                        continue
                    msg = json.loads(raw)
                    if msg.get("arg", {}).get("channel") != "trade":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, trade.get("side"), trade.get("price"),
                                     trade.get("size"), trade.get("ts"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)
        finally:
            if ping_task:
                ping_task.cancel()
                await asyncio.gather(ping_task, return_exceptions=True)


def _protobuf_fields(payload):
    """Yield (field_number, wire_type, value) from a protobuf message."""
    pos = 0
    size = len(payload)
    while pos < size:
        tag = 0
        shift = 0
        while True:
            if pos >= size or shift > 63:
                raise ValueError("invalid protobuf varint tag")
            byte = payload[pos]
            pos += 1
            tag |= (byte & 0x7f) << shift
            if byte < 0x80:
                break
            shift += 7
        field, wire = tag >> 3, tag & 7
        if not field:
            raise ValueError("invalid protobuf field number")
        if wire == 0:
            value = 0
            shift = 0
            while True:
                if pos >= size or shift > 63:
                    raise ValueError("invalid protobuf varint value")
                byte = payload[pos]
                pos += 1
                value |= (byte & 0x7f) << shift
                if byte < 0x80:
                    break
                shift += 7
        elif wire == 2:
            length = 0
            shift = 0
            while True:
                if pos >= size or shift > 63:
                    raise ValueError("invalid protobuf length")
                byte = payload[pos]
                pos += 1
                length |= (byte & 0x7f) << shift
                if byte < 0x80:
                    break
                shift += 7
            if length < 0 or pos + length > size:
                raise ValueError("protobuf length exceeds message")
            value = payload[pos:pos + length]
            pos += length
        elif wire == 1:
            if pos + 8 > size:
                raise ValueError("truncated protobuf fixed64")
            value = payload[pos:pos + 8]
            pos += 8
        elif wire == 5:
            if pos + 4 > size:
                raise ValueError("truncated protobuf fixed32")
            value = payload[pos:pos + 4]
            pos += 4
        else:
            raise ValueError("unsupported protobuf wire type")
        yield field, wire, value


def _decode_mexc_aggre_deals(payload):
    """Decode MEXC PushDataV3ApiWrapper.publicAggreDeals field 314."""
    decoded = []
    for field, wire, nested in _protobuf_fields(payload):
        if field != 314 or wire != 2:
            continue
        for item_field, item_wire, item in _protobuf_fields(nested):
            if item_field != 1 or item_wire != 2:
                continue
            trade = {"price": None, "quantity": None, "tradeType": None, "time": None}
            for trade_field, trade_wire, trade_value in _protobuf_fields(item):
                if trade_field in (1, 2) and trade_wire == 2:
                    trade[{1: "price", 2: "quantity"}[trade_field]] = trade_value.decode("utf-8")
                elif trade_field in (3, 4) and trade_wire == 0:
                    trade[{3: "tradeType", 4: "time"}[trade_field]] = trade_value
            if trade["price"] is not None and trade["quantity"] is not None and trade["tradeType"] is not None:
                decoded.append(trade)
    return decoded


async def _mexc_ping(ws):
    while True:
        await asyncio.sleep(20)
        await ws.send(json.dumps({"method": "PING"}))


async def mexc_spot():
    venue = "mexc"
    while True:
        ping_task = None
        try:
            async with websockets.connect("wss://wbs-api.mexc.com/ws",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"method": "SUBSCRIPTION", "params": [
                    "spot@public.aggre.deals.v3.api.pb@100ms@BTCUSDT"
                ]}))
                _connected(venue)
                ping_task = asyncio.create_task(_mexc_ping(ws))
                async for raw in ws:
                    if isinstance(raw, bytes):
                        deals = _decode_mexc_aggre_deals(raw)
                    else:
                        msg = json.loads(raw)
                        payload = msg.get("publicdeals") or msg.get("publicAggreDeals") or {}
                        deals = payload.get("dealsList") or payload.get("deals") or msg.get("dealsList") or []
                    for trade in deals:
                        trade_type = trade.get("tradeType", trade.get("tradetype"))
                        side = "buy" if str(trade_type) == "1" else "sell" if str(trade_type) == "2" else None
                        record_trade(venue, side, trade.get("price"),
                                     trade.get("quantity"), trade.get("time"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)
        finally:
            if ping_task:
                ping_task.cancel()
                await asyncio.gather(ping_task, return_exceptions=True)


async def poloniex_spot():
    venue = "poloniex"
    while True:
        ping_task = None
        try:
            async with websockets.connect("wss://ws.poloniex.com/ws/public",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"event": "subscribe", "channel": ["trades"],
                                          "symbols": ["BTC_USDT"]}))
                _connected(venue)
                ping_task = asyncio.create_task(_text_ping(ws, 25))
                async for raw in ws:
                    if raw == "pong":
                        continue
                    msg = json.loads(raw)
                    if msg.get("channel") != "trades":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, str(trade.get("takerSide", "")).lower(),
                                     trade.get("price"), trade.get("quantity"),
                                     trade.get("createTime") or trade.get("ts"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)
        finally:
            if ping_task:
                ping_task.cancel()
                await asyncio.gather(ping_task, return_exceptions=True)


async def bitmart_spot():
    venue = "bitmart"
    while True:
        try:
            async with websockets.connect(
                "wss://ws-manager-compress.bitmart.com/api?protocol=1.1",
                ping_interval=20, ping_timeout=20
            ) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": ["spot/trade:BTC_USDT"]}))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("table") != "spot/trade":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, trade.get("side"), trade.get("price"),
                                     trade.get("size"), trade.get("ms_t") or trade.get("s_t"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def gateio_spot():
    venue = "gateio"
    while True:
        try:
            async with websockets.connect("wss://api.gateio.ws/ws/v4/",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({
                    "time": int(time.time()), "channel": "spot.trades",
                    "event": "subscribe", "payload": ["BTC_USDT"]
                }))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("channel") != "spot.trades" or msg.get("event") != "update":
                        continue
                    trade = msg.get("result") or {}
                    stamp = trade.get("create_time_ms") or trade.get("create_time")
                    record_trade(venue, trade.get("side"), trade.get("price"),
                                 trade.get("amount"), stamp)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def bitfinex_spot():
    venue = "bitfinex"
    while True:
        try:
            async with websockets.connect("wss://api-pub.bitfinex.com/ws/2",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({
                    "event": "subscribe", "channel": "trades", "symbol": "tBTCUSD"
                }))
                channel_id = None
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if isinstance(msg, dict):
                        if msg.get("event") == "subscribed" and msg.get("channel") == "trades":
                            channel_id = msg.get("chanId")
                        continue
                    if not isinstance(msg, list) or len(msg) < 3:
                        continue
                    if channel_id is not None and msg[0] != channel_id:
                        continue
                    # Ignore the initial snapshot and "tu" updates: only "te"
                    # is a new live execution, preventing duplicate print counts.
                    if msg[1] != "te" or not isinstance(msg[2], list) or len(msg[2]) < 4:
                        continue
                    _, stamp, signed_size, price = msg[2][:4]
                    try:
                        signed_size = float(signed_size)
                    except (TypeError, ValueError):
                        continue
                    side = "buy" if signed_size > 0 else "sell" if signed_size < 0 else None
                    record_trade(venue, side, price, abs(signed_size), stamp)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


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
            # trades-all emits each execution separately; the public trades
            # channel can aggregate multiple fills from one taker order.
            async with websockets.connect("wss://ws.okx.com:8443/ws/v5/business",
                                          ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"op": "subscribe", "args": [
                    {"channel": "trades-all", "instId": "BTC-USDT"}
                ]}))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("arg", {}).get("channel") != "trades-all":
                        continue
                    for trade in msg.get("data", []):
                        record_trade(venue, trade.get("side"), trade.get("px"),
                                     trade.get("sz"), trade.get("ts"))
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


async def bitstamp_spot():
    venue = "bitstamp"
    while True:
        try:
            async with websockets.connect("wss://ws.bitstamp.net", ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"event": "bts:subscribe",
                                          "data": {"channel": "live_trades_btcusd"}}))
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("event") != "trade" or msg.get("channel") != "live_trades_btcusd":
                        continue
                    trade = msg.get("data", {})
                    trade_type = str(trade.get("type"))
                    side = "buy" if trade_type == "0" else "sell" if trade_type == "1" else None
                    stamp = trade.get("microtimestamp") or trade.get("timestamp")
                    if stamp is not None and str(stamp).isdigit() and len(str(stamp)) > 10:
                        stamp = float(stamp) / 1_000_000
                    record_trade(venue, side, trade.get("price"), trade.get("amount"), stamp)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)


async def gemini_spot():
    venue = "gemini"
    while True:
        try:
            async with websockets.connect(
                "wss://api.gemini.com/v1/marketdata/BTCUSD?heartbeat=true&top_of_book=true",
                ping_interval=20, ping_timeout=20
            ) as ws:
                _connected(venue)
                async for raw in ws:
                    msg = json.loads(raw)
                    for event in msg.get("events", []):
                        if event.get("type") != "trade":
                            continue
                        maker_side = str(event.get("makerSide", "")).lower()
                        side = "sell" if maker_side == "bid" else "buy" if maker_side == "ask" else None
                        stamp = msg.get("timestampms") or msg.get("timestamp")
                        record_trade(venue, side, event.get("price"), event.get("amount"), stamp)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _failed(venue, exc)
            await asyncio.sleep(3)
