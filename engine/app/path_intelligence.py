"""Path intelligence for ATLAS: route, obstacles, flow response and strike reachability.

This module interprets existing live feeds. It creates no new data sources and
keeps context diagnostics separate from directional evidence families.
"""
from math import isfinite, sqrt


def _num(value):
    try:
        value = float(value)
        return value if isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _clamp(value, low, high):
    return max(low, min(high, value))


def _side(score, threshold=0.10):
    return "UP" if score is not None and score >= threshold else (
        "DOWN" if score is not None and score <= -threshold else "NEUTRAL")


def _level_rows(price_action):
    rows = []
    for tf, read in (price_action.get("timeframes") or {}).items():
        if not isinstance(read, dict) or not read.get("ready"):
            continue
        for side in ("resistance", "support"):
            level = read.get(side)
            if not isinstance(level, dict) or _num(level.get("price")) is None:
                continue
            rows.append({
                "timeframe": tf, "side": side.upper(),
                "price": _num(level.get("price")),
                "low": _num(level.get("low")) or _num(level.get("price")),
                "high": _num(level.get("high")) or _num(level.get("price")),
                "strength": _clamp(_num(level.get("strength")) or 0.15, 0, 1),
                "touches": int(level.get("touches") or 0),
                "rejections": int(level.get("rejections") or 0),
                "failed_breakouts": int(level.get("failed_breakouts") or 0),
                "volume_confirmed_rejections": int(level.get("volume_confirmed_rejections") or 0),
                "age_candles": _num(level.get("last_touch_age_candles")),
                "age_minutes": ((_num(level.get("last_touch_age_candles")) or 0) *
                                {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "1h": 60}.get(tf, 1))
                               if _num(level.get("last_touch_age_candles")) is not None else None,
                "status": str(level.get("status") or "ACTIVE"),
                "quality": str(level.get("quality") or "UNSPECIFIED"),
            })
    return rows


def _best_level(rows, side, spot, atr):
    # Keep a zone active while spot is inside it. Excluding intersecting zones
    # made resistance/support vanish exactly when price was testing the level.
    candidates = [x for x in rows if x["side"] == side and
                  ((x["high"] >= spot) if side == "RESISTANCE" else (x["low"] <= spot))]
    if not candidates:
        return None
    def rank(item):
        distance = max(0.0, item["low"] - spot) if side == "RESISTANCE" else max(0.0, spot - item["high"])
        age_minutes = item.get("age_minutes")
        freshness = .60 if age_minutes is None else 1.0 if age_minutes <= 8 else .72 if age_minutes <= 24 else .45
        confluence = sum(1 for other in candidates if abs(other["price"] - item["price"]) <= max(atr * .30, spot * .00008))
        quality_bonus = .08 if "CONFIRMED" in item["quality"] else 0
        return (distance / max(atr, spot * .00005, 1e-9)) - item["strength"] * .12 - freshness * .05 - min(confluence, 4) * .025 - quality_bonus
    return min(candidates, key=rank)


def _flow_read(flow):
    flow = flow or {}
    windows = flow.get("windows") or {}
    samples = []
    for name in ("15s", "30s", "1m", "3m", "5m"):
        item = windows.get(name) or {}
        delta = _num(item.get("delta"))
        if item.get("available") and delta is not None:
            samples.append((name, _clamp(delta, -1, 1)))
    if not samples:
        return {"available": False, "status": "FLOW WARMING", "persistence": None,
                "direction": "NEUTRAL", "adjusted_score": _num(flow.get("score")) or 0.0,
                "absorption": False, "price_response": "UNAVAILABLE",
                "detail": "Not enough fresh multi-window aggressor flow to assess persistence."}
    values = [value for _, value in samples]
    base = _num(flow.get("score"))
    base = _clamp(base if base is not None else sum(values) / len(values), -1, 1)
    direction = _side(sum(values) / len(values), .08)
    aligned = sum(1 for value in values if value * (1 if direction == "UP" else -1) > .05) if direction != "NEUTRAL" else 0
    persistence = aligned / len(values)
    reaction = _num(flow.get("price_reaction_immediate_bps"))
    if reaction is None:
        reaction = _num(flow.get("price_reaction_1m_bps"))
    price_direction = _side(reaction, .75) if reaction is not None else "NEUTRAL"
    absorption = bool(direction != "NEUTRAL" and price_direction not in ("NEUTRAL", direction))
    confirmed = bool(direction != "NEUTRAL" and price_direction == direction)
    if absorption:
        adjusted = base * .62
        status = "AGGRESSION ABSORBED"
        response = "PRICE MOVED AGAINST AGGRESSOR FLOW"
    elif confirmed and persistence >= .60:
        adjusted = _clamp(base * 1.08, -1, 1)
        status = "PERSISTENT FLOW · PRICE CONFIRMED"
        response = "PRICE RESPONDED WITH AGGRESSORS"
    elif persistence >= .60:
        adjusted = base * .90
        status = "PERSISTENT FLOW · PRICE NOT CONFIRMED"
        response = "PRICE RESPONSE MUTED"
    else:
        adjusted = base * .72
        status = "MIXED / FADING FLOW"
        response = "NO RELIABLE PRICE CONFIRMATION"
    return {
        "available": True, "status": status, "direction": direction,
        "persistence": round(persistence, 2), "windows": [name for name, _ in samples],
        "adjusted_score": round(adjusted, 3), "raw_score": round(base, 3),
        "absorption": absorption, "price_confirmed": confirmed,
        "price_response": response, "reaction_bps": reaction,
        "detail": f"{aligned}/{len(samples)} available windows agree; price response: {response.lower()}.",
    }


