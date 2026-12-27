"""Coordinates ATLAS specialist brains without double-counting correlated inputs.

The coordinator is a final review layer: it does not silently flip the settlement
side or reinterpret evidence scores as calibrated probabilities.
"""
from math import isfinite


def _number(value):
    try:
        value = float(value)
        return value if isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _direction(value):
    value = str(value or "").upper()
    if value in ("UP", "ABOVE", "BULLISH", "BUYERS", "UPTREND"):
        return 1.0
    if value in ("DOWN", "BELOW", "BEARISH", "SELLERS", "DOWNTREND"):
        return -1.0
    return 0.0


def _quote_score(market):
    quotes = (market or {}).get("contract_quotes") or {}
    if not quotes.get("available") or (market or {}).get("quote_stale"):
        return None, "Kalshi quotes unavailable or stale."
    try:
        import time
        age = time.time() - float(quotes.get("updated") or 0)
        if age < 0 or age > 20:
            return None, "Kalshi quotes are stale or have an invalid future timestamp."
        mids = []
        for side in ("up", "down"):
            bid, ask = _number(quotes.get(side + "_bid")), _number(quotes.get(side + "_ask"))
            if bid is not None and ask is not None:
                if bid < 0 or ask > 1 or ask < bid or ask - bid > 0.30:
                    return None, "Kalshi quote is outside binary bounds, crossed or too wide."
                mids.append((bid + ask) / 2)
            else:
                return None, "Paired UP/DOWN quotes are incomplete."
        return max(-1.0, min(1.0, (mids[0] - mids[1]) * 1.5)), "Fresh paired UP/DOWN midpoints."
    except (TypeError, ValueError):
        return None, "Kalshi quote data is invalid."


