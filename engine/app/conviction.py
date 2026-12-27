"""Evidence-conviction score built from independent families, never a settlement probability."""
from math import isfinite

from .intelligence import clamp


def _direction(value):
    value = str(value or "").upper()
    if value in ("ABOVE", "UP", "BULLISH", "UPTREND"):
        return 1.0
    if value in ("BELOW", "DOWN", "BEARISH", "DOWNTREND"):
        return -1.0
    return 0.0


def _number(value, default=None):
    try:
        number = float(value) if value is not None else default
        return number if number is not None and isfinite(number) else default
    except (TypeError, ValueError):
        return default


def _bounded(value):
    return max(-1.0, min(1.0, float(value)))


def build_prediction_conviction(prediction, early_signal=None, market_path=None,
                                flow=None, frames=None, strike_lean=None, book=None,
                                quote=None, momentum=None):
    """Score independent evidence families; entry and strike are non-voting checks."""
    prediction = prediction or {}
    side = prediction.get("side")
    direction = _direction(side)
    if not prediction.get("available") or not direction:
        return {"available": False, "side": side or "WAIT",
                "reason": "Waiting for a directional settlement prediction."}

    early_signal = early_signal or {}
    market_path = market_path or {}
    flow = flow or {}
    frames = frames or {}
    strike_lean = strike_lean or {}
    book = book or {}
    quote = quote or {}
    momentum = momentum or {}

    families = []

    # Chart trend, fast indicators, momentum and price path share candle data.
    # Blend them into one family instead of counting each model as a separate vote.
    chart_parts = []
    chart_inputs = (
        ("Multi-timeframe technical trend", prediction.get("technical_evidence_score"), 0.40),
        ("Fast 1m / 3m / 5m technical score", prediction.get("fast_technical_component"), 0.20),
        ("Chart-only market path", market_path.get("technical_score") if market_path.get("available") else None, 0.20),
        ("1m-led RSI / MACD momentum", momentum.get("score") if momentum.get("available") else None, 0.10),
    )
    for name, value, weight in chart_inputs:
        number = _number(value)
        if number is not None:
            chart_parts.append((_bounded(number), weight, name))

    frame_parts = []
    for timeframe, weight in (("1m", 0.50), ("3m", 0.30), ("5m", 0.20)):
        frame = frames.get(timeframe) or {}
        frame_direction = _direction(frame.get("bias"))
        if frame.get("ready") and frame_direction:
            frame_parts.append((frame_direction, weight))
    if frame_parts:
        frame_score = sum(value * weight for value, weight in frame_parts) / sum(weight for _, weight in frame_parts)
        chart_parts.append((frame_score, 0.10, "Fast candle alignment"))

    if chart_parts:
        chart_score = sum(value * weight for value, weight, _ in chart_parts) / sum(weight for _, weight, _ in chart_parts)
        families.append({
            "name": "Chart & momentum",
            "score": round(chart_score, 3),
            "weight": 0.50,
            "aligned": chart_score * direction >= 0.15,
            "opposing": chart_score * direction <= -0.15,
            "sources": [name for _, _, name in chart_parts],
            "detail": "Chart-only trend, 1m-led momentum and chart path are grouped because they reuse candle inputs.",
        })

    # Cross-venue taker flow and Coinbase L2 are one related spot-microstructure family.
    micro_parts = []
    flow_score = _number(flow.get("score"))
    if flow.get("available") and flow_score is None and flow.get("delta") is not None:
        flow_score = _number(flow.get("delta"), 0.0) * 2.5
    if flow.get("available") and flow_score is not None:
        micro_parts.append((_bounded(flow_score), 0.75, "Cross-venue spot aggressor flow"))
    book_imbalance = _number(book.get("imbalance"))
    if book.get("available") and book_imbalance is not None:
        micro_parts.append((_bounded(book_imbalance * 3.0), 0.25, "Coinbase L2 depth imbalance"))
    if micro_parts:
        micro_score = sum(value * weight for value, weight, _ in micro_parts) / sum(weight for _, weight, _ in micro_parts)
        families.append({
            "name": "Spot microstructure",
            "score": round(micro_score, 3),
            "weight": 0.25,
            "aligned": micro_score * direction >= 0.15,
            "opposing": micro_score * direction <= -0.15,
            "sources": [name for _, _, name in micro_parts],
            "detail": "Spot taker trades and Coinbase order-book depth are blended as one family.",
        })

    # Fresh paired Kalshi pricing is a separate market-based evidence family.
    quote_age = _number(quote.get("quote_age_seconds"))
    quote_score = _number(quote.get("price_score"))
    if (quote.get("price_available") and quote_age is not None
            and 0 <= quote_age <= 20 and quote_score is not None):
        quote_score = _bounded(quote_score)
        families.append({
            "name": "Kalshi market pricing",
            "score": round(quote_score, 3),
            "weight": 0.25,
            "aligned": quote_score * direction >= 0.15,
            "opposing": quote_score * direction <= -0.15,
            "sources": ["Fresh paired UP / DOWN contract midpoints"],
            "detail": "Fresh, paired, non-crossed Kalshi prices; stale or incomplete quotes are excluded.",
        })

    available_weight = sum(item["weight"] for item in families)
    if not families or available_weight <= 0:
        return {"available": False, "side": side,
                "reason": "No independent live evidence families are ready for a conviction review."}

    directional_support = sum(item["score"] * item["weight"] * direction for item in families) / available_weight
    aligned_weight = sum(item["weight"] for item in families if item["aligned"])
    opposing_weight = sum(item["weight"] for item in families if item["opposing"])
    alignment = aligned_weight / available_weight
    opposition = opposing_weight / available_weight
    coverage = min(1.0, available_weight)
    score = round(clamp(50 + 30 * directional_support + 15 * (coverage - 0.5) * 2
                        + 5 * (alignment - opposition), 0, 100))
    label = ("LOW / CONFLICTED" if score < 50 else
             "SINGLE-FAMILY READ" if len(families) == 1 else
             "VERY STRONG" if score >= 85 and len(families) >= 3 else
             "STRONG" if score >= 75 and len(families) >= 2 else
             "MODERATE" if score >= 60 else "DEVELOPING")

    entry_direction = _direction(early_signal.get("direction")) if early_signal.get("available") else 0.0
    strike_direction = _direction(strike_lean.get("side")) if strike_lean.get("available") else 0.0
    non_voting_checks = {
        "entry_timing": {
            "direction": early_signal.get("direction") or "WAIT",
            "aligned_with_settlement": bool(entry_direction and entry_direction == direction) if entry_direction else None,
            "note": "Composite entry-timing read; not counted again as an independent vote.",
        },
        "strike_lens": {
            "direction": strike_lean.get("side") or "WAIT",
            "aligned_with_settlement": bool(strike_direction and strike_direction == direction) if strike_direction else None,
            "note": "Strike-relative lens shares spot / strike inputs; shown as a cross-check, not an independent vote.",
        },
    }
    return {
        "available": True, "side": side, "score": score, "label": label,
        "support_alignment": round(directional_support, 3),
        "evidence_coverage_pct": round(coverage * 100, 1),
        "supporting_inputs": sum(1 for item in families if item["aligned"]),
        "opposing_inputs": sum(1 for item in families if item["opposing"]),
        "evidence": families,
        "non_voting_checks": non_voting_checks,
        "meaning": "Evidence conviction, not settlement probability or a guarantee. Chart-derived inputs count once; spot trades and L2 count once; fresh Kalshi pricing is separate. Entry and strike are non-voting cross-checks.",
    }
