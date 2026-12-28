"""Unified spot + perpetual/futures BTC aggressor-pressure aggregation."""
from math import isfinite

WINDOWS = (("15s", 15), ("30s", 30), ("1m", 60), ("3m", 180),
           ("5m", 300), ("10m", 600), ("15m", 900))


def _num(value):
    try:
        result = float(value or 0.0)
        return result if isfinite(result) and result >= 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def combine(spot, derivatives):
    """Return one flow object whose notional, delta and score include both markets.

    Spot and derivatives are normalized to USD notional before this function.
    Each window is aggregated directly; overlapping horizons are only used for
    the established multi-horizon blend, never summed as if unique executions.
    """
    spot_windows = spot.get("windows") or {}
    perp_windows = derivatives.get("windows") or {}
    windows = {}
    for label, seconds in WINDOWS:
        s = spot_windows.get(label) or {}
        p = perp_windows.get(label) or {}
        buy = _num(s.get("buy_usd")) + _num(p.get("buy_usd"))
        sell = _num(s.get("sell_usd")) + _num(p.get("sell_usd"))
        total = buy + sell
        count_buy = int(s.get("buy_count") or 0) + int(p.get("buy_count") or 0)
        count_sell = int(s.get("sell_count") or 0) + int(p.get("sell_count") or 0)
        spot_cov = _num(s.get("coverage_ratio"))
        # A derivatives window with no trades is not evidence of zero coverage.
        perp_cov = _num(p.get("coverage_ratio")) if p.get("available") else 0.0
        source_covs = []
        if s.get("available"):
            source_covs.append(spot_cov)
        if p.get("available"):
            source_covs.append(perp_cov)
        coverage = sum(source_covs) / len(source_covs) if source_covs else 0.0
        raw_delta = (buy - sell) / total if total else None
        windows[label] = {
            "available": bool(total), "seconds": seconds, "buy_usd": round(buy, 2),
            "sell_usd": round(sell, 2), "total_usd": round(total, 2),
            "net_usd": round(buy - sell, 2), "buy_count": count_buy,
            "sell_count": count_sell, "trades": count_buy + count_sell,
            "buy_percent": round(buy / total * 100, 1) if total else None,
            "sell_percent": round(sell / total * 100, 1) if total else None,
            "raw_delta": round(raw_delta, 4) if raw_delta is not None else None,
            "delta": round(raw_delta * (.35 + .65 * coverage), 4) if raw_delta is not None else None,
            "coverage_ratio": round(coverage, 3),
            "coverage_status": "COMPLETE" if coverage >= .80 else "PARTIAL",
            "price_change_bps": s.get("price_change_bps"),
            "venues": s.get("venues", {}),
            "venues_live": int(s.get("venues_live") or 0) + int(p.get("venues_live") or 0),
            "spot_buy_usd": round(_num(s.get("buy_usd")), 2),
            "spot_sell_usd": round(_num(s.get("sell_usd")), 2),
            "perp_buy_usd": round(_num(p.get("buy_usd")), 2),
            "perp_sell_usd": round(_num(p.get("sell_usd")), 2),
        }

    group_weights = {
        "immediate": {"15s": .40, "30s": .30, "1m": .30},
        "short_term": {"3m": .55, "5m": .45},
        "round": {"10m": .50, "15m": .50},
    }
    groups = {}
    for name, weights in group_weights.items():
        usable = [(windows[k], w) for k, w in weights.items() if windows[k]["available"]]
        denom = sum(w for _, w in usable)
        buy = sum(x["buy_usd"] * w for x, w in usable) / denom if denom else 0.0
        sell = sum(x["sell_usd"] * w for x, w in usable) / denom if denom else 0.0
        total = buy + sell
        raw = (buy - sell) / total if total else None
        coverage = sum(x["coverage_ratio"] * w for x, w in usable) / denom if denom else 0.0
        delta = raw * (.35 + .65 * coverage) if raw is not None else None
        groups[name] = {"available": bool(usable), "buy_usd": round(buy, 2),
            "sell_usd": round(sell, 2), "total_usd": round(total, 2),
            "delta": round(delta, 4) if delta is not None else None,
            "raw_delta": round(raw, 4) if raw is not None else None,
            "buy_percent": round(buy / total * 100, 1) if total else None,
            "sell_percent": round(sell / total * 100, 1) if total else None,
            "coverage_ratio": round(coverage, 3)}

    weights = {"immediate": .45, "short_term": .35, "round": .20}
    usable_groups = [(groups[k], w) for k, w in weights.items() if groups[k]["available"]]
    denom = sum(w for _, w in usable_groups)
    buy = sum(x["buy_usd"] * w for x, w in usable_groups) / denom if denom else 0.0
    sell = sum(x["sell_usd"] * w for x, w in usable_groups) / denom if denom else 0.0
    total = buy + sell
    raw = (buy - sell) / total if total else None
    coverage = sum(x["coverage_ratio"] * w for x, w in usable_groups) / denom if denom else 0.0
    delta = raw * (.35 + .65 * coverage) if raw is not None else None

    out = dict(spot)
    out.update({
        "available": delta is not None, "windows": windows, "groups": groups,
        "delta": round(delta, 4) if delta is not None else None,
        "raw_delta": round(raw, 4) if raw is not None else None,
        "buy_percent": windows["1m"]["buy_percent"], "sell_percent": windows["1m"]["sell_percent"],
        "composite_buy_percent": round(buy / total * 100, 1) if total else None,
        "composite_sell_percent": round(sell / total * 100, 1) if total else None,
        "buy_usd": windows["1m"]["buy_usd"], "sell_usd": windows["1m"]["sell_usd"],
        "total_usd": windows["1m"]["total_usd"], "net_usd": windows["1m"]["net_usd"],
        "buy_count": windows["1m"]["buy_count"], "sell_count": windows["1m"]["sell_count"],
        "trades": windows["1m"]["trades"], "weighted_buy_usd": round(buy, 2),
        "weighted_sell_usd": round(sell, 2), "weighted_total_usd": round(total, 2),
        "score": round(max(-1, min(1, delta * 2.5)) *
                       (.55 + .45 * min(1.0, (int(spot.get("venues_live") or 0) +
                                                int(derivatives.get("venues_live") or 0)) / 3.0)), 3)
                 if delta is not None else None,
        "coverage_ratio": round(coverage, 3),
        "coverage_status": "COMPLETE" if coverage >= .80 else "PARTIAL",
        "venues_live": int(spot.get("venues_live") or 0) + int(derivatives.get("venues_live") or 0),
        "venues_total": int(spot.get("venues_total") or 0) + int(derivatives.get("venues_total") or 0),
        "spot_only": spot, "derivatives_only": derivatives,
        "market_scope": "UNIFIED SPOT + PERPETUALS / FUTURES",
        "source": "Unified normalized BTC spot and perpetual/futures aggressor executions.",
        "method": "One USD-notional buy/sell tug-of-war across spot and derivatives. Spot and derivatives remain separately inspectable; each execution is counted once in its matching rolling window.",
    })
    immediate = groups["immediate"].get("delta")
    short = groups["short_term"].get("delta")
    out["seller_takeover"] = bool(immediate is not None and short is not None and immediate <= -.20 and short <= -.05)
    out["buyer_takeover"] = bool(immediate is not None and short is not None and immediate >= .20 and short >= .05)
    out["side"] = "WAITING" if delta is None else "SELLERS" if delta <= -.12 else "BUYERS" if delta >= .12 else "BALANCED"
    out["acceleration"] = ("WAITING" if immediate is None or short is None else
                           "BUYING ACCELERATING" if immediate - short >= .15 else
                           "SELLING ACCELERATING" if immediate - short <= -.15 else "PRESSURE STABLE")
    out["acceleration_gap"] = round(immediate - short, 4) if immediate is not None and short is not None else None
    reaction = windows["1m"].get("price_change_bps")
    out["flow_price_read"] = "WAITING"
    if immediate is not None and reaction is not None:
        out["flow_price_read"] = ("BUYERS ABSORBED / PRICE NOT FOLLOWING" if immediate >= .15 and reaction <= -.75 else
            "BUYERS LIFTING PRICE" if immediate >= .15 and reaction >= .75 else
            "BUYERS LEAD · PRICE FLAT" if immediate >= .15 else
            "SELLERS ABSORBED / PRICE NOT FOLLOWING" if immediate <= -.15 and reaction >= .75 else
            "SELLERS PRESSING PRICE LOWER" if immediate <= -.15 and reaction <= -.75 else
            "SELLERS LEAD · PRICE FLAT" if immediate <= -.15 else "MIXED FLOW / PRICE RESPONSE")
    out["net_usd"] = windows["1m"]["net_usd"]
    out["venues"] = {
        **{f"spot_{k}": v for k, v in (spot.get("windows", {}).get("1m", {}).get("venues") or {}).items()},
        **{f"perp_{k}": v for k, v in (derivatives.get("feeds") or {}).items()},
    }
    return out