def coordinate_brains(state, flow, book, market, spot=None, advanced_evidence=None, auction_intelligence=None):
    """Combine specialist outputs into a weighted consensus review.

    Chart trend, RSI/MACD momentum and chart-only path share candle inputs, so
    they are deliberately collapsed into one chart family. Strike is a separate lens
    but is discounted because it shares spot/strike inputs with settlement.
    """
    state = state or {}
    flow = flow or {}
    book = book or {}
    market = market or {}
    advanced_evidence = advanced_evidence or {}
    auction_intelligence = auction_intelligence or state.get("auction_intelligence") or {}
    prediction = state.get("kalshi_prediction") or {}
    strike = state.get("strike_technical_lean") or {}
    momentum = state.get("momentum_intelligence") or {}
    path = state.get("market_path_forecast") or {}
    settlement = prediction.get("side")
    target = _direction(settlement)
    if not prediction.get("available") or not target:
        return {
            "available": False, "status": "WAITING FOR SETTLEMENT CALL",
            "settlement_side": settlement or "WAIT", "agreement_index": None,
            "supporting_brains": [], "opposing_brains": [],
            "families": [], "summary": "No directional settlement call is available to coordinate.",
            "method_note": "Consensus is an evidence-alignment diagnostic, not a settlement probability.",
        }

    chart_parts = []
    broad = _number(state.get("technical_directional_score"))
    if broad is not None:
        chart_parts.append((max(-1.0, min(1.0, broad)), 0.55, "Multi-timeframe BTC technical lean"))
    path_score = _number(path.get("technical_score")) if path.get("available") else None
    if path_score is not None:
        chart_parts.append((max(-1.0, min(1.0, path_score)), 0.30, "Chart-only market path"))
    momentum_score = _number(momentum.get("score")) if momentum.get("available") else None
    if momentum_score is not None:
        chart_parts.append((max(-1.0, min(1.0, momentum_score)), 0.15, "1m-led RSI / MACD momentum"))
    # Statistical context is already blended into technical_directional_score
    # by main.snapshot(); adding it here again would double-count the same input.
    families = []
    if chart_parts:
        total = sum(weight for _, weight, _ in chart_parts)
        score = sum(value * weight for value, weight, _ in chart_parts) / total
        families.append({"name": "Chart direction & timing", "score": round(score, 3),
                         "weight": 0.40, "sources": [name for _, _, name in chart_parts],
                         "detail": "Trend, fast momentum and chart-only path are combined as one family. Rolling return statistics are already folded into the technical lean upstream."})

    strike_side = _direction(strike.get("side")) if strike.get("available") else 0.0
    strike_strength = _number(strike.get("strength"))
    strike_score = (strike_side * max(0.0, min(1.0, ((strike_strength or 50.0) - 50.0) / 50.0))
                    if strike_side else None)
    if strike_score is not None:
        families.append({"name": "Strike-relative technical lean", "score": round(strike_score, 3),
                         "weight": 0.15, "sources": ["Strike brain"],
                         "detail": "Discounted cross-check; it shares spot and strike inputs with settlement."})

    # Trade flow and Coinbase L2 are related spot-microstructure evidence.
    # Blend them into one family so the same venue is not counted twice.
    micro_parts = []
    flow_score = _number(flow.get("score")) if flow.get("available") else None
    if flow_score is not None:
        micro_parts.append((max(-1.0, min(1.0, flow_score)), 0.75, "Cross-venue spot aggressor flow"))
    book_imbalance = _number(book.get("imbalance")) if book.get("available") else None
    if book_imbalance is not None:
        micro_parts.append((max(-1.0, min(1.0, book_imbalance * 3.0)), 0.25, "Coinbase L2 depth imbalance"))
    venue_price = advanced_evidence.get("cross_exchange_price") or {}
    venue_score = _number(venue_price.get("score")) if venue_price.get("available") else None
    if venue_score is not None:
        micro_parts.append((max(-1.0, min(1.0, venue_score)), 0.20, "Cross-exchange spot price agreement"))
    if micro_parts:
        micro_score = sum(value * weight for value, weight, _ in micro_parts) / sum(weight for _, weight, _ in micro_parts)
        families.append({"name": "Spot microstructure", "score": round(micro_score, 3),
                         "weight": 0.25, "sources": [name for _, _, name in micro_parts],
                         "detail": "Spot taker flow, cross-exchange price agreement and Coinbase order-book depth are combined as one related market-participation family."})

    quote_score, quote_detail = _quote_score(market)
    if quote_score is not None:
        families.append({"name": "Kalshi market pricing", "score": round(quote_score, 3),
                         "weight": 0.20, "sources": ["Fresh paired contract midpoints"],
                         "detail": quote_detail})

    # Strike/clock context uses live spot, published strike, remaining time and 1m ATR.
    # It informs interpretation but is not counted as another directional vote.
    frames = state.get("frames") or {}
    one_minute = frames.get("1m") or {}
    strike_price = _number(market.get("floor_strike"))
    spot_price = _number(spot if spot is not None else state.get("price"))
    seconds_remaining = max(0.0, _number(market.get("seconds_remaining")) or 0.0)
    atr_1m = _number(one_minute.get("atr"))
    strike_context = {"available": False, "spot": spot_price, "strike": strike_price,
        "seconds_remaining": round(seconds_remaining), "spot_position": "UNAVAILABLE",
        "distance": None, "estimated_remaining_move": None, "distance_in_atr": None,
        "settlement_position_matches_call": None, "status": "WAITING FOR LIVE STRIKE / 1M VOLATILITY",
        "note": "1m ATR and remaining-time range is context, not a probability."}
    if spot_price is not None and strike_price is not None and strike_price > 0:
        distance = spot_price - strike_price
        expected = atr_1m * (max(seconds_remaining, 1.0) / 60.0) ** 0.5 if atr_1m and atr_1m > 0 and seconds_remaining > 0 else None
        distance_atr = abs(distance) / atr_1m if atr_1m and atr_1m > 0 else None
        position = "ABOVE" if distance >= 0 else "BELOW"
        matches = position == settlement if settlement in ("ABOVE", "BELOW") else None
        status = "1M VOLATILITY WARMING" if expected is None else "STRIKE WITHIN ESTIMATED REMAINING MOVE" if abs(distance) <= expected else "STRIKE OUTSIDE ESTIMATED REMAINING MOVE"
        strike_context = {"available": True, "spot": round(spot_price, 2), "strike": round(strike_price, 2),
            "seconds_remaining": round(seconds_remaining), "spot_position": position, "distance": round(distance, 2),
            "estimated_remaining_move": round(expected, 2) if expected is not None else None,
            "distance_in_atr": round(distance_atr, 3) if distance_atr is not None else None,
            "settlement_position_matches_call": matches, "status": status,
            "note": "Remaining move envelope uses 1m ATR scaled by square-root time; it is a volatility yardstick, not a probability or guarantee."}
    # Auction profile is a location/acceptance modifier, not another vote:
    # it is derived from the same spot execution universe as microstructure.
    auction_adjustment = 0
    auction_status = str(auction_intelligence.get("status") or "UNAVAILABLE")
    auction_quality = str(auction_intelligence.get("data_quality") or "THIN")
    round_profile = auction_intelligence.get("round") or {}
    auction_conflict = False
    if auction_intelligence.get("available") and auction_quality == "USABLE" and round_profile.get("available"):
        if target > 0:
            auction_adjustment = 2 if auction_intelligence.get("acceptance_above") else (
                -4 if auction_intelligence.get("acceptance_below") else
                -2 if "TESTING BELOW VALUE" in auction_status else
                -1 if round_profile.get("location") == "BELOW VALUE" else 0)
        else:
            auction_adjustment = 2 if auction_intelligence.get("acceptance_below") else (
                -4 if auction_intelligence.get("acceptance_above") else
                -2 if "TESTING ABOVE VALUE" in auction_status else
                -1 if round_profile.get("location") == "ABOVE VALUE" else 0)
        auction_conflict = auction_adjustment <= -3

    total_weight = sum(row["weight"] for row in families)
    if total_weight <= 0:
        return {"available": False, "status": "INSUFFICIENT LIVE BRAINS",
                "settlement_side": settlement, "agreement_index": None,
                "supporting_brains": [], "opposing_brains": [], "families": families,
                "summary": "Not enough independent live evidence to review the settlement call.",
                "strike_settlement_context": strike_context,
                "method_note": "Consensus is an evidence-alignment diagnostic, not a settlement probability."}

    consensus = sum(row["score"] * row["weight"] for row in families) / total_weight
    aligned = [row["name"] for row in families if row["score"] * target >= 0.15]
    opposing = [row["name"] for row in families if row["score"] * target <= -0.15]
    neutral = [row["name"] for row in families if abs(row["score"]) < 0.15]
    aligned_weight = sum(row["weight"] for row in families if row["score"] * target >= 0.15)
    opposing_weight = sum(row["weight"] for row in families if row["score"] * target <= -0.15)
    agreement = round(100 * aligned_weight / total_weight)
    opposition = round(100 * opposing_weight / total_weight)
    if not aligned and opposing:
        status = "NO SUPPORT — OPPOSING EVIDENCE"
    elif len(opposing) >= 2 or opposition >= 40:
        status = "MAJOR BRAIN CONFLICT"
    elif opposing:
        status = "MIXED — OPPOSING EVIDENCE"
    elif len(aligned) >= 3:
        status = "STRONG CROSS-BRAIN AGREEMENT"
    elif aligned:
        status = "PARTIAL AGREEMENT"
    else:
        status = "WEAK / UNCONFIRMED"

    # This is a small evidence-quality adjustment, not a probability or a new vote.
    coverage = min(1.0, total_weight)
    adjustment = max(-6, min(4, round((agreement - opposition) * 0.06 * coverage) + auction_adjustment))
    reversal_watch = (not aligned and bool(opposing)) or len(opposing) >= 2 or opposition >= 40 or auction_conflict
    if not aligned and opposing:
        summary = (f"Settlement remains {settlement}, but no independent specialist family supports it. "
                   f"Opposing families: {', '.join(opposing)}. Keep the call under review; do not auto-flip.")
    elif reversal_watch:
        summary = (f"Settlement remains {settlement}, but {', '.join(opposing)} are materially opposing it. "
                   "Keep the call under reversal watch; do not auto-flip on correlated signals.")
    elif aligned:
        summary = f"Settlement is {settlement}; aligned specialists: {', '.join(aligned)}."
    else:
        summary = f"Settlement is {settlement}, but independent confirmation is limited."

    return {
        "available": True, "status": status, "settlement_side": settlement,
        "consensus_score": round(consensus, 3), "agreement_index": agreement,
        "opposition_index": opposition, "confidence_adjustment": adjustment, "evidence_coverage": round(coverage, 3),
        "reversal_watch": reversal_watch, "supporting_brains": aligned,
        "opposing_brains": opposing, "neutral_brains": neutral,
        "families": families, "summary": summary,
        "auction_context": {"status": auction_status, "data_quality": auction_quality,
            "value_migration": auction_intelligence.get("value_migration"),
            "round_profile": round_profile, "hour_profile": auction_intelligence.get("hour") or {},
            "confidence_adjustment": auction_adjustment,
            "note": "Auction profile modifies confidence only when coverage is usable; it never creates or flips a settlement side."},
        "strike_settlement_context": strike_context,
        "method_note": "Chart trend, RSI/MACD momentum and chart-only path are one shared-candle family; auction profile is a same-spot-data location/acceptance modifier rather than an independent vote; rolling return statistics are already blended into the technical lean and are not added again. Spot taker flow, cross-exchange price agreement and Coinbase L2 share one microstructure family. Volatility/regime are context only. Strike is discounted for shared spot/strike inputs. Agreement and confidence adjustment are evidence diagnostics, not calibrated probabilities.",
    }
