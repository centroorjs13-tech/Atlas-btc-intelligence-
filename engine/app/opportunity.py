"""Kalshi contract opportunity estimates. Model estimates are not calibrated probabilities."""
from math import exp, sqrt
from statistics import NormalDist
from .intelligence import _spot_flow_evidence
import time

_NORMAL = NormalDist()


def _clamp(value, low, high):
    return max(low, min(high, value))


def _first_passage_probability(distance, drift, sigma):
    """Approximate probability a price path touches a one-sided barrier before expiry."""
    if distance <= 0:
        return 1.0
    sigma = max(float(sigma or 0), 1e-9)
    drift = float(drift or 0)
    a = float(distance)
    z1 = (drift - a) / sigma
    z2 = (-drift - a) / sigma
    exponent = _clamp(2.0 * drift * a / (sigma * sigma), -50, 50)
    return _clamp(_NORMAL.cdf(z1) + exp(exponent) * _NORMAL.cdf(z2), 0.0, 1.0)


def _time_to_target(distance, side_drift, sigma, seconds):
    """Rough volatility-scaled first-passage timing estimate; not a fill-time promise."""
    if distance <= 0:
        return 0
    horizon = max(1, int(seconds or 0))
    sigma_rate = max(float(sigma or 0) / sqrt(horizon), 1e-9)
    diffusion_median = 0.2275 * (float(distance) / sigma_rate) ** 2
    drift_rate = max(0.0, float(side_drift or 0)) / horizon
    drift_estimate = float(distance) / drift_rate if drift_rate > 1e-9 else float("inf")
    estimate = min(diffusion_median, drift_estimate)
    return int(_clamp(round(estimate), 1, horizon))


def _format_duration(seconds):
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    if seconds == 0:
        return "Now / already reached"
    minutes, remainder = divmod(seconds, 60)
    return f"~{minutes}m {remainder:02d}s" if minutes else f"~{remainder}s"


