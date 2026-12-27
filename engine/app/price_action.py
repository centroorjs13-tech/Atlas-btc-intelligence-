"""Resistance-aware chart reading, diagnostic only; never feeds settlement scoring."""
from math import isfinite


def _n(value, default=0.0):
    try:
        result = float(value)
        return result if isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _pivots(rows, side, left=2, right=2):
    key = "high" if side == "resistance" else "low"
    found = []
    for i in range(left, len(rows) - right):
        value = _n(rows[i].get(key))
        window = [_n(row.get(key)) for row in rows[i-left:i+right+1]]
        if side == "resistance" and value == max(window) and window.count(value) == 1:
            found.append((i, value))
        elif side == "support" and value == min(window) and window.count(value) == 1:
            found.append((i, value))
    return found


def _cluster_level(pivots, spot, tolerance, side):
    # Strictly classify overhead pivots as resistance and underfoot pivots as support.
    eligible = [(i, p) for i, p in pivots if
                (p > spot + tolerance if side == "resistance" else p < spot - tolerance)]
    if not eligible:
        return None
    clusters = []
    for index, price in eligible:
        match = next((c for c in clusters if abs(price - c["mean"]) <= tolerance), None)
        if match:
            match["values"].append(price)
            match["indices"].append(index)
            match["mean"] = sum(match["values"]) / len(match["values"])
        else:
            clusters.append({"mean": price, "values": [price], "indices": [index]})
    # Prefer repeated, recent levels; distance breaks ties without choosing a crossed level.
    chosen = max(clusters, key=lambda c: (
        len(c["values"]) * 2 + max(c["indices"]) / max(1, max(i for i, _ in eligible)),
        -abs(c["mean"] - spot)
    ))
    vals = chosen["values"]
    return {"price": round(chosen["mean"], 2), "touches": len(vals),
            "low": round(min(vals), 2), "high": round(max(vals), 2),
            "quality": "REPEATED" if len(vals) >= 2 else "SINGLE SWING"}


def _fallback_level(values, spot, tolerance, side):
    candidates = [v for v in values if
                  (v > spot + tolerance if side == "resistance" else v < spot - tolerance)]
    if not candidates:
        return None
    price = min(candidates) if side == "resistance" else max(candidates)
    return {"price": round(price, 2), "touches": 1, "low": round(price, 2),
            "high": round(price, 2), "quality": "UNCONFIRMED EXTREME"}


def _wick_read(rows, resistance, support, tolerance):
    if not rows:
        return {"type": "NONE", "detail": "Waiting for completed candles"}
    bar = rows[-1]
    o, h, l, c = (_n(bar.get(k)) for k in ("open", "high", "low", "close"))
    span = max(h-l, abs(c)*1e-9, 1e-9)
    body = max(abs(c-o), span*0.025)
    upper, lower = h-max(o,c), min(o,c)-l
    near_res = resistance is not None and abs(h-resistance["price"]) <= tolerance
    near_sup = support is not None and abs(l-support["price"]) <= tolerance
    if near_res and upper >= body*1.35 and (h-c)/span >= .42:
        return {"type": "RESISTANCE_REJECTION", "detail": "Upper wick rejected the overhead resistance area"}
    if near_sup and lower >= body*1.35 and (c-l)/span >= .42:
        return {"type": "SUPPORT_REJECTION", "detail": "Lower wick rejected the underfoot support area"}
    return {"type": "NONE", "detail": "No confirmed wick rejection on the latest completed candle"}


