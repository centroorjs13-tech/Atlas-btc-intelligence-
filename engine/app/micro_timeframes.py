"""15s/30s live BTC micro-candles used as advisory entry-timing context only."""
from collections import deque
from math import isfinite

MICRO_BARS = {"15s": deque(maxlen=240), "30s": deque(maxlen=180)}


def update_micro_candles(price, timestamp, size=0.0):
    """Build true time-bucketed candles from live Coinbase BTC-USD ticks."""
    try:
        price = float(price)
        timestamp = float(timestamp)
        size = max(0.0, float(size or 0.0))
        if not isfinite(price) or price <= 0 or not isfinite(timestamp):
            return
    except (TypeError, ValueError):
        return
    for timeframe, seconds in (("15s", 15), ("30s", 30)):
        bucket = int(timestamp // seconds) * seconds
        bars = MICRO_BARS[timeframe]
        if not bars or int(bars[-1]["time"]) != bucket:
            previous_close = bars[-1]["close"] if bars else price
            bars.append({"time": bucket, "open": previous_close, "high": price,
                         "low": price, "close": price, "volume": size, "ticks": 1})
        else:
            candle = bars[-1]
            candle["high"] = max(candle["high"], price)
            candle["low"] = min(candle["low"], price)
            candle["close"] = price
            candle["volume"] += size
            candle["ticks"] += 1


def build_micro_timeframe_intelligence(now):
    result = {"available": False, "role": "ADVISORY ONLY",
              "policy": "15s warns; 30s checks persistence; they cannot flip settlement or override the 1m authority.",
              "timeframes": {}}
    directions = []
    for timeframe, seconds in (("15s", 15), ("30s", 30)):
        bars = list(MICRO_BARS[timeframe])
        completed = [b for b in bars if int(b["time"]) + seconds <= now]
        latest = completed[-1] if completed else None
        previous = completed[-5:-1]
        age = round(max(0.0, now - (int(latest["time"]) + seconds)), 1) if latest else None
        ready = len(completed) >= 4 and age is not None and age <= seconds * 2
        score = 0.0
        if ready:
            base = float(completed[-4]["close"])
            last = float(completed[-1]["close"])
            returns = (last - base) / base if base else 0.0
            candle_body = (float(latest["close"]) - float(latest["open"])) / float(latest["open"])
            score = max(-1.0, min(1.0, returns * 900 + candle_body * 250))
            direction = "UP" if score >= 0.12 else "DOWN" if score <= -0.12 else "NEUTRAL"
            directions.append(direction)
        else:
            direction = "WARMING"
        result["timeframes"][timeframe] = {
            "available": ready, "direction": direction,
            "score": round(score, 3) if ready else None,
            "completed_candles": len(completed), "required_candles": 4,
            "last_candle_age_seconds": age,
            "source": "Live Coinbase BTC-USD ticker and trade ticks",
            "note": "Microstructure-sensitive; advisory only."}
    result["available"] = any(v["available"] for v in result["timeframes"].values())
    if all(result["timeframes"][tf]["available"] for tf in ("15s", "30s")):
        a = result["timeframes"]["15s"]["direction"]
        b = result["timeframes"]["30s"]["direction"]
        result["alignment"] = "ALIGNED" if a == b and a in ("UP", "DOWN") else "CONFLICTING" if a != b else "NO CLEAR DIRECTION"
        result["warning"] = (f"{a} micro-pressure is persisting across 15s and 30s." if result["alignment"] == "ALIGNED"
                             else "15s and 30s micro-readings disagree or lack directional strength.")
    else:
        result["alignment"] = "WARMING"
        result["warning"] = "Collecting fresh completed 15s and 30s candles."
    return result