def build_entry_opportunity(market, prediction, spot):
    """Estimate executable entry quality and a expanded 60¢–99¢ contract target ladder."""
    empty = {"available": False, "status": "WAIT", "reason": "Waiting for an active contract, fresh quotes and strike analysis."}
    if not market or not market.get("available") or not prediction or not prediction.get("available") or not spot:
        return empty
    quotes = market.get("contract_quotes") or {}
    if not quotes.get("available"):
        return {**empty, "reason": quotes.get("reason", "Waiting for live Kalshi contract quotes; no entry price is assumed.")}
    quote_age = time.time() - float(quotes.get("updated") or 0)
    if quote_age < 0 or quote_age > 20 or market.get("quote_stale"):
        return {**empty, "reason": "Kalshi contract quotes are stale; waiting for a fresh price before evaluating an entry.", "quote_age_seconds": round(quote_age, 1)}
    side = prediction.get("side")
    if side not in ("ABOVE", "BELOW"):
        return {**empty, "status": "WAIT", "reason": "Directional prediction is neutral; no contract side is selected."}
    contract_side = "UP" if side == "ABOVE" else "DOWN"
    ask = quotes.get("up_ask" if contract_side == "UP" else "down_ask")
    bid = quotes.get("up_bid" if contract_side == "UP" else "down_bid")
    if ask is None or not (0 < float(ask) < 1):
        return {**empty, "reason": "The selected contract has no valid executable ask; entry quality cannot be evaluated."}
    ask = float(ask)
    bid = float(bid) if bid is not None else None
    if bid is not None and (bid < 0 or bid > 1 or bid > ask):
        return {**empty, "reason": "The selected contract bid is invalid or crossed; entry quality is unavailable."}
    strike = float(market.get("floor_strike") or 0)
    expected = float(prediction.get("expected_remaining_move") or 0)
    seconds = max(0, int(market.get("seconds_remaining") or prediction.get("seconds_remaining") or 0))
    if strike <= 0 or expected <= 0 or seconds <= 0:
        return {**empty, "reason": "Strike, volatility estimate or remaining time is unavailable."}

    # Existing adaptive expected move is used as a provisional one-sigma scale.
    sigma = max(expected, float(spot) * 0.00005)
    projected_center = float(prediction.get("projected_reference") or spot)
    p_above = _NORMAL.cdf((projected_center - strike) / sigma)
    settlement_probability = p_above if contract_side == "UP" else 1.0 - p_above

    fast_scores = prediction.get("fast_timeframe_scores") or {}
    fast_weights = {"1m": 0.50, "3m": 0.30, "5m": 0.20}
    fast_values = [(float(fast_scores[tf]), weight) for tf, weight in fast_weights.items()
                   if fast_scores.get(tf) is not None]
    fast_score = (sum(value * weight for value, weight in fast_values) /
                  sum(weight for _, weight in fast_values)) if fast_values else 0.0
    drift = sigma * _clamp(fast_score * 0.10, -0.20, 0.20)

    # A binary contract is bounded by 0¢ and 100¢. Extend the former 70/75/80¢
    # display through 99¢; do not stop the estimate at an arbitrary 80¢ target.
    targets = []
    for target_cents in (60, 70, 75, 80, 85, 90, 95, 99):
        target = target_cents / 100.0
        if target <= ask + 0.005:
            continue
        z = _NORMAL.inv_cdf(target)
        barrier_spot = strike + z * sigma if contract_side == "UP" else strike - z * sigma
        distance = barrier_spot - float(spot) if contract_side == "UP" else float(spot) - barrier_spot
        side_drift = drift if contract_side == "UP" else -drift
        hit = _first_passage_probability(distance, side_drift, sigma)
        time_to_target = _time_to_target(max(0, distance), side_drift, sigma, seconds)
        targets.append({
            "target": target,
            "probability": round(hit * 100, 1),
            "confidence": round(hit * 100, 1),
            "barrier_distance_usd": round(max(0, distance), 2),
            "time_to_target_seconds": time_to_target,
            "time_to_target_label": _format_duration(time_to_target),
            "time_horizon_seconds": seconds,
        })

    # Highest displayed target with at least a 20% model-implied touch chance.
    reachable = [item for item in targets if item["probability"] >= 20.0]
    projected_reach = reachable[-1] if reachable else None

    edge = settlement_probability - ask
    spread = quotes.get("up_spread" if contract_side == "UP" else "down_spread")
    spread = float(spread) if spread is not None else (ask - bid if bid is not None else None)
    if spread is not None and (spread < 0 or spread > 0.30):
        return {**empty, "reason": "The selected contract spread is crossed or too wide for a reliable quality estimate."}
    first_target_ok = bool(targets and targets[0]["probability"] >= 55)
    if ask >= 0.70:
        status = "EXPENSIVE ENTRY"
    elif edge >= 0.08 and first_target_ok and spread is not None and spread <= 0.05:
        status = "MODEL-IMPLIED FAVORABLE"
    elif spread is None:
        status = "SPREAD UNAVAILABLE · MODEL EDGE ONLY"
    elif spread > 0.05:
        status = "WIDE SPREAD · CAUTION"
    elif edge >= 0.02:
        status = "CAUTIOUS"
    else:
        status = "NO CLEAR MODEL EDGE"

    stability = prediction.get("stability_status", "UNVERIFIED")
    reversal_watch = bool(prediction.get("reversal_watch"))
    if stability in ("BIAS WEAKENING", "REVERSAL WATCH") or reversal_watch:
        status += " · REVERSAL WATCH"

    unrealized = (bid - ask) if bid is not None else None
    if bid is None:
        exit_status = "EXIT BID UNAVAILABLE"
    elif unrealized is not None and unrealized <= 0:
        exit_status = "CURRENT BID AT OR BELOW ENTRY ASK"
    elif (reversal_watch or stability == "BIAS WEAKENING") and unrealized is not None and unrealized > 0:
        exit_status = "BIAS WEAKENING · REVIEW PROFIT PROTECTION IF HOLDING"
    elif bid >= 0.90 and unrealized is not None and unrealized > 0:
        exit_status = "90¢+ PROFIT ZONE · REVIEW CASHOUT IF HOLDING"
    elif bid >= 0.70 and unrealized is not None and unrealized > 0:
        exit_status = "70¢+ PROFIT ZONE · REVIEW CASHOUT IF HOLDING"
    else:
        exit_status = "MONITOR DYNAMIC TARGET LADDER IF HOLDING"

    return {
        "available": True,
        "status": status,
        "advisory_only": True,
        "reason": (f"{status}. Model-implied edge {edge * 100:+.1f} points versus the current ask; "
                   "settlement and touch estimates are uncalibrated approximations. This read is advisory only."),
        "side": contract_side,
        "settlement_side": side,
        "entry_ask": round(ask, 4),
        "entry_bid": round(bid, 4) if bid is not None else None,
        "current_exit_bid": round(bid, 4) if bid is not None else None,
        "gross_pnl_per_contract": round(unrealized, 4) if unrealized is not None else None,
        "gross_return_pct": round((unrealized / ask) * 100, 1) if unrealized is not None and ask > 0 else None,
        "exit_status": exit_status,
        "entry_spread": round(spread, 4) if spread is not None else None,
        "settlement_probability": round(settlement_probability * 100, 1),
        "entry_edge": round(edge * 100, 1),
        "targets": targets,
        "projected_reach_target": projected_reach["target"] if projected_reach else None,
        "projected_reach_cents": round(projected_reach["target"] * 100) if projected_reach else None,
        "projected_reach_confidence": projected_reach["probability"] if projected_reach else 0.0,
        "seconds_remaining": seconds,
        "market_ticker": market.get("ticker"),
        "stability_status": stability,
        "reversal_warning": prediction.get("reversal_warning", "NONE"),
        "confidence_index": prediction.get("confidence_index", prediction.get("strength")),
        "model_status": "UNCALIBRATED MODEL ESTIMATE",
        "method": "Provisional normal-volatility / first-passage approximation. Contract target ladder extends from 60¢ through 99¢; each target also has a volatility-scaled time estimate. The 20% reach marker is a display convention, not a guarantee. Entry quality is advisory only and never blocks the directional signal.",
        "limitations": [
            "Target-touch estimates are model-implied proxies, not calibrated forecasts of executable Kalshi quotes.",
            "Time-to-target values are rough volatility-scaled estimates, not guaranteed arrival times or executable fills.",
            "The 99¢ display ceiling reflects the binary contract price boundary, not an arbitrary 80¢ model cap.",
            "Official CF Benchmarks BRTI opening/closing 60-second settlement averages are not connected.",
            "Fees, queue position, spread changes and slippage are not included.",
            "Exit P&L is illustrative from the current bid versus the current ask, not a record of a user's actual position or fill."
        ]
    }



