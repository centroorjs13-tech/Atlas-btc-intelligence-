from math import tanh
from .intelligence import _spot_flow_evidence


def _clamp(value, low=0.0, high=100.0):
    return max(low, min(high, float(value)))


def build_market_scenarios(frames, market_path, swing_levels, spot, market=None, flow=None):
    """Rank three explainable near-term paths; indices are evidence scores, not probabilities."""
    frames = frames or {}
    path = market_path or {}
    swings = swing_levels or {}
    market = market or {}
    flow = flow or {}
    if spot is None or not path.get("available"):
        return {
            "available": False,
            "status": "WAITING FOR LIVE CHART DATA",
            "dominant_scenario": "WAIT",
            "summary": "Scenario analysis needs a fresh spot price and live multi-timeframe chart evidence.",
            "scenarios": [],
            "note": "Scenario indices are relative evidence scores, not settlement or contract probabilities."
        }

    timeframe_scores = path.get("timeframe_scores") or {}
    structure_weights = {"1m": 0.20, "3m": 0.30, "5m": 0.30, "15m": 0.20}
    structure_score = 0.0
    structure_weight = 0.0
    for tf, weight in structure_weights.items():
        structure = (frames.get(tf) or {}).get("structure") or {}
        if isinstance(structure, dict) and structure.get("score") is not None:
            structure_score += float(structure.get("score") or 0.0) * weight
            structure_weight += weight
    if structure_weight:
        structure_score /= structure_weight

    one = float(timeframe_scores.get("1m") or 0.0)
    three = float(timeframe_scores.get("3m") or 0.0)
    five = float(timeframe_scores.get("5m") or 0.0)
    # Use the chart-only path score; spot flow and Kalshi quotes are added
    # separately below and must not be counted twice.
    path_score = float(path.get("technical_score") or 0.0)
    flow_evidence = _spot_flow_evidence(flow)
    flow_score = flow_evidence["score"] if flow_evidence["available"] else 0.0
    flow_delta = float(flow.get("delta") or 0.0) if flow.get("available") else 0.0
    momentum_score = 0.55 * one + 0.30 * three + 0.15 * five
    # Multi-timeframe exhaustion can temper continuation even while the trend remains extended.
    exhaustion_weights = {"1m": 0.20, "3m": 0.35, "5m": 0.30, "15m": 0.15}
    exhaustion_score = 0.0
    exhaustion_weight = 0.0
    upside_exhaustion = downside_exhaustion = 0.0
    for tf, weight in exhaustion_weights.items():
        item = ((frames.get(tf) or {}).get("advanced") or {}).get("exhaustion") or {}
        if item:
            exhaustion_score += float(item.get("score") or 0.0) * weight
            upside_exhaustion += float(item.get("upside_risk") or 0.0) * weight
            downside_exhaustion += float(item.get("downside_risk") or 0.0) * weight
            exhaustion_weight += weight
    if exhaustion_weight:
        exhaustion_score /= exhaustion_weight
        upside_exhaustion /= exhaustion_weight
        downside_exhaustion /= exhaustion_weight

    # Divergence can warn that price momentum is tiring even while price is still rising/falling.
    divergence_weights = {"1m": 0.20, "3m": 0.40, "5m": 0.30, "15m": 0.10}
    divergence_score = 0.0
    divergence_weight = 0.0
    for tf, weight in divergence_weights.items():
        divergence = (frames.get(tf) or {}).get("divergence") or {}
        if divergence.get("score") is not None:
            divergence_score += float(divergence.get("score") or 0.0) * weight
            divergence_weight += weight
    if divergence_weight:
        divergence_score /= divergence_weight

    # Only reward volume when the candle closes directionally within its range.
    volume_weights = {"1m": 0.50, "3m": 0.30, "5m": 0.20}
    volume_score = 0.0
    volume_weight = 0.0
    volume_confirmations = 0
    for tf, weight in volume_weights.items():
        frame = frames.get(tf) or {}
        ratio = float(frame.get("volume_ratio") or 1.0)
        pressure = float(frame.get("candle_pressure") or 0.0)
        if frame.get("ready"):
            confirmation = max(0.0, min(1.0, (ratio - 1.0) / 0.75))
            volume_score += pressure * confirmation * weight
            volume_weight += weight
            if ratio >= 1.25 and abs(pressure) >= 0.35:
                volume_confirmations += 1
    if volume_weight:
        volume_score /= volume_weight

    flow_conflict = bool(flow_evidence["available"] and abs(flow_score) >= 0.30 and flow_score * path_score < -0.03)
    up_score = max(-1.0, min(1.0, (
        0.35 * path_score + 0.18 * structure_score + 0.10 * momentum_score
        + 0.25 * flow_score + 0.05 * divergence_score + 0.04 * volume_score + 0.08 * exhaustion_score) / 1.05))
    down_score = -up_score

    ready = [frames.get(tf) or {} for tf in ("1m", "3m", "5m", "15m")]
    ready = [frame for frame in ready if frame.get("ready")]
    conflicts = sum(1 for a, b in ((one, three), (three, five)) if a * b < -0.01)
    compressed = any(frame.get("volatility_regime") == "COMPRESSED" for frame in ready)
    range_score = max(0.0, min(1.0, 0.52 - abs(path_score) * 0.48 + conflicts * 0.12 + (0.10 if compressed else 0.0)))
    up_index = round(_clamp(50 + up_score * 48))
    down_index = round(_clamp(50 + down_score * 48))
    range_index = round(_clamp(range_score * 100))

    support_item = swings.get("nearest_support") or {}
    resistance_item = swings.get("nearest_resistance") or {}
    support = support_item.get("price")
    resistance = resistance_item.get("price")
    spot = float(spot)
    strike = market.get("floor_strike")
    seconds = int(market.get("seconds_remaining") or 0)
    seconds_label = f"{seconds // 60}:{seconds % 60:02d}" if seconds else "round timer unavailable"

    if flow_conflict:
        dominant = "RANGE / REVERSAL"
        status = "FLOW / CHART DISAGREEMENT"
        summary = ("Strong spot buying conflicts with the bearish chart read; bearish continuation is not trusted until participation weakens or price confirms lower."
                   if flow_score > 0 else "Strong spot selling conflicts with the bullish chart read; bullish continuation is not trusted until participation weakens or price confirms higher.")
    elif up_index >= max(down_index, range_index) + 5 and up_score >= 0.12:
        dominant = "UPSIDE CONTINUATION"
        status = "BULLISH PATH FAVORED"
        summary = "Upside evidence currently leads; confirmation still depends on holding reclaimed levels and follow-through."
    elif down_index >= max(up_index, range_index) + 5 and down_score >= 0.12:
        dominant = "DOWNSIDE CONTINUATION"
        status = "BEARISH PATH FAVORED"
        summary = "Downside evidence currently leads; confirmation still depends on rejection and follow-through."
    else:
        dominant = "RANGE / REVERSAL"
        status = "NO CLEAN DIRECTIONAL PATH"
        summary = "The chart is mixed or lacks enough follow-through to favor a clean continuation."
    
    up_trigger = f"Hold above {resistance:,.2f} after a close-through" if resistance is not None else "1m and 3m close higher with volume expansion"
    up_invalidation = f"Fall back below {support:,.2f}" if support is not None else "1m and 3m momentum turn lower together"
    down_trigger = f"Hold below {support:,.2f} after a close-through" if support is not None else "1m and 3m close lower with volume expansion"
    down_invalidation = f"Reclaim {resistance:,.2f}" if resistance is not None else "1m and 3m momentum turn higher together"
    if support is not None and resistance is not None:
        range_trigger = f"Remain between {support:,.2f} support and {resistance:,.2f} resistance"
        range_invalidation = "A sustained close outside the range with volume confirmation"
    else:
        range_trigger = "Repeated rejection of nearby highs and support holding"
        range_invalidation = "A confirmed 1m + 3m breakout with volume follow-through"

    scenarios = [
        {"id": "upside", "label": "UPSIDE CONTINUATION", "index": up_index,
         "state": "LEADING" if dominant == "UPSIDE CONTINUATION" else "ALTERNATE",
         "trigger": up_trigger, "invalidation": up_invalidation,
         "evidence": "1m impulse, 3m confirmation, 5m context, structure and participation."},
        {"id": "downside", "label": "DOWNSIDE CONTINUATION", "index": down_index,
         "state": "LEADING" if dominant == "DOWNSIDE CONTINUATION" else "ALTERNATE",
         "trigger": down_trigger, "invalidation": down_invalidation,
         "evidence": "1m downside impulse, 3m confirmation, 5m context, structure and participation."},
        {"id": "range", "label": "RANGE / REVERSAL", "index": range_index,
         "state": "LEADING" if dominant == "RANGE / REVERSAL" else "ALTERNATE",
         "trigger": range_trigger, "invalidation": range_invalidation,
         "evidence": "Timeframe disagreement, weak follow-through, compression and failed breaks."}
    ]
    levels = {
        "support": round(float(support), 2) if support is not None else None,
        "resistance": round(float(resistance), 2) if resistance is not None else None,
        "strike": round(float(strike), 2) if strike is not None else None,
        "distance_to_strike": round(spot - float(strike), 2) if strike is not None else None
    }
    return {
        "available": True,
        "status": status,
        "dominant_scenario": dominant,
        "summary": summary,
        "scenarios": scenarios,
        "levels": levels,
        "chart_evidence": {
            "structure_score": round(structure_score, 3),
            "momentum_score": round(momentum_score, 3),
            "divergence_score": round(divergence_score, 3),
            "volume_score": round(volume_score, 3),
            "volume_confirmations": volume_confirmations,
            "timeframe_conflicts": conflicts,
            "exhaustion_score": round(exhaustion_score, 3),
            "spot_flow_score": round(flow_score, 3) if flow_evidence["available"] else None,
            "spot_flow_weight": 0.25 if flow_evidence["available"] else 0.0,
            "spot_flow_conflict": flow_conflict,
            "spot_flow_absorption": flow_evidence.get("absorption", False),
            "spot_flow_carryover_weight": flow_evidence.get("carryover_weight", 0.0),
            "upside_exhaustion_risk": round(upside_exhaustion, 1),
            "downside_exhaustion_risk": round(downside_exhaustion, 1)
        },
        "seconds_remaining": seconds,
        "time_remaining": seconds_label,
        "note": "Scenario indices blend chart structure, momentum, spot participation, volume and exhaustion evidence. They are relative evidence scores, not calibrated probabilities or settlement forecasts."
    }
