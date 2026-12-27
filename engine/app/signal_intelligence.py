"""Market-regime and reversal diagnostics grouped by independent evidence families.

These diagnostics describe evidence quality; they do not manufacture probabilities
or change the primary settlement forecast.
"""
from math import isfinite


def _side(value):
    value = str(value or "").upper()
    if value in ("UP", "ABOVE", "BULLISH", "BUYERS"):
        return "UP"
    if value in ("DOWN", "BELOW", "BEARISH", "SELLERS"):
        return "DOWN"
    return None


def _number(value):
    try:
        number = float(value)
        return number if isfinite(number) else None
    except (TypeError, ValueError):
        return None


def build_signal_intelligence(state, frames, flow, book=None, quote=None):
    state, frames, flow = state or {}, frames or {}, flow or {}
    book, quote = book or {}, quote or {}
    f15 = frames.get("15m") or {}
    adv = f15.get("advanced") or {}
    structure = f15.get("structure") or {}
    exhaustion = adv.get("exhaustion") or {}
    prediction = state.get("kalshi_prediction") or {}
    target = _side(prediction.get("side"))
    target_direction = 1.0 if target == "UP" else -1.0 if target == "DOWN" else 0.0
    momentum = state.get("momentum_intelligence") or {}
    momentum_side = _side(momentum.get("direction"))

    adx = f15.get("adx")
    trend = str(f15.get("bias") or "MIXED").upper()
    squeeze = (adv.get("squeeze") or {}).get("on")
    if squeeze is True:
        regime = "COMPRESSION"
    elif trend in ("UP", "DOWN") and adx is not None and float(adx) >= 22:
        regime = "TRENDING " + trend
    elif str(f15.get("volatility_regime") or "").upper() == "EXPANDING":
        regime = "VOLATILITY EXPANSION"
    elif trend == "MIXED":
        regime = "RANGE / ROTATION"
    else:
        regime = "TRANSITIONAL"

    opposing = []
    chart_clues = []
    if target and momentum_side and momentum_side != target:
        chart_clues.append("1m-led RSI / MACD momentum")
    structure_score = _number(structure.get("score"))
    if target and structure_score is not None and structure_score * target_direction < -0.2:
        chart_clues.append("15m swing structure")
    exhaustion_risk = None
    if target:
        exhaustion_risk = exhaustion.get("upside_risk") if target == "UP" else exhaustion.get("downside_risk")
        if exhaustion_risk is not None and int(exhaustion_risk) >= 43:
            chart_clues.append("Directional exhaustion")
    if chart_clues:
        opposing.append({
            "name": "Chart structure / momentum",
            "detail": "Opposing chart clues: " + ", ".join(chart_clues) + ". Counted as one shared-candle family.",
            "subsignals": chart_clues,
        })

    # Spot taker flow and Coinbase L2 depth are related and count as one family.
    micro_parts = []
    flow_side = _side(flow.get("side"))
    flow_score = _number(flow.get("score"))
    if flow.get("available"):
        if flow_score is None and flow_side:
            flow_score = 0.5 if flow_side == "UP" else -0.5
        if flow_score is not None:
            micro_parts.append((max(-1.0, min(1.0, flow_score)), 0.75, "BTC spot aggressor flow"))
    book_imbalance = _number(book.get("imbalance"))
    if book.get("available") and book_imbalance is not None:
        micro_parts.append((max(-1.0, min(1.0, book_imbalance * 3.0)), 0.25, "Coinbase L2 depth"))
    micro_score = None
    if micro_parts:
        micro_score = sum(value * weight for value, weight, _ in micro_parts) / sum(weight for _, weight, _ in micro_parts)
    if target and micro_score is not None and micro_score * target_direction <= -0.15:
        opposing.append({
            "name": "Spot microstructure",
            "detail": "Spot taker flow / Coinbase L2 blend points against the settlement call.",
            "subsignals": [name for _, _, name in micro_parts],
        })

    # Fresh paired Kalshi contract pricing is a separate market-based family.
    quote_age = _number(quote.get("quote_age_seconds"))
    quote_score = _number(quote.get("price_score"))
    quote_fresh = quote.get("price_available") and quote_age is not None and 0 <= quote_age <= 20
    if target and quote_fresh and quote_score is not None and quote_score * target_direction <= -0.15:
        opposing.append({
            "name": "Kalshi market pricing",
            "detail": "Fresh paired UP / DOWN contract prices are repricing against the settlement call.",
            "subsignals": ["Fresh paired contract midpoints"],
        })

    risk_score = min(100, len(opposing) * 34) if target else None
    calibration = {
        "status": "NOT CALIBRATED",
        "sample_count": 0,
        "note": "Signal weights are not calibrated against a verified historical outcome dataset. This dashboard does not store a prediction history.",
    }
    families = [
        {"name": "Chart / momentum", "available": bool(f15.get("ready") or momentum.get("available")),
         "detail": "1m-led momentum, 15m structure and exhaustion are grouped as shared-candle evidence."},
        {"name": "Spot microstructure", "available": bool(flow.get("available") or book.get("available")),
         "detail": "Cross-venue spot taker flow and Coinbase L2 depth are counted once."},
        {"name": "Kalshi market pricing", "available": bool(quote_fresh),
         "detail": "Fresh paired contract midpoints; stale, crossed or incomplete quotes are excluded."},
        {"name": "Volatility regime", "available": bool(f15.get("ready")), "detail": regime},
    ]
    return {
        "available": bool(f15.get("ready")),
        "market_regime": regime,
        "regime_detail": f"15m trend: {trend}; ADX: {round(float(adx), 1) if adx is not None else 'unavailable'}; squeeze: {'ON' if squeeze else 'OFF' if squeeze is False else 'unavailable'}.",
        "structure": {"trend": structure.get("trend", "UNKNOWN"), "event": structure.get("event", "NONE"),
                      "quality": structure.get("breakout_quality", "NONE"), "detail": structure.get("detail", "Waiting for structure.")},
        "reversal_pressure": {
            "score": risk_score,
            "level": "HIGH" if risk_score is not None and risk_score >= 68 else
                     "ELEVATED" if risk_score is not None and risk_score >= 34 else
                     "LOW" if risk_score is not None else "UNAVAILABLE",
            "opposing_count": len(opposing), "signals": opposing,
            "note": "Independent-family evidence index, not a probability of reversal.",
        },
        "calibration": calibration,
        "signal_families": families,
        "method_note": "No duplicate votes: chart-derived momentum, 15m structure and exhaustion are one family; spot trades and Coinbase L2 are one family; fresh Kalshi contract pricing is separate. The composite early-entry signal is not counted again. These diagnostics do not change settlement weights.",
    }