def _enforce_displayed_side_support(result, memory, now, current_support):
    """Validate the side actually displayed after every reassessment/stability override."""
    side = result.get("side")
    gate_context = bool(result.get("directional_evidence_gate")) or any(
        value is not None for value in current_support.values())
    if side not in ("ABOVE", "BELOW") or not gate_context:
        return result, memory
    sign = 1.0 if side == "ABOVE" else -1.0
    supporting = [name for name, value in current_support.items()
                  if value is not None and value * sign >= 0.10]
    opposing = [name for name, value in current_support.items()
                if value is not None and value * sign <= -0.10]
    if not supporting:
        # Do not let the persistence filter keep an unsupported old bias on screen.
        # If two independent live families now support the opposite direction,
        # promote that direction immediately instead of waiting for more samples.
        opposite = "BELOW" if side == "ABOVE" else "ABOVE"
        opposite_sign = -sign
        opposite_support = [name for name, value in current_support.items()
                            if value is not None and value * opposite_sign >= 0.10]
        independent_opposite = len(opposite_support) >= 2
        if independent_opposite:
            memory.update({"side": opposite, "candidate": None, "samples": 0,
                           "last_sample": float(now)})
            result.update({
                "side": opposite, "raw_side": opposite, "confirmed_side": opposite,
                "stability_status": "REVERSAL CONFIRMED · PRIOR BIAS UNSUPPORTED",
                "reversal_watch": False, "reversal_warning": "PRIOR DIRECTION LOST SUPPORT",
                "confidence_index": max(50, int(result.get("confidence_index") or 50)),
                "candidate_side": None, "candidate_samples": 0,
                "directional_evidence_gate": {
                    "passed": True, "supporting_sources": opposite_support,
                    "opposing_sources": [],
                    "reason": "The previous direction had no current support; at least two independent live evidence families support the replacement direction."
                },
                "reassessment_reason": "Unsupported prior direction released; independent live evidence now supports the opposite settlement direction."
            })
        else:
            memory.update({"side": "WAIT", "candidate": None, "samples": 0,
                           "last_sample": float(now)})
            result.update({
                "side": "NEUTRAL", "confirmed_side": "WAIT",
                "stability_status": "WAITING FOR SUPPORT",
                "reversal_watch": bool(opposing),
                "reversal_warning": "NO SUPPORTING DIRECTIONAL EVIDENCE",
                "confidence_index": 50, "candidate_side": None, "candidate_samples": 0,
                "directional_evidence_gate": {
                    "passed": False, "supporting_sources": [],
                    "opposing_sources": opposing,
                    "reason": "The final displayed side has no current directional support; the model will wait rather than preserve an unsupported bias."
                },
                "reassessment_reason": "Final displayed side cleared: current evidence does not support it."
            })
    else:
        result["directional_evidence_gate"] = {
            "passed": True, "supporting_sources": supporting,
            "opposing_sources": opposing,
            "reason": "The final displayed side is supported by current directional evidence."
        }
    return result, memory