def build_path_intelligence(frames, completed_rows, price_action, flow, market,
                            spot, seconds_remaining=None, advanced_evidence=None,
                            settlement_prediction=None, book=None):
    frames, completed_rows = frames or {}, completed_rows or {}
    price_action, market = price_action or {}, market or {}
    advanced_evidence = advanced_evidence or {}
    spot = _num(spot)
    if spot is None or spot <= 0:
        return {"available": False, "status": "WAITING FOR LIVE SPOT"}
    one = frames.get("1m") or {}
    atr = _num(one.get("atr")) or spot * .0001
    atr = max(atr, spot * .00003)
    seconds = max(0.0, _num(seconds_remaining if seconds_remaining is not None else market.get("seconds_remaining")) or 0.0)
    score = _num(price_action.get("continuation_score")) or 0.0
    direction = _side(score, .10)
    levels = _level_rows(price_action)
    resistance = _best_level(levels, "RESISTANCE", spot, atr)
    support = _best_level(levels, "SUPPORT", spot, atr)

    def enrich(level):
        if not level:
            return None
        distance = max(0.0, level["low"] - spot) if level["side"] == "RESISTANCE" else max(0.0, spot - level["high"])
        near = [x for x in levels if x["side"] == level["side"] and
                abs(x["price"] - level["price"]) <= max(atr * .30, spot * .00008)]
        level = dict(level)
        level.update({
            "distance": round(distance, 2),
            "distance_atr": round(distance / atr, 2),
            "confluence_timeframes": sorted(set(x["timeframe"] for x in near)),
            "confluence_count": len(set(x["timeframe"] for x in near)),
            "age_minutes": round(level["age_minutes"], 1) if level.get("age_minutes") is not None else None,
            "freshness": "UNTESTED" if level["age_minutes"] is None else
                         "FRESH" if level["age_minutes"] <= 8 else
                         "AGING" if level["age_minutes"] <= 24 else "OLD",
        })
        return level

    resistance, support = enrich(resistance), enrich(support)
    flow_read = _flow_read(flow)
    book = book or {}
    depth_context = book.get("depth_replenishment") or {"available": False, "status": "L2 DEPTH HISTORY WARMING", "note": "Waiting for repeated fresh Coinbase L2 snapshots."}
    regime = advanced_evidence.get("volatility_regime") or {}
    vol_ratio = _num(regime.get("realized_vol_ratio"))
    regime_name = str(regime.get("regime") or "TRANSITION / MIXED")
    vol_multiplier = 1.0
    if "EXPANSION" in regime_name:
        vol_multiplier = 1.12
    elif "COMPRESSION" in regime_name:
        vol_multiplier = .78
    elif "RANGING" in regime_name:
        vol_multiplier = .88
    remaining_move = atr * sqrt(max(seconds, 1.0) / 60.0) * vol_multiplier if seconds > 0 else 0.0
    strike = _num(market.get("floor_strike"))
    strike_distance = abs(strike - spot) if strike is not None and strike > 0 else None
    settlement_side = str((settlement_prediction or {}).get("side") or "").upper()
    spot_position = ("ABOVE" if spot >= strike else "BELOW") if strike is not None and strike > 0 else "UNAVAILABLE"
    already_on_target_side = settlement_side in ("ABOVE", "BELOW") and spot_position == settlement_side
    required_direction = ("UP" if settlement_side == "ABOVE" else "DOWN") if settlement_side in ("ABOVE", "BELOW") and not already_on_target_side else None
    distance_to_target = (max(0.0, strike - spot) if settlement_side == "ABOVE" else
                          max(0.0, spot - strike) if settlement_side == "BELOW" else strike_distance)
    reach_ratio = distance_to_target / remaining_move if distance_to_target is not None and remaining_move > 0 else None
    if strike_distance is None or remaining_move <= 0:
        reach_status = "WAITING FOR PUBLISHED STRIKE / TIME"
    elif already_on_target_side and direction in ("UP", "DOWN") and direction != settlement_side:
        reach_status = "ON TARGET SIDE — CUSHION UNDER PRESSURE"
    elif already_on_target_side:
        reach_status = "ON TARGET SIDE — HOLD / DEFEND"
    elif required_direction and direction in ("UP", "DOWN") and direction != required_direction:
        reach_status = "PATH OPPOSES REQUIRED STRIKE RECOVERY"
    elif reach_ratio is None:
        reach_status = "VOLATILITY HISTORY WARMING"
    elif reach_ratio <= .65:
        reach_status = "WITHIN VOLATILITY ENVELOPE"
    elif reach_ratio <= 1.0:
        reach_status = "NEAR EDGE OF VOLATILITY ENVELOPE"
    elif reach_ratio <= 1.5:
        reach_status = "STRETCHED — NEEDS EXPANSION"
    else:
        reach_status = "DISTANT — LOW VOLATILITY REACHABILITY"
    obstacle = None
    if direction == "UP" and resistance and not resistance["status"].startswith("BREAKOUT ACCEPTED"):
        obstacle = resistance
    elif direction == "DOWN" and support and not support["status"].startswith("BREAKOUT ACCEPTED"):
        obstacle = support
    obstacle_distance = obstacle.get("distance") if obstacle else None
    obstacle_relevant = bool(obstacle and obstacle_distance is not None and obstacle_distance <= max(remaining_move, atr * .75))
    pa_obstacle = price_action.get("obstacle_context") or {}
    breakout_status = str(pa_obstacle.get("status") or "")
    if obstacle_relevant:
        obstacle_status = ("BREAKOUT / RETEST ACCEPTED" if obstacle["status"].startswith("BREAKOUT ACCEPTED")
                           else "NEARBY RESISTANCE BLOCKS UPSIDE" if obstacle["side"] == "RESISTANCE"
                           else "NEARBY SUPPORT BLOCKS DOWNSIDE")
    elif "RETEST PENDING" in breakout_status:
        obstacle_status = "BREAKOUT / BREAKDOWN — RETEST PENDING"
    elif "BREAKOUT ACCEPTED" in breakout_status:
        obstacle_status = "BREAKOUT ACCEPTED / RETEST HELD"
    else:
        obstacle_status = "NO NEAR-TERM ACTIVE OBSTACLE"
    path_friction = 0.0
    if obstacle_relevant and obstacle:
        freshness = 1.0 if obstacle["freshness"] == "FRESH" else .72 if obstacle["freshness"] == "AGING" else .45
        path_friction = _clamp(obstacle["strength"] * freshness *
                               (1.0 - min(1.0, obstacle_distance / max(remaining_move, atr, 1e-9))), 0, .85)
    adjusted_path_score = score
    if direction == "UP":
        adjusted_path_score -= path_friction * .10
    elif direction == "DOWN":
        adjusted_path_score += path_friction * .10
    next_level = resistance if direction == "UP" else support if direction == "DOWN" else (
        resistance if resistance and (not support or resistance["distance"] <= support["distance"]) else support)
    fvg = ((price_action.get("nearest_fvg") or {}).get("nearest_active") or {})
    fvg_target = None
    if not next_level and fvg:
        fvg_mid = ((_num(fvg.get("low")) or spot) + (_num(fvg.get("high")) or spot)) / 2
        if (direction == "UP" and fvg_mid > spot) or (direction == "DOWN" and fvg_mid < spot):
            fvg_target = {"side": "FVG", "price": round(fvg_mid, 2),
                          "distance": round(abs(fvg_mid - spot), 2),
                          "timeframe": (price_action.get("nearest_fvg") or {}).get("timeframe")}
    invalidation = support if direction == "UP" else resistance if direction == "DOWN" else None
    if obstacle_relevant and obstacle:
        path_status = "OBSTRUCTED — ACCEPTANCE REQUIRED"
    elif direction == "NEUTRAL":
        path_status = "NO CLEAR DIRECTIONAL PATH"
    elif flow_read["absorption"] and flow_read["direction"] == direction:
        path_status = "DIRECTIONAL FLOW IS BEING ABSORBED"
    elif reach_status.startswith("PATH OPPOSES") or reach_status.startswith("ON TARGET SIDE — CUSHION"):
        path_status = reach_status
    elif reach_status.startswith("DISTANT") or reach_status.startswith("STRETCHED"):
        path_status = "DIRECTIONAL LEAN — STRIKE PATH IS STRETCHED"
    else:
        path_status = "CLEARER PATH — CONTINUATION STILL NEEDS CONFIRMATION"
    quote = (market.get("contract_quotes") or {})
    quote_age = None
    try:
        import time
        quote_age = time.time() - float(quote.get("updated") or 0)
    except (TypeError, ValueError):
        pass
    quote_side = None
    if quote.get("available") and quote_age is not None and 0 <= quote_age <= 20:
        ub, ua = _num(quote.get("up_bid")), _num(quote.get("up_ask"))
        db, da = _num(quote.get("down_bid")), _num(quote.get("down_ask"))
        if None not in (ub, ua, db, da) and ub <= ua and db <= da:
            quote_side = _side(((ub + ua) / 2) - ((db + da) / 2), .08)
    settlement_side = str((settlement_prediction or {}).get("side") or "WAIT")
    conflicts = []
    if settlement_side in ("ABOVE", "BELOW") and direction != "NEUTRAL":
        expected = "UP" if settlement_side == "ABOVE" else "DOWN"
        if direction != expected:
            conflicts.append("SETTLEMENT VS IMMEDIATE CHART PATH")
    if direction != "NEUTRAL" and flow_read["available"] and flow_read["direction"] not in ("NEUTRAL", direction):
        conflicts.append("CHART PATH VS SPOT FLOW")
    if quote_side and direction != "NEUTRAL" and quote_side != direction:
        conflicts.append("CHART PATH VS KALSHI PRICING")
    if obstacle_relevant:
        conflicts.append("DIRECTIONAL PATH VS NEARBY STRUCTURE")
    return {
        "available": True, "status": path_status, "direction": direction,
        "technical_path_score": round(score, 3), "obstacle_adjusted_path_score": round(adjusted_path_score, 3),
        "path_friction": round(path_friction, 3), "obstacle": obstacle_status,
        "obstacle_level": obstacle if obstacle_relevant else None,
        "next_destination": ({"side": next_level["side"], "price": next_level["price"],
                              "distance": next_level["distance"], "timeframe": next_level["timeframe"],
                              "confluence_count": next_level["confluence_count"]} if next_level else fvg_target),
        "breakout_acceptance": obstacle_status,
        "invalidation_level": ({"side": invalidation["side"], "price": invalidation["price"],
                                "timeframe": invalidation["timeframe"]} if invalidation else None),
        "resistance": resistance, "support": support,
        "flow_interpretation": flow_read,
        "book_depth_context": depth_context,
        "strike_reachability": {
            "available": strike_distance is not None and remaining_move > 0,
            "strike": strike, "spot": round(spot, 2),
            "distance": round(strike_distance, 2) if strike_distance is not None else None,
            "distance_to_target": round(distance_to_target, 2) if distance_to_target is not None else None,
            "spot_position": spot_position, "settlement_side": settlement_side or "UNAVAILABLE",
            "already_on_target_side": already_on_target_side,
            "required_direction": required_direction,
            "estimated_remaining_move": round(remaining_move, 2),
            "distance_to_move_ratio": round(reach_ratio, 2) if reach_ratio is not None else None,
            "status": reach_status, "volatility_regime": regime_name,
            "volatility_multiplier": vol_multiplier,
            "note": "A volatility envelope is a distance yardstick, not a probability or guarantee.",
        },
        "conflicts": conflicts,
        "conflict_status": "CONFLICTS PRESENT" if conflicts else "NO MAJOR CROSS-FAMILY CONFLICT",
        "decision_separation": {
            "settlement": settlement_side,
            "immediate_path": direction,
            "entry_timing": "SEE EARLY SIGNAL / MICRO TIMEFRAMES",
            "note": "These answer different questions and are allowed to disagree; the path read does not silently replace settlement direction.",
        },
        "method_note": "Price path, structure and flow-response diagnostics reuse existing candle, spot-trade and quote feeds. Correlated inputs are not added as independent evidence families.",
    }