def _timeframe_read(rows, frame, spot, tf):
    closed = list(rows or [])[-40:]
    if len(closed) < 8 or not spot:
        return {"ready": False, "timeframe": tf, "status": "WARMING",
                "detail": "Need at least 8 completed candles"}
    recent = closed[-15:]
    highs = [_n(x.get("high")) for x in recent]
    lows = [_n(x.get("low")) for x in recent]
    closes = [_n(x.get("close")) for x in recent]
    atr = max(_n(frame.get("atr")), _n(spot)*0.00008, 1e-8)
    tolerance = max(atr*0.22, _n(spot)*0.00008)
    resistance = _cluster_level(_pivots(recent, "resistance"), spot, tolerance, "resistance")
    support = _cluster_level(_pivots(recent, "support"), spot, tolerance, "support")
    if resistance is None:
        resistance = _fallback_level(highs[:-1], spot, tolerance, "resistance")
    if support is None:
        support = _fallback_level(lows[:-1], spot, tolerance, "support")
    resistance_distance = resistance["price"] - spot if resistance else None
    support_distance = spot - support["price"] if support else None
    near_res = resistance_distance is not None and 0 <= resistance_distance <= atr*0.75
    near_sup = support_distance is not None and 0 <= support_distance <= atr*0.75
    wick = _wick_read(recent, resistance, support, tolerance)
    # A retest must occur after a completed candle first closes through the level.
    breakout_up = breakout_down = retest_up = retest_down = False
    if resistance:
        level = resistance["high"]
        crossed = [i for i, close in enumerate(closes[:-1]) if close > level + tolerance]
        breakout_up = bool(crossed and closes[-1] > level + tolerance)
        retest_up = bool(breakout_up and any(
            lows[j] <= level + tolerance and closes[j] >= level
            for j in range(crossed[-1] + 1, len(recent)-1)
        ))
    if support:
        level = support["low"]
        crossed = [i for i, close in enumerate(closes[:-1]) if close < level - tolerance]
        breakout_down = bool(crossed and closes[-1] < level - tolerance)
        retest_down = bool(breakout_down and any(
            highs[j] >= level - tolerance and closes[j] <= level
            for j in range(crossed[-1] + 1, len(recent)-1)
        ))
    hh = highs[-1] > highs[-5] and highs[-2] >= highs[-6]
    hl = lows[-1] > lows[-5]
    lh = highs[-1] < highs[-5] and highs[-2] <= highs[-6]
    ll = lows[-1] < lows[-5]
    structure = "HIGHER HIGHS / HIGHER LOWS" if hh and hl else "LOWER HIGHS / LOWER LOWS" if lh and ll else "MIXED / RANGE"
    bias = str(frame.get("bias") or "NEUTRAL").upper()
    score = 0.45 if bias == "UP" else -0.45 if bias == "DOWN" else 0.0
    if structure == "HIGHER HIGHS / HIGHER LOWS": score += 0.25
    elif structure == "LOWER HIGHS / LOWER LOWS": score -= 0.25
    if near_res and bias == "UP": score -= 0.30
    if near_sup and bias == "DOWN": score += 0.30
    if wick["type"] == "RESISTANCE_REJECTION": score -= 0.35
    elif wick["type"] == "SUPPORT_REJECTION": score += 0.35
    if breakout_up: score += 0.25
    if breakout_down: score -= 0.25
    if retest_up: score += 0.15
    if retest_down: score -= 0.15
    score = max(-1.0, min(1.0, score))
    if near_res and wick["type"] == "RESISTANCE_REJECTION": interaction = "RESISTANCE REJECTION"
    elif near_sup and wick["type"] == "SUPPORT_REJECTION": interaction = "SUPPORT REJECTION"
    elif retest_up: interaction = "BREAKOUT RETEST"
    elif retest_down: interaction = "BREAKDOWN RETEST"
    elif breakout_up: interaction = "BREAKOUT CONFIRMED"
    elif breakout_down: interaction = "BREAKDOWN CONFIRMED"
    elif near_res: interaction = "TESTING RESISTANCE"
    elif near_sup: interaction = "TESTING SUPPORT"
    else: interaction = "BETWEEN KEY LEVELS"
    return {
        "ready": True, "timeframe": tf, "status": interaction,
        "resistance": resistance, "support": support,
        "resistance_distance": round(resistance_distance, 2) if resistance_distance is not None else None,
        "support_distance": round(support_distance, 2) if support_distance is not None else None,
        "near_resistance": near_res, "near_support": near_sup,
        "breakout_up": breakout_up, "breakout_down": breakout_down,
        "retest_up": retest_up, "retest_down": retest_down,
        "wick": wick, "structure": structure, "trend_bias": bias,
        "continuation_score": round(score, 3),
        "continuation_quality": "STRONG" if score >= .45 or score <= -.45 else "WEAKENING" if abs(score) >= .10 else "MIXED",
        "detail": f"{interaction}; {structure.lower()}; {wick['detail']}.",
        "candles_read": len(recent),
    }


