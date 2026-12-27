"""Independent evidence-conviction score; never changes the settlement prediction."""
from .intelligence import clamp


def _direction(value):
    if value in ("ABOVE", "UP"):
        return 1.0
    if value in ("BELOW", "DOWN"):
        return -1.0
    return 0.0


def _number(value, default=0.0):
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def build_prediction_conviction(prediction, early_signal=None, market_path=None,
                                flow=None, frames=None, strike_lean=None, book=None):
    """Score how consistently independent evidence supports the existing settlement side."""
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

    evidence = []
    def add(name, score, weight, available, detail):
        if available:
            score = max(-1.0, min(1.0, _number(score)))
            evidence.append({"name": name, "score": round(score, 3),
                             "aligned": score * direction >= 0.15,
                             "opposing": score * direction <= -0.15,
                             "weight": weight, "detail": detail})

    base = _number(prediction.get("evidence_score"))
    add("Settlement model", base, 0.20, True,
        "Existing settlement evidence; read-only input to conviction.")

    path_score = _number(market_path.get("score"))
    add("Live market path", path_score, 0.20, market_path.get("available"),
        market_path.get("reason") or "1m-led path with 3m confirmation and 5m context.")

    early_direction = _direction(early_signal.get("direction"))
    early_strength = _number(early_signal.get("strength")) / 100.0
    add("Early directional signal", early_direction * early_strength, 0.15,
        early_signal.get("available") and early_direction != 0,
        early_signal.get("reason") or "Independent early directional evidence.")

    flow_score = flow.get("score")
    if flow_score is None:
        flow_score = flow.get("delta")
    add("Spot aggressor flow", _number(flow_score), 0.25,
        flow.get("available"),
        "Cross-venue spot taker flow; no Kalshi contracts or perpetual flow mixed in.")

    lean_direction = _direction(strike_lean.get("side"))
    lean_strength = max(0.0, min(1.0, (_number(strike_lean.get("strength"), 50.0) - 50.0) / 50.0))
    add("Strike technical lean", lean_direction * lean_strength, 0.10,
        strike_lean.get("available") and lean_direction != 0,
        "Strike-relative technical evidence.")

    add("Spot order-book imbalance", _number(book.get("imbalance")), 0.05,
        book.get("available"), "Fresh synchronized Coinbase L2 depth imbalance.")

    fast_frames = []
    for timeframe, weight in (("1m", 0.40), ("3m", 0.35), ("5m", 0.25)):
        frame = frames.get(timeframe) or {}
        bias = frame.get("bias")
        frame_direction = _direction(bias)
        if frame.get("ready") and frame_direction:
            fast_frames.append((frame_direction, weight))
    if fast_frames:
        chart_score = sum(value * weight for value, weight in fast_frames) / sum(weight for _, weight in fast_frames)
        add("1m / 3m / 5m chart alignment", chart_score, 0.05, True,
            "Fast candle timeframe agreement; grouped to avoid counting each chart as a separate vote.")

    total_weight = 1.0
    available_weight = sum(item["weight"] for item in evidence)
    if not evidence or available_weight <= 0:
        return {"available": False, "side": side, "reason": "Not enough independent evidence to calculate conviction."}

    directional_support = sum(item["score"] * item["weight"] * direction for item in evidence) / available_weight
    aligned_weight = sum(item["weight"] for item in evidence if item["aligned"])
    opposing_weight = sum(item["weight"] for item in evidence if item["opposing"])
    alignment = aligned_weight / available_weight
    opposition = opposing_weight / available_weight
    coverage = min(1.0, available_weight / total_weight)
    score = round(clamp(50 + 30 * directional_support + 15 * (coverage - 0.5) * 2
                        + 5 * (alignment - opposition), 0, 100))
    label = "VERY STRONG" if score >= 85 else "STRONG" if score >= 75 else "MODERATE" if score >= 60 else "DEVELOPING" if score >= 50 else "LOW / CONFLICTED"
    return {
        "available": True, "side": side, "score": score, "label": label,
        "support_alignment": round(directional_support, 3),
        "evidence_coverage_pct": round(coverage * 100, 1),
        "supporting_inputs": sum(1 for item in evidence if item["aligned"]),
        "opposing_inputs": sum(1 for item in evidence if item["opposing"]),
        "evidence": evidence,
        "meaning": "Evidence conviction, not settlement probability or a guarantee. This score does not modify the settlement model.",
    }
