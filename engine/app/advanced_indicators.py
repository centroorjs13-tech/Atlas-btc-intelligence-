"""Supplemental chart indicators and price-action exhaustion diagnostics.

All outputs are evidence descriptors, not probabilities. Uses OHLCV only and
never assumes a still-forming candle is confirmed.
"""
from math import isfinite


def _num(value, default=0.0):
    try:
        result = float(value)
        return result if isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _ema(values, period):
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1 - alpha) * out[-1])
    return out


def _atr(rows, period=10):
    trs = []
    for i, row in enumerate(rows):
        high, low = _num(row.get("high")), _num(row.get("low"))
        prev = _num(rows[i - 1].get("close")) if i else _num(row.get("close"))
        trs.append(max(high - low, abs(high - prev), abs(low - prev)))
    if not trs:
        return []
    out = [sum(trs[:period]) / min(period, len(trs))]
    for value in trs[period:]:
        out.append((out[-1] * (period - 1) + value) / period)
    return [out[0]] * (len(trs) - len(out)) + out


def _supertrend(rows, period=10, multiplier=3.0):
    if len(rows) < period + 2:
        return {"direction": "WARMING", "score": 0.0, "value": None}
    atrs = _atr(rows, period)
    upper, lower = [], []
    direction = 1
    trend = None
    for i, row in enumerate(rows):
        mid = (_num(row.get("high")) + _num(row.get("low"))) / 2
        basic_upper = mid + multiplier * atrs[i]
        basic_lower = mid - multiplier * atrs[i]
        prev_close = _num(rows[i - 1].get("close")) if i else _num(row.get("close"))
        final_upper = basic_upper if i == 0 or basic_upper < upper[-1] or prev_close > upper[-1] else upper[-1]
        final_lower = basic_lower if i == 0 or basic_lower > lower[-1] or prev_close < lower[-1] else lower[-1]
        upper.append(final_upper)
        lower.append(final_lower)
        close = _num(row.get("close"))
        if i and trend is not None:
            if direction == 1 and close < final_lower:
                direction = -1
            elif direction == -1 and close > final_upper:
                direction = 1
        trend = final_lower if direction == 1 else final_upper
    return {"direction": "UP" if direction > 0 else "DOWN",
            "score": float(direction), "value": round(trend, 2) if trend is not None else None}


def _cci(rows, period=20):
    if len(rows) < period:
        return None
    typical = [(_num(x.get("high")) + _num(x.get("low")) + _num(x.get("close"))) / 3 for x in rows[-period:]]
    mean = sum(typical) / period
    deviation = sum(abs(x - mean) for x in typical) / period
    if deviation <= 1e-12:
        return 0.0
    return (typical[-1] - mean) / (0.015 * deviation)


def _obv(rows):
    if not rows:
        return {"value": 0.0, "slope": 0.0, "direction": "WARMING"}
    values = [0.0]
    for prev, cur in zip(rows, rows[1:]):
        change = _num(cur.get("close")) - _num(prev.get("close"))
        volume = _num(cur.get("volume"))
        values.append(values[-1] + (volume if change > 0 else -volume if change < 0 else 0))
    lookback = min(10, len(values) - 1)
    slope = (values[-1] - values[-1 - lookback]) / max(1, lookback) if lookback else 0.0
    scale = sum(_num(x.get("volume")) for x in rows[-lookback:]) / max(1, lookback) if lookback else 1.0
    normalized = max(-1.0, min(1.0, slope / max(scale, 1e-12)))
    return {"value": round(values[-1], 4), "slope": round(normalized, 3),
            "direction": "UP" if normalized > .08 else "DOWN" if normalized < -.08 else "FLAT"}


def _parabolic_sar(rows, step=0.02, maximum=0.2):
    if len(rows) < 3:
        return {"direction": "WARMING", "value": None, "score": 0.0}
    up = _num(rows[1].get("close")) >= _num(rows[0].get("close"))
    sar = _num(rows[0].get("low")) if up else _num(rows[0].get("high"))
    extreme = _num(rows[0].get("high")) if up else _num(rows[0].get("low"))
    af = step
    for i, row in enumerate(rows[1:], start=1):
        high, low = _num(row.get("high")), _num(row.get("low"))
        sar += af * (extreme - sar)
        if up:
            sar = min(sar, _num(rows[i-1].get("low")))
            if i > 1:
                sar = min(sar, _num(rows[i-2].get("low")))
            if low < sar:
                up, sar, extreme, af = False, extreme, low, step
            elif high > extreme:
                extreme, af = high, min(maximum, af + step)
        else:
            sar = max(sar, _num(rows[i-1].get("high")))
            if i > 1:
                sar = max(sar, _num(rows[i-2].get("high")))
            if high > sar:
                up, sar, extreme, af = True, extreme, high, step
            elif low < extreme:
                extreme, af = low, min(maximum, af + step)
    return {"direction": "UP" if up else "DOWN", "value": round(sar, 2),
            "score": 1.0 if up else -1.0}


