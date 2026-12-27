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


def _rsi(values, period=14):
    if len(values) <= period:
        return 50.0
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gain = sum(max(x, 0.0) for x in changes[:period]) / period
    loss = sum(max(-x, 0.0) for x in changes[:period]) / period
    for change in changes[period:]:
        gain = (gain * (period - 1) + max(change, 0.0)) / period
        loss = (loss * (period - 1) + max(-change, 0.0)) / period
    if loss <= 1e-12:
        return 100.0 if gain > 1e-12 else 50.0
    return 100.0 - 100.0 / (1.0 + gain / loss)


def _stoch_rsi(closes, rsi_period=14, stoch_period=14):
    if len(closes) < rsi_period + stoch_period + 3:
        return {"available": False, "k": None, "d": None, "state": "WARMING"}
    values = [_rsi(closes[:i + 1], rsi_period)
              for i in range(rsi_period, len(closes))]
    raw = []
    for i in range(stoch_period - 1, len(values)):
        window = values[i - stoch_period + 1:i + 1]
        low, high = min(window), max(window)
        raw.append(50.0 if high - low <= 1e-12 else (values[i] - low) / (high - low) * 100.0)
    if len(raw) < 3:
        return {"available": False, "k": None, "d": None, "state": "WARMING"}
    k_values = [sum(raw[max(0, i - 2):i + 1]) / len(raw[max(0, i - 2):i + 1])
                for i in range(len(raw))]
    d_values = [sum(k_values[max(0, i - 2):i + 1]) / len(k_values[max(0, i - 2):i + 1])
                for i in range(len(k_values))]
    k, d = k_values[-1], d_values[-1]
    state = "OVERBOUGHT" if k >= 80 else "OVERSOLD" if k <= 20 else "MID-RANGE"
    return {"available": True, "k": round(k, 2), "d": round(d, 2),
            "state": state, "cross": "BULLISH" if k > d else "BEARISH" if k < d else "FLAT"}


def _keltner_and_squeeze(rows, period=20, multiplier=2.0):
    if len(rows) < period + 2:
        return {"available": False, "squeeze": None, "state": "WARMING"}
    closes = [_num(row.get("close")) for row in rows]
    middle = _ema(closes, period)[-1]
    atr_values = _atr(rows, period)
    atr = atr_values[-1] if atr_values else 0.0
    upper, lower = middle + multiplier * atr, middle - multiplier * atr
    sample = closes[-period:]
    mean = sum(sample) / period
    variance = sum((value - mean) ** 2 for value in sample) / period
    deviation = variance ** 0.5
    bb_upper, bb_lower = mean + 2 * deviation, mean - 2 * deviation
    bb_width = max(0.0, bb_upper - bb_lower)
    kc_width = max(0.0, upper - lower)
    squeeze = bb_upper < upper and bb_lower > lower
    return {
        "available": True, "upper": round(upper, 2), "middle": round(middle, 2),
        "lower": round(lower, 2), "atr": round(atr, 2),
        "bb_width_pct": round(bb_width / max(mean, 1e-12) * 100, 4),
        "keltner_width_pct": round(kc_width / max(middle, 1e-12) * 100, 4),
        "squeeze": squeeze, "state": "SQUEEZE ON" if squeeze else "SQUEEZE OFF",
        "note": "Bollinger Bands inside Keltner Channels indicates compression; release direction is not predicted by the squeeze alone.",
    }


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
    stoch_rsi = _stoch_rsi(closes)
    rsi_value = _rsi(closes)
    rsi_state = "OVERBOUGHT" if rsi_value >= 70 else "OVERSOLD" if rsi_value <= 30 else "NEUTRAL"
    # Williams %R uses the latest 14-bar high/low range.
    wr_high = max(highs[-14:])
    wr_low = min(lows[-14:])
    williams_r = -100.0 * (wr_high - closes[-1]) / max(wr_high - wr_low, 1e-12)
    williams_state = "OVERBOUGHT" if williams_r >= -20 else "OVERSOLD" if williams_r <= -80 else "NEUTRAL"
    # MACD condition and histogram change are descriptive, not a second directional vote.
    macd_fast, macd_slow = _ema(closes, 12), _ema(closes, 26)
    macd_line = [a - b for a, b in zip(macd_fast, macd_slow)]
    macd_signal = _ema(macd_line, 9)
    macd_hist = [a - b for a, b in zip(macd_line, macd_signal)]
    macd_cross = "BULLISH" if macd_hist[-1] > 0 >= macd_hist[-2] else "BEARISH" if macd_hist[-1] < 0 <= macd_hist[-2] else "NONE"
    macd_momentum = "ACCELERATING BULLISH" if macd_hist[-1] > 0 and macd_hist[-1] > macd_hist[-2] else "WEAKENING BULLISH" if macd_hist[-1] > 0 else "ACCELERATING BEARISH" if macd_hist[-1] < 0 and macd_hist[-1] < macd_hist[-2] else "WEAKENING BEARISH" if macd_hist[-1] < 0 else "FLAT"
    bb_mid = sum(closes[-20:]) / 20
    bb_sd = (sum((x - bb_mid) ** 2 for x in closes[-20:]) / 20) ** 0.5
    bb_upper, bb_lower = bb_mid + 2 * bb_sd, bb_mid - 2 * bb_sd
    bb_pct_b = (closes[-1] - bb_lower) / max(bb_upper - bb_lower, 1e-12)
    bb_location = "ABOVE UPPER BAND" if closes[-1] > bb_upper else "BELOW LOWER BAND" if closes[-1] < bb_lower else "UPPER HALF" if bb_pct_b >= .5 else "LOWER HALF"
    keltner = _keltner_and_squeeze(rows)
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
        "rsi": {"value": round(rsi_value, 2), "state": rsi_state,
                "thresholds": {"overbought": 70, "oversold": 30}},
        "williams_r": {"value": round(williams_r, 2), "state": williams_state,
                       "thresholds": {"overbought": -20, "oversold": -80}},
        "macd": {"line": round(macd_line[-1], 4), "signal": round(macd_signal[-1], 4),
                 "histogram": round(macd_hist[-1], 4), "previous_histogram": round(macd_hist[-2], 4),
                 "cross": macd_cross, "momentum": macd_momentum},
        "bollinger": {"upper": round(bb_upper, 2), "middle": round(bb_mid, 2),
                      "lower": round(bb_lower, 2), "percent_b": round(bb_pct_b, 3),
                      "location": bb_location},
        "cci": round(cci, 2) if cci is not None else None,
        "stochastic_rsi": stoch_rsi,
        "keltner": keltner,
        "squeeze": {"available": keltner.get("available", False),
                    "on": keltner.get("squeeze"), "state": keltner.get("state", "WARMING"),
                    "note": keltner.get("note")},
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