def build_entry_timing_intelligence(early_signal, micro_timeframes, path_intelligence, quote_momentum=None):
    """Explain short-horizon entry timing without gating trades or changing settlement."""
    early_signal = early_signal or {}
    micro_timeframes = micro_timeframes or {}
    path_intelligence = path_intelligence or {}
    quote_momentum = quote_momentum or {}
    direction = str(early_signal.get("direction") or "NEUTRAL").upper()
    tfs = micro_timeframes.get("timeframes") or {}
    m15 = tfs.get("15s") or {}
    m30 = tfs.get("30s") or {}
    d15 = str(m15.get("direction") or "NEUTRAL").upper()
    d30 = str(m30.get("direction") or "NEUTRAL").upper()
    flow = path_intelligence.get("flow_interpretation") or {}
    obstacle = path_intelligence.get("obstacle_level") or {}
    obstacle_blocks = bool(obstacle and (
        (direction == "UP" and obstacle.get("side") == "RESISTANCE") or
        (direction == "DOWN" and obstacle.get("side") == "SUPPORT")))
    aligned_15 = direction in ("UP", "DOWN") and d15 == direction
    aligned_30 = direction in ("UP", "DOWN") and d30 == direction
    micro_conflict = direction in ("UP", "DOWN") and (
        d15 not in ("NEUTRAL", direction) or d30 not in ("NEUTRAL", direction))
    flow_confirmed = bool(flow.get("available") and flow.get("direction") == direction
                          and flow.get("price_confirmed") and (flow.get("persistence") or 0) >= .60)
    absorption = bool(flow.get("absorption") and flow.get("direction") == direction)
    quote_fresh = bool(quote_momentum.get("price_available") and
                       _num(quote_momentum.get("quote_age_seconds")) is not None and
                       0 <= _num(quote_momentum.get("quote_age_seconds")) <= 20)
    score = 0
    if early_signal.get("available") and direction in ("UP", "DOWN"):
        score += 25
    if aligned_15:
        score += 15
    if aligned_30:
        score += 20
    if flow_confirmed:
        score += 20
    if quote_fresh:
        score += 5
    if obstacle_blocks:
        score -= 18
    if absorption:
        score -= 20
    if micro_conflict:
        score -= 15
    score = int(_clamp(score, 0, 100))
    if direction not in ("UP", "DOWN") or not early_signal.get("available"):
        status = "NO CLEAR EARLY DIRECTION"
    elif absorption:
        status = "FLOW ABSORPTION — WAIT FOR PRICE RESPONSE"
    elif obstacle_blocks:
        status = "STRUCTURE OBSTACLE — WATCH ACCEPTANCE"
    elif micro_conflict:
        status = "MICRO-TIMEFRAME CONFLICT"
    elif aligned_15 and aligned_30 and flow_confirmed:
        status = "MULTI-SPEED + FLOW CONFIRMATION"
    elif aligned_15 and not aligned_30:
        status = "EARLY PRESSURE — 30S CONFIRMATION PENDING"
    elif aligned_15 or aligned_30:
        status = "PARTIAL MICRO CONFIRMATION"
    else:
        status = "EARLY DIRECTION — CONFIRMATION LIMITED"
    return {
        "available": direction in ("UP", "DOWN") and bool(early_signal.get("available")),
        "direction": direction, "status": status, "quality_index": score,
        "micro_15s": d15, "micro_30s": d30,
        "micro_aligned": bool(aligned_15 and aligned_30),
        "flow_confirmed": flow_confirmed, "flow_absorption": absorption,
        "structure_obstacle": obstacle_blocks, "fresh_kalshi_repricing": quote_fresh,
        "note": "Entry timing is a diagnostic, not an instruction or trade gate. 15s warns, 30s checks persistence, 1m remains primary; this never rewrites settlement direction.",
    }