def _nearest(reads, side, spot):
    candidates = []
    for item in reads:
        level = item.get(side)
        if not level:
            continue
        price = _n(level.get("price"))
        if (side == "resistance" and price > spot) or (side == "support" and price < spot):
            candidates.append((abs(price-spot), level, item["timeframe"]))
    if not candidates:
        return None
    _, level, tf = min(candidates, key=lambda x: x[0])
    return {**level, "source_timeframe": tf}


def build_price_action_intelligence(completed_rows, frames, spot):
    """Read fast chart structure; output is diagnostic-only and never feeds predictions."""
    completed_rows, frames = completed_rows or {}, frames or {}
    if not spot:
        return {"available": False, "status": "WAITING FOR LIVE PRICE",
                "summary": "Waiting for a fresh spot price and completed candles.",
                "timeframes": {}, "prediction_impact": "DISPLAY ONLY — no settlement scoring impact"}
    reads = {tf: _timeframe_read(completed_rows.get(tf, []), frames.get(tf, {}), spot, tf)
             for tf in ("1m", "3m", "5m", "15m")}
    fast = [reads[tf] for tf in ("1m", "3m", "5m") if reads[tf].get("ready")]
    if not fast:
        return {"available": False, "status": "WARMING",
                "summary": "Waiting for enough completed 1m / 3m / 5m candles.",
                "timeframes": reads, "prediction_impact": "DISPLAY ONLY — no settlement scoring impact"}
    weights = {"1m": .25, "3m": .35, "5m": .40}
    total = sum(weights[x["timeframe"]] for x in fast)
    score = sum(x["continuation_score"] * weights[x["timeframe"]] for x in fast) / total
    blockers = [x for x in fast if x["status"] in (
        "RESISTANCE REJECTION", "SUPPORT REJECTION", "TESTING RESISTANCE",
        "TESTING SUPPORT", "BREAKOUT CONFIRMED", "BREAKDOWN CONFIRMED",
        "BREAKOUT RETEST", "BREAKDOWN RETEST")]
    direction = "UP" if score >= .22 else "DOWN" if score <= -.22 else "MIXED"
    resistance, support = _nearest(fast, "resistance", spot), _nearest(fast, "support", spot)
    upside_room = resistance["price"] - spot if resistance else None
    downside_room = spot - support["price"] if support else None
    obstacle = (direction == "UP" and any(x["near_resistance"] or x["status"] == "RESISTANCE REJECTION" for x in fast)) or (direction == "DOWN" and any(x["near_support"] or x["status"] == "SUPPORT REJECTION" for x in fast))
    quality = "OBSTRUCTED" if obstacle else "STRONG" if abs(score) >= .48 else "DEVELOPING" if abs(score) >= .22 else "MIXED"
    status = blockers[0]["status"] if blockers else "CLEARER PATH"
    nearest_room = upside_room if direction == "UP" else downside_room if direction == "DOWN" else None
    summary = f"{direction} structure with {quality.lower()} continuation quality; {status.lower()}. " + (f"Nearest opposing level is about {nearest_room:,.2f} away." if nearest_room is not None else "Nearest opposing level is not established.")
    return {
        "available": True, "status": status, "direction": direction,
        "continuation_score": round(score, 3), "continuation_quality": quality,
        "resistance": resistance, "support": support,
        "upside_room": round(upside_room, 2) if upside_room is not None else None,
        "downside_room": round(downside_room, 2) if downside_room is not None else None,
        "obstacle_nearby": bool(obstacle), "summary": summary,
        "timeframes": reads,
        "prediction_impact": "DISPLAY ONLY — does not alter settlement prediction, conviction, or opportunity calculations",
    }