def _fib(rows, lookback=80):
    sample = rows[-lookback:]
    if len(sample) < 10:
        return {"available": False, "levels": {}}
    high = max(_num(x.get("high")) for x in sample)
    low = min(_num(x.get("low")) for x in sample)
    span = high - low
    if span <= 0:
        return {"available": False, "levels": {}}
    # Retracement levels measured from the range high toward the range low.
    levels = {str(level): round(high - span * level, 2) for level in (.236, .382, .5, .618, .786)}
    close = _num(sample[-1].get("close"))
    nearest = min(levels.items(), key=lambda item: abs(close - item[1]))
    return {"available": True, "range_high": round(high, 2), "range_low": round(low, 2),
            "levels": levels, "nearest_ratio": nearest[0],
            "nearest_price": nearest[1], "distance": round(close - nearest[1], 2),
            "note": "Rolling-range retracements are context zones, not confirmed swing-anchored Fibonacci levels."}


def calculate_advanced(rows):
    """Calculate requested trend, momentum, volume and exhaustion diagnostics per timeframe."""
    if len(rows) < 30:
        return {"ready": False, "reason": "Need at least 30 OHLCV candles for supplemental diagnostics."}
    closes = [_num(x.get("close")) for x in rows]
    highs = [_num(x.get("high")) for x in rows]
    lows = [_num(x.get("low")) for x in rows]
    z_period = 20
    lag = (z_period - 1) // 2
    de_lagged = [closes[i] + (closes[i] - closes[max(0, i-lag)]) for i in range(len(closes))]
    zline = _ema(de_lagged, z_period)
    z_score = 1.0 if closes[-1] > zline[-1] else -1.0 if closes[-1] < zline[-1] else 0.0
    z_momentum = (zline[-1] - zline[-4]) / max(abs(closes[-1]) * .0001, 1e-9) if len(zline) >= 4 else 0.0
    cci = _cci(rows)
    obv = _obv(rows)
    supertrend = _supertrend(rows)
    psar = _parabolic_sar(rows)
    fib = _fib(rows)
    last = rows[-1]
    candle_range = max(highs[-1] - lows[-1], 1e-12)
    upper_wick = (highs[-1] - max(_num(last.get("open")), closes[-1])) / candle_range
    lower_wick = (min(_num(last.get("open")), closes[-1]) - lows[-1]) / candle_range
    sample = rows[-min(80, len(rows)):]
    range_high = max(_num(x.get("high")) for x in sample)
    range_low = min(_num(x.get("low")) for x in sample)
    range_pos = (closes[-1] - range_low) / max(range_high - range_low, 1e-12)
    recent_momentum = closes[-1] - closes[-4]
    prior_momentum = closes[-4] - closes[-7]
    momentum_fading_up = recent_momentum > 0 and prior_momentum > 0 and recent_momentum < prior_momentum * .65
    momentum_fading_down = recent_momentum < 0 and prior_momentum < 0 and abs(recent_momentum) < abs(prior_momentum) * .65
    # Exhaustion requires multiple independent clues; an overbought oscillator alone is not enough.
    up_clues = [
        range_pos >= .82,
        momentum_fading_up,
        upper_wick >= .32,
        (cci is not None and cci > 100),
        obv["slope"] <= 0,
        supertrend["direction"] == "DOWN",
        psar["direction"] == "DOWN",
    ]
    down_clues = [
        range_pos <= .18,
        momentum_fading_down,
        lower_wick >= .32,
        (cci is not None and cci < -100),
        obv["slope"] >= 0,
        supertrend["direction"] == "UP",
        psar["direction"] == "UP",
    ]
    up_count, down_count = sum(up_clues), sum(down_clues)
    up_exhaustion = round(100 * up_count / len(up_clues))
    down_exhaustion = round(100 * down_count / len(down_clues))
    exhaustion_score = max(-1.0, min(1.0, (down_exhaustion - up_exhaustion) / 100))
    status = "UPSIDE EXHAUSTION" if up_exhaustion >= 43 and up_exhaustion > down_exhaustion else "DOWNSIDE EXHAUSTION" if down_exhaustion >= 43 and down_exhaustion > up_exhaustion else "NO STRONG EXHAUSTION"
    return {
        "ready": True,
        "supertrend": supertrend,
        "zlema": {"value": round(zline[-1], 2), "direction": "UP" if z_score > 0 else "DOWN" if z_score < 0 else "FLAT", "score": z_score, "momentum": round(z_momentum, 4)},
        "cci": round(cci, 2) if cci is not None else None,
        "obv": obv,
        "bollinger": {"upper": None, "middle": None, "lower": None, "note": "Uses Bollinger values from the primary chart indicator calculation."},
        "parabolic_sar": psar,
        "fibonacci": fib,
        "exhaustion": {"status": status, "upside_risk": up_exhaustion, "downside_risk": down_exhaustion,
                       "score": round(exhaustion_score, 3), "upside_clues": up_count, "downside_clues": down_count,
                       "range_position": round(range_pos, 3), "upper_wick_ratio": round(upper_wick, 3),
                       "lower_wick_ratio": round(lower_wick, 3),
                       "momentum_fading_up": momentum_fading_up, "momentum_fading_down": momentum_fading_down,
                       "note": "Exhaustion is a multi-clue warning, not a reversal call; a strong trend can remain extended."}
    }
