"""Cross-model checks for the ATLAS BTC 15-minute intelligence stack.

This layer explains agreement and disagreement without treating correlated
models as independent votes or silently rewriting their forecasts.
"""
from math import isfinite
import time


def _direction(value):
    value = str(value or "").upper()
    if value in ("UP", "ABOVE", "BULLISH", "BUYERS", "UPTREND"):
        return "UP"
    if value in ("DOWN", "BELOW", "BEARISH", "SELLERS", "DOWNTREND"):
        return "DOWN"
    return None


def _usable(value):
    try:
        return value is not None and isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _score_direction(value, threshold=0.08):
    if not _usable(value):
        return None
    score = float(value)
    return "UP" if score >= threshold else "DOWN" if score <= -threshold else None


def build_cross_intelligence(state, frames, flow, market, book=None):
    state = state or {}
    frames = frames or {}
    flow = flow or {}
    market = market or {}
    book = book or {}
    pred = state.get("kalshi_prediction") or {}
    strike = state.get("strike_technical_lean") or {}
    early = state.get("early_directional_signal") or {}
    momentum = state.get("momentum_intelligence") or {}
    path = state.get("market_path_forecast") or {}
    price_action = state.get("price_action_intelligence") or {}

    target = _direction(pred.get("side")) if pred.get("available") else None
    sources = []

    def add(name, group, direction, available=True, detail="", quality="LIVE"):
        direction = _direction(direction)
        if available and direction:
            sources.append({"name": name, "group": group, "direction": direction,
                            "detail": detail, "quality": quality})

    technical_direction = _score_direction(state.get("technical_directional_score"))
    add("Multi-timeframe BTC technical trend", "chart_structure", technical_direction,
        technical_direction is not None,
        "Chart-only multi-timeframe score; excludes spot-flow, Kalshi-price and order-book votes.")
    add("Fast RSI / MACD momentum", "chart_structure", momentum.get("direction"),
        bool(momentum.get("available")),
        momentum.get("note") or "1m-led RSI / MACD momentum diagnostic.")
    flow_side = flow.get("side")
    add("BTC spot aggressor flow", "spot_microstructure", flow_side,
        bool(flow.get("available")) and int(flow.get("venues_live") or 0) >= 1,
        flow.get("acceleration") or flow.get("method") or "Classified spot taker flow.")
    book_imbalance = float(book.get("imbalance")) if _usable(book.get("imbalance")) else None
    book_direction = ("UP" if book_imbalance >= 0.08 else
                      "DOWN" if book_imbalance <= -0.08 else None) if book_imbalance is not None else None
    add("Coinbase L2 depth imbalance", "spot_microstructure", book_direction,
        bool(book.get("available")) and book_direction is not None,
        "Live Coinbase bid/ask depth imbalance; grouped with spot trades as related microstructure evidence.")
    path_direction = _score_direction(path.get("technical_score"))
    add("Market path chart component", "chart_structure", path_direction,
        bool(path.get("available")) and path_direction is not None,
        "Chart-only path score; spot flow and Kalshi repricing are excluded here.")
    pa_direction = price_action.get("direction")
    add("Completed-candle price action", "chart_structure", pa_direction,
        bool(price_action.get("available")),
        price_action.get("summary") or "Completed candle structure.")

    # Fresh paired Kalshi quotes are an independent market-pricing lens.
    # Reject stale, crossed, incomplete or excessively wide markets.
    quotes = market.get("contract_quotes") or {}
    quote_direction = None
    quote_detail = "Kalshi contract pricing unavailable or stale."
    try:
        age = time.time() - float(quotes.get("updated") or 0)
        values = [quotes.get(k) for k in ("up_bid", "up_ask", "down_bid", "down_ask")]
        if (quotes.get("available") and not market.get("quote_stale") and 0 <= age <= 20
                and all(_usable(v) for v in values)):
            ub, ua, db, da = map(float, values)
            if (0 <= ub <= ua <= 1 and 0 <= db <= da <= 1
                    and ua - ub <= 0.30 and da - db <= 0.30):
                up_mid, down_mid = (ub + ua) / 2, (db + da) / 2
                quote_score = (up_mid - down_mid) * 1.5
                quote_direction = "UP" if quote_score >= 0.10 else "DOWN" if quote_score <= -0.10 else None
                quote_detail = f"Fresh paired UP/DOWN midpoints {up_mid:.3f}/{down_mid:.3f}; {age:.1f}s old."
            else:
                quote_detail = "Kalshi quotes crossed or wider than the 30¢ quality limit."
        elif quotes.get("available"):
            quote_detail = "Kalshi quotes incomplete or older than 20 seconds."
    except (TypeError, ValueError):
        quote_detail = "Kalshi quote data is malformed."
    add("Kalshi contract pricing", "kalshi_pricing", quote_direction,
        quote_direction is not None, quote_detail)

    signal_intel = state.get("signal_intelligence") or {}
    structure = signal_intel.get("structure") or {}
    structure_direction = _direction(structure.get("trend"))
    add("15m swing structure", "chart_structure", structure_direction,
        bool(structure.get("trend") in ("UPTREND", "DOWNTREND")),
        structure.get("detail") or "Confirmed 15-minute swing structure.")

    # All chart-derived sources share one family; only spot flow and Kalshi
    # contract pricing are counted as separate evidence groups.
    group_rows = {}
    for row in sources:
        group_rows.setdefault(row["group"], []).append(row)
    group_directions = {}
    mixed_groups = []
    for group, rows in group_rows.items():
        ups = sum(1 for row in rows if row["direction"] == "UP")
        downs = sum(1 for row in rows if row["direction"] == "DOWN")
        if ups > downs:
            group_directions[group] = "UP"
        elif downs > ups:
            group_directions[group] = "DOWN"
        else:
            mixed_groups.append(group)

    support_groups = [g for g, d in group_directions.items() if target and d == target]
    oppose_groups = [g for g, d in group_directions.items() if target and d != target]
    considered = len(group_directions)
    agreement = round(100 * len(support_groups) / considered) if considered else None
    conflict = bool(target and oppose_groups)
    status = ("NO SETTLEMENT CALL" if not target else
              "STRONG AGREEMENT" if considered >= 3 and len(support_groups) >= 3 and not conflict else
              "NO SUPPORT — OPPOSING EVIDENCE" if oppose_groups and not support_groups else
              "MIXED EVIDENCE" if conflict else
              "INTERNALLY MIXED / UNCONFIRMED" if not considered and mixed_groups else
              "PARTIAL AGREEMENT" if support_groups else "NO INDEPENDENT CONFIRMATION")

    # Display only sources aligned with their evidence family's winning direction.
    support_names = [row["name"] for row in sources
                     if target and group_directions.get(row["group"]) == target
                     and row["direction"] == target]
    oppose_names = [row["name"] for row in sources
                    if target and group_directions.get(row["group"]) not in (None, target)
                    and row["direction"] == group_directions.get(row["group"])]
    if not target:
        summary = "The settlement model has not issued an ABOVE or BELOW call. Cross-checks are informational only."
    elif oppose_groups and not support_groups:
        summary = ("The settlement call is " + target + ", but there is no supporting evidence group. " +
                   "All decisive groups currently oppose it: " + ", ".join(oppose_names) +
                   ". Treat the call as unsupported and contested; do not blindly flip.")
    elif conflict:
        summary = ("The settlement call is " + target + ", but " +
                   ", ".join(oppose_names) +
                   " currently point the other way. Treat this as a live disagreement, not a reason to blindly flip.")
    elif support_names:
        summary = ("The settlement call is " + target + ". Current supporting groups: " +
                   ", ".join(support_names) +
                   ". Agreement is descriptive and is not a calibrated win probability.")
    else:
        summary = "The settlement call has no independently aligned live confirmation yet."
    if target and mixed_groups:
        summary += " Internally tied chart evidence is excluded from the agreement index."

    warnings = []
    if not flow.get("available"):
        warnings.append("Spot-flow feed unavailable; no flow confirmation counted.")
    elif int(flow.get("venues_live") or 0) < 2:
        warnings.append("Spot flow has limited venue coverage; treat it as lower quality.")
    if not book.get("available"):
        warnings.append("Coinbase L2 order book unavailable; no depth confirmation counted.")
    if market.get("stale"):
        warnings.append("Kalshi market discovery is stale; using the last verified open market.")
    if not frames.get("15m", {}).get("ready"):
        warnings.append("15-minute candle history is not fully ready.")
    if not frames.get("1h", {}).get("ready"):
        warnings.append("1-hour context is not fully ready.")
    if signal_intel.get("calibration", {}).get("status") == "NOT CALIBRATED":
        warnings.append("Signal reliability is not yet historically calibrated; no learned weights are applied.")

    strike_direction = _direction(strike.get("side")) if strike.get("available") else None
    early_direction = _direction(early.get("direction")) if early.get("available") else None
    checks = {
        "settlement": {"direction": target or "WAIT", "agreement": agreement,
                       "supporting_groups": support_groups, "opposing_groups": oppose_groups},
        "strike": {"direction": strike_direction or "WAIT",
                   "aligned_with_settlement": bool(target and strike_direction == target) if strike_direction else None,
                   "note": "Strike lens shares underlying inputs with settlement; it is a cross-check, not an independent vote."},
        "entry": {"direction": early_direction or "WAIT",
                  "aligned_with_settlement": bool(target and early_direction == target) if early_direction else None,
                  "note": "The entry signal is a composite timing read; it is not counted as an independent evidence vote and never auto-flips settlement."},
    }
    return {
        "available": bool(sources),
        "status": status,
        "target_side": target or "WAIT",
        "agreement_index": agreement,
        "groups_considered": considered,
        "supporting_groups": support_groups,
        "opposing_groups": oppose_groups,
        "mixed_groups": mixed_groups,
        "supporting_signals": support_names,
        "opposing_signals": oppose_names,
        "sources": sources,
        "summary": summary,
        "warnings": warnings,
        "checks": checks,
        "method_note": "Agreement groups reduce double-counting: chart trend, RSI/MACD, chart-only path, completed-candle structure and 15m swing structure are one shared-candle family. Spot flow and Kalshi contract pricing are separate families. Strike and settlement share spot/strike inputs and are not counted as independent votes. Agreement index is not a probability.",
    }