def stabilize_prediction(prediction, ticker, memory, now, market_path=None,
                         strike_lean=None, flow=None, book=None,
                         quote_momentum=None, swing_levels=None):
    """Continuously reassess settlement direction; stability filters noise, never anchors the opening side."""
    memory = dict(memory or {})
    if memory.get("ticker") != ticker:
        memory = {"ticker": ticker, "side": "WAIT", "candidate": None, "samples": 0, "last_sample": 0.0}
    result = dict(prediction or {})
    if not result.get("available"):
        return result, memory

    # A verified late-round strike/quote feasibility override is a settlement
    # decision, not a tentative chart candidate. Do not let round memory,
    # persistence sampling, or the final support gate turn it back into WAIT.
    feasibility = result.get("settlement_feasibility_override") or {}
    feasibility_side = feasibility.get("side")
    if feasibility.get("active") and feasibility_side in ("ABOVE", "BELOW"):
        memory.update({"side": feasibility_side, "candidate": None,
                       "samples": 0, "last_sample": float(now)})
        result.update({
            "side": feasibility_side,
            "raw_side": feasibility_side,
            "confirmed_side": feasibility_side,
            "stability_status": "SETTLEMENT FEASIBILITY OVERRIDE",
            "reversal_watch": False,
            "reversal_warning": "LATE-ROUND STRIKE / KALSHI PRICING OVERRIDE",
            "candidate_side": None,
            "candidate_samples": 0,
            "directional_evidence_gate": {
                "passed": True,
                "supporting_sources": ["fresh_kalshi_quote", "strike_distance"],
                "opposing_sources": [],
                "reason": feasibility.get("reason") or
                          "Fresh extreme Kalshi pricing and strike location determine the late-round settlement lean."
            },
            "reassessment_reason": feasibility.get("reason") or
                                   "Late-round settlement feasibility override applied."
        })
        return result, memory

    path = market_path or {}
    lean = strike_lean or {}
    flow = flow or {}
    book = book or {}
    quote = quote_momentum or {}
    swings = swing_levels or {}
    raw = result.get("side", "NEUTRAL")
    stable = memory.get("side", "WAIT")
    now = float(now)
    evidence = float(result.get("evidence_score") or 0.0)
    directional_gate = result.get("directional_evidence_gate") or {}
    base_strength = float(result.get("strength") or round(50 + abs(evidence) * 48))

    # A neutral base model may still form a candidate when 1m + 3m agree,
    # the strike-relative lens agrees, and an independent feed confirms it.
    path_technical_score = float(path.get("technical_score") or 0.0)
    path_side = ("ABOVE" if path_technical_score >= 0.12 else
                 "BELOW" if path_technical_score <= -0.12 else None) if path.get("available") else None
    tf_scores = path.get("timeframe_scores") or {}
    one = tf_scores.get("1m")
    three = tf_scores.get("3m")
    path_confirmed = bool(
        path_side and path.get("available")
        and one is not None and three is not None
        and float(one) * (1 if path_side == "ABOVE" else -1) >= 0.08
        and float(three) * (1 if path_side == "ABOVE" else -1) >= 0.08
        and abs(path_technical_score) >= 0.25
    )
    quote_price_score = float(quote.get("price_score") or 0.0)
    quote_age = quote.get("quote_age_seconds")
    quote_fresh = quote_age is not None and 0 <= float(quote_age) <= 20
    quote_price_confirmed = bool(quote.get("price_available")
        and quote_fresh and abs(quote_price_score) >= 0.90)
    quote_confirmed = bool(quote_price_confirmed or (
        path_side and quote.get("available") and quote.get("alert")
        and quote.get("side") == ("UP" if path_side == "ABOVE" else "DOWN")
        and quote_fresh
    ))
    flow_evidence = _spot_flow_evidence(flow)
    flow_confirmed = bool(flow_evidence["available"] and path_side and
        flow_evidence["score"] * (1 if path_side == "ABOVE" else -1) >= 0.25)
    book_confirmed = bool(book.get("available") and path_side and
        float(book.get("imbalance") or 0) * (1 if path_side == "ABOVE" else -1) >= 0.08)
    independent_confirmed = quote_confirmed or flow_confirmed or book_confirmed
    strike_confirmed = bool(path_side and lean.get("available") and lean.get("side") == path_side
                             and float(lean.get("strength") or 0) >= 58)
    swing_events = [((swings.get("levels_by_timeframe") or {}).get(tf) or {}).get("event")
                    for tf in ("1m", "3m", "5m")]
    swing_confirmed = bool(path_side and (
        ("BULLISH BOS" in swing_events or "LOW SWEEP / RECLAIM" in swing_events) if path_side == "ABOVE"
        else ("BEARISH BOS" in swing_events or "HIGH SWEEP / REJECTION" in swing_events)
    ))

    if raw not in ("ABOVE", "BELOW"):
        raw = "NEUTRAL"
    consensus_side = ("ABOVE" if quote_price_score >= 0.90 else
                      "BELOW" if quote_price_score <= -0.90 else None) if quote.get("price_available") and quote_fresh else None
    consensus_flow_agrees = bool(consensus_side and flow_evidence["available"] and
        flow_evidence["score"] * (1 if consensus_side == "ABOVE" else -1) >= 0.35)
    if consensus_flow_agrees and raw != consensus_side:
        raw = consensus_side
        evidence = (1 if consensus_side == "ABOVE" else -1) * max(0.20, min(0.45, abs(quote_price_score) * 0.25 + abs(flow_evidence["score"]) * 0.20))
        result["reassessment_reason"] = "Extreme fresh Kalshi contract pricing and strong spot aggressor flow agree; the opposing settlement bias is being challenged."
    # Let a well-confirmed live reversal challenge even a still-opposing raw settlement score.
    if raw in ("ABOVE", "BELOW") and path_confirmed and path_side != raw and strike_confirmed and independent_confirmed and not consensus_flow_agrees:
        raw_opposition = abs(evidence)
        # Spot trades and Coinbase L2 are one related microstructure family;
        # require Kalshi repricing as the second independent family for a hard-conflict override.
        independent_pair = quote_confirmed and (flow_confirmed or book_confirmed)
        hard_conflict = raw_opposition >= 0.45
        if not hard_conflict or independent_pair or (abs(path_technical_score) >= 0.60 and independent_confirmed):
            raw = path_side
            evidence = (1 if path_side == "ABOVE" else -1) * max(0.14, abs(path_technical_score) * 0.60)
            result["reassessment_reason"] = "Live 1m + 3m reversal, strike lean and independent participation/quote evidence are challenging the previous settlement bias."
    if raw == "NEUTRAL" and path_confirmed and strike_confirmed and independent_confirmed:
        raw = path_side
        evidence = path_technical_score * 0.60
        result["reassessment_reason"] = "1m + 3m path, strike lean and independent live confirmation formed a directional candidate."

    has_chart_evidence = ("fast_technical_component" in result
                          or "technical_evidence_score" in result)
    chart_support_score = (
        0.65 * float(result.get("fast_technical_component") or 0.0)
        + 0.35 * float(result.get("technical_evidence_score") or 0.0)
    ) if has_chart_evidence else None
    current_support = {
        "chart": chart_support_score,
        "spot_flow": flow_evidence["current_score"] if flow_evidence["available"] else None,
        "order_book": float(book.get("imbalance") or 0.0) if book.get("available") else None,
        "kalshi": quote_price_score if quote.get("price_available") and quote_fresh else None,
    }

    # Use path opposition to decay confidence early, but don't count the same candles as a second vote.
    sign = 1.0 if stable == "ABOVE" else -1.0 if stable == "BELOW" else 0.0
    distance_component = float(result.get("distance_component") or 0.0)
    fast_component = float(result.get("fast_technical_component") or 0.0)
    broad_component = float(result.get("technical_evidence_score") or 0.0)
    distance_weight = float(result.get("distance_weight") or 0.0)
    fast_weight = float(result.get("fast_technical_weight") or 0.0)
    broad_weight = float(result.get("technical_weight") or max(0.0, 1.0-distance_weight-fast_weight))
    components = [(distance_component, distance_weight), (fast_component, fast_weight), (broad_component, broad_weight)]
    opposing_pressure = sum(max(0.0, -score * sign) * weight for score, weight in components) if sign else 0.0
    flow_opposes_stable = bool(flow_evidence["available"] and sign and flow_evidence["score"] * sign <= -0.25)
    if flow_opposes_stable: opposing_pressure += 0.12
    aligned_pressure = sum(max(0.0, score * sign) * weight for score, weight in components) if sign else abs(evidence)
    path_opposes = bool(path_confirmed and stable in ("ABOVE", "BELOW") and path_side != stable)
    if path_opposes:
        opposing_pressure = max(opposing_pressure, min(0.38, abs(path_technical_score) * 0.30))
    if stable in ("ABOVE", "BELOW") and path_side and path_side != stable:
        if quote_confirmed: opposing_pressure += 0.08
        if book_confirmed: opposing_pressure += 0.06
    opposing_pressure = min(0.55, opposing_pressure)
    decay = min(40.0, opposing_pressure * 58.0 + max(0.0, 0.16-aligned_pressure) * 14.0)
    confidence_index = int(_clamp(round(base_strength - decay), 0, 100))

    if opposing_pressure >= 0.30:
        warning, stability_status = "REVERSAL PRESSURE HIGH", "REVERSAL WATCH"
    elif opposing_pressure >= 0.16:
        warning, stability_status = "OPPOSING PRESSURE BUILDING", "BIAS WEAKENING"
    elif opposing_pressure >= 0.08:
        warning, stability_status = "EARLY OPPOSING PRESSURE", "PRESSURE BUILDING"
    else:
        warning = "NONE"
        stability_status = "ESTABLISHED" if stable == raw else "INITIAL BIAS"

    if raw == "NEUTRAL":
        result.update({
            "raw_side": raw, "side": stable if stable in ("ABOVE", "BELOW") else "NEUTRAL",
            "stability_status": stability_status if stable in ("ABOVE", "BELOW") else "WAITING",
            "reversal_watch": opposing_pressure >= 0.16, "reversal_warning": warning,
            "opposing_pressure": round(opposing_pressure, 3),
            "confidence_index": confidence_index, "confidence_decay": round(decay, 1),
            "reassessment_sources": {"path_1m_3m": path_confirmed, "strike_lean": strike_confirmed,
                                     "swing_structure": swing_confirmed, "kalshi_repricing": quote_confirmed,
                                     "trade_flow": flow_confirmed, "trade_flow_score": round(flow_evidence["score"], 3) if flow_evidence["available"] else None,
                                     "trade_flow_absorption": flow_evidence.get("absorption", False),
                                     "trade_flow_carryover_weight": flow_evidence.get("carryover_weight", 0.0), "order_book": book_confirmed}
        })
        return _enforce_displayed_side_support(result, memory, now, current_support)

    if stable not in ("ABOVE", "BELOW"):
        memory.update({"side": raw, "candidate": None, "samples": 0, "last_sample": now})
        stable = raw
        stability_status, warning = "INITIAL BIAS", "NONE"
    elif raw == stable:
        memory.update({"candidate": None, "samples": 0, "last_sample": now})
    elif now - float(memory.get("last_sample") or 0) >= 3:
        if memory.get("candidate") == raw:
            memory["samples"] = int(memory.get("samples") or 0) + 1
        else:
            memory["candidate"] = raw
            memory["samples"] = 1
        memory["last_sample"] = now

    samples = int(memory.get("samples") or 0)
    confirmed = result.get("confirmed_side") == raw
    raw_score = abs(evidence)
    # Require persistence plus corroboration. Strong live path + fresh market/flow
    # confirmation can replace the old bias without waiting for a large blended score.
    # Path and swing events share chart candles; count them as one chart family.
    corroborators = sum((path_confirmed or swing_confirmed, quote_confirmed,
                         flow_confirmed or book_confirmed))
    strong_live_reversal = path_confirmed and independent_confirmed and raw_score >= 0.12
    switch = raw in ("ABOVE", "BELOW") and raw != stable and (
        (samples >= 2 and confirmed and raw_score >= 0.18)
        or (samples >= 2 and corroborators >= 3 and raw_score >= 0.16)
        or (samples >= 2 and quote_price_confirmed and consensus_flow_agrees and raw_score >= 0.20)
        or (samples >= 2 and strong_live_reversal)
        or (samples >= 3 and raw_score >= 0.40)
    )
    if switch:
        memory.update({"side": raw, "candidate": None, "samples": 0, "last_sample": now})
        stable = raw
        stability_status, warning = "REVERSAL CONFIRMED", "REVERSAL CONFIRMED"

    result.update({
        "raw_side": raw, "side": stable, "stability_status": stability_status,
        "reversal_watch": (not switch and (raw != stable or opposing_pressure >= 0.16)),
        "reversal_warning": warning, "opposing_pressure": round(opposing_pressure, 3),
        "confidence_index": confidence_index, "confidence_decay": round(decay, 1),
        "candidate_side": raw if raw != stable else None, "candidate_samples": samples,
        "reassessment_sources": {"path_1m_3m": path_confirmed, "strike_lean": strike_confirmed,
                                 "swing_structure": swing_confirmed, "kalshi_repricing": quote_confirmed,
                                 "trade_flow": flow_confirmed, "order_book": book_confirmed}
    })
    return _enforce_displayed_side_support(result, memory, now, current_support)
