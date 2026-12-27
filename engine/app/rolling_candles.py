"""Rolling candle-sequence analysis.

Uses the last 15 *completed* candles per timeframe. The live, still-forming
candle is deliberately excluded so one large wick/body cannot rewrite history.
"""
from math import isfinite


def _f(row, key):
    try:
        value = float(row.get(key, 0) or 0)
        return value if isfinite(value) else 0.0
    except (TypeError, ValueError):
        return 0.0


def analyze_rolling_candles(rows, window=15):
    bars = list(rows or [])[-window:]
    count = len(bars)
    if count < 5:
        return {
            "ready": False, "status": "WARMING", "count": count,
            "required": 5, "score": 0.0, "direction": "WAIT",
            "detail": f"Need 5 completed candles; have {count}.",
        }

    # Recency matters, but every candle contributes. This is intentionally
    # smoother than a last-candle trigger.
    weighted_pressure = 0.0
    weight_total = 0.0
    directions = []
    ranges = []
    closes = []
    for index, bar in enumerate(bars):
        op, hi, lo, close = (_f(bar, k) for k in ("open", "high", "low", "close"))
        span = max(hi - lo, abs(close) * 1e-9, 1e-9)
        body_pressure = max(-1.0, min(1.0, (close - op) / span))
        close_location = max(-1.0, min(1.0, ((close - lo) / span) * 2.0 - 1.0))
        pressure = 0.75 * body_pressure + 0.25 * close_location
        weight = 0.75 + 0.65 * ((index + 1) / count)
        weighted_pressure += pressure * weight
        weight_total += weight
        directions.append(1 if close > op else -1 if close < op else 0)
        ranges.append(span)
        closes.append(close)

    sequence_score = weighted_pressure / max(weight_total, 1e-9)
    split = max(2, count // 2)
    older_move = closes[split - 1] - closes[0]
    recent_move = closes[-1] - closes[split - 1]
    scale = max(sum(ranges) / len(ranges), abs(closes[-1]) * 0.00001, 1e-9)
    momentum_score = max(-1.0, min(1.0, (0.55 * older_move + recent_move) / (scale * max(2, count / 3))))

    bullish = sum(1 for value in directions if value > 0)
    bearish = sum(1 for value in directions if value < 0)
    up_streak = 0
    down_streak = 0
    for value in reversed(directions):
        if value > 0 and down_streak == 0:
            up_streak += 1
        elif value < 0 and up_streak == 0:
            down_streak += 1
        else:
            break

    highs = [_f(x, "high") for x in bars]
    lows = [_f(x, "low") for x in bars]
    rising_highs = sum(1 for a, b in zip(highs[-5:-1], highs[-4:]) if b > a)
    rising_lows = sum(1 for a, b in zip(lows[-5:-1], lows[-4:]) if b > a)
    falling_highs = sum(1 for a, b in zip(highs[-5:-1], highs[-4:]) if b < a)
    falling_lows = sum(1 for a, b in zip(lows[-5:-1], lows[-4:]) if b < a)
    structure_score = max(-1.0, min(1.0, ((rising_highs + rising_lows) - (falling_highs + falling_lows)) / 8.0))

    score = max(-1.0, min(1.0, 0.55 * sequence_score + 0.25 * momentum_score + 0.20 * structure_score))
    direction = "UP" if score >= 0.12 else "DOWN" if score <= -0.12 else "MIXED"
    latest_opposes = bool((score > 0.18 and directions[-1] < 0) or (score < -0.18 and directions[-1] > 0))
    follow_through = "BUYERS" if up_streak >= 2 else "SELLERS" if down_streak >= 2 else "MIXED"
    return {
        "ready": True, "status": "LIVE", "count": count, "required": 5,
        "score": round(score, 3), "direction": direction,
        "bullish_candles": bullish, "bearish_candles": bearish,
        "up_streak": up_streak, "down_streak": down_streak,
        "momentum_score": round(momentum_score, 3),
        "structure_score": round(structure_score, 3),
        "latest_candle_opposes_sequence": latest_opposes,
        "follow_through": follow_through,
        "detail": f"Last {count} completed candles: {bullish} bullish / {bearish} bearish; {follow_through.lower()} follow-through. "
                  + ("Latest candle opposes the broader sequence; treated as a warning, not an instant flip." if latest_opposes else "Sequence and momentum are evaluated together."),
    }
