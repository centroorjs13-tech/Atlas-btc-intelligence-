"""15-minute auction reader for ATLAS.

Builds a rolling, trade-print volume-at-price profile from fresh spot executions.
The profile is descriptive context (POC/VAH/VAL and acceptance), not a calibrated
probability and not an independent directional vote.
"""
from math import isfinite
from statistics import median


def _num(value):
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _profile(trades, spot, bin_size, label):
    buckets = {}
    buy_usd = sell_usd = 0.0
    venues = set()
    for trade in trades:
        price = _num(trade.get("price"))
        size = _num(trade.get("size"))
        if price is None or size is None or price <= 0 or size <= 0:
            continue
        notional = price * size
        bucket = round(price / bin_size) * bin_size
        buckets[bucket] = buckets.get(bucket, 0.0) + notional
        side = str(trade.get("side") or "").lower()
        if side == "buy":
            buy_usd += notional
        elif side == "sell":
            sell_usd += notional
        if trade.get("venue"):
            venues.add(str(trade["venue"]))
    total = sum(buckets.values())
    if not buckets or total <= 0:
        return {"available": False, "window": label, "poc": None, "vah": None,
                "val": None, "total_notional_usd": 0.0, "sample_trades": len(trades),
                "venues": len(venues), "coverage": "INSUFFICIENT"}
    prices = sorted(buckets)
    poc = max(prices, key=lambda price: buckets[price])
    lo = hi = prices.index(poc)
    accumulated = buckets[poc]
    target = total * .70
    while accumulated < target and (lo > 0 or hi < len(prices) - 1):
        left = buckets[prices[lo - 1]] if lo > 0 else -1
        right = buckets[prices[hi + 1]] if hi < len(prices) - 1 else -1
        if right >= left and hi < len(prices) - 1:
            hi += 1
            accumulated += buckets[prices[hi]]
        elif lo > 0:
            lo -= 1
            accumulated += buckets[prices[lo]]
        else:
            break
    delta = (buy_usd - sell_usd) / (buy_usd + sell_usd) if buy_usd + sell_usd else None
    location = ("ABOVE VALUE" if spot > prices[hi] else
                "BELOW VALUE" if spot < prices[lo] else
                "AT / NEAR POC" if abs(spot - poc) <= bin_size * 1.5 else "INSIDE VALUE")
    return {
        "available": True, "window": label, "poc": round(poc, 2),
        "vah": round(prices[hi], 2), "val": round(prices[lo], 2),
        "bin_size": round(bin_size, 2), "value_area_pct": 70,
        "total_notional_usd": round(total, 2), "sample_trades": len(trades),
        "venues": len(venues), "buy_notional_usd": round(buy_usd, 2),
        "sell_notional_usd": round(sell_usd, 2),
        "aggressor_delta": round(delta, 4) if delta is not None else None,
        "location": location,
        "distance_to_poc": round(spot - poc, 2),
        "distance_to_vah": round(prices[hi] - spot, 2),
        "distance_to_val": round(spot - prices[lo], 2),
    }


def build_auction_intelligence(trades, completed_rows, spot, now=None,
                               round_start_ts=None):
    """Read developing 15m and rolling 60m auction structure from actual spot prints."""
    import time
    now = time.time() if now is None else float(now)
    spot = _num(spot)
    if spot is None or spot <= 0:
        return {"available": False, "status": "WAITING FOR LIVE SPOT",
                "note": "Auction profile requires a valid live BTC spot price."}
    # A modest adaptive bin avoids false precision while scaling with BTC price.
    bin_size = max(5.0, round(spot * .00008 / 5.0) * 5.0)
    fresh = []
    for trade in list(trades or []):
        stamp = _num(trade.get("time"))
        if stamp is None or stamp > now or now - stamp > 3600:
            continue
        if _num(trade.get("price")) is None or _num(trade.get("size")) is None:
            continue
        fresh.append(trade)
    round_start = _num(round_start_ts)
    if round_start is None or round_start > now:
        round_start = now - 900
    round_trades = [x for x in fresh if x["time"] >= max(round_start, now - 900)]
    hour_trades = fresh
    round_profile = _profile(round_trades, spot, bin_size, "ACTIVE 15M ROUND")
    hour_profile = _profile(hour_trades, spot, bin_size, "ROLLING 60M")
    rows = list((completed_rows or {}).get("1m") or [])
    closes = [_num(x.get("close")) for x in rows[-3:]]
    closes = [x for x in closes if x is not None]
    accepted_above = bool(round_profile["available"] and len(closes) >= 2 and
                          all(x > round_profile["vah"] for x in closes))
    accepted_below = bool(round_profile["available"] and len(closes) >= 2 and
                          all(x < round_profile["val"] for x in closes))
    if accepted_above:
        auction_state = "ACCEPTANCE ABOVE ROUND VALUE"
    elif accepted_below:
        auction_state = "ACCEPTANCE BELOW ROUND VALUE"
    elif round_profile["available"] and spot > round_profile["vah"]:
        auction_state = "TESTING ABOVE VALUE — ACCEPTANCE PENDING"
    elif round_profile["available"] and spot < round_profile["val"]:
        auction_state = "TESTING BELOW VALUE — ACCEPTANCE PENDING"
    elif round_profile["available"] and round_profile["location"] == "AT / NEAR POC":
        auction_state = "ROTATION AROUND POC"
    elif round_profile["available"]:
        auction_state = "INSIDE DEVELOPING VALUE"
    else:
        auction_state = "PROFILE WARMING"
    migration = "UNAVAILABLE"
    if round_profile["available"] and hour_profile["available"]:
        gap = round_profile["poc"] - hour_profile["poc"]
        migration = "VALUE MIGRATING UP" if gap > bin_size else (
            "VALUE MIGRATING DOWN" if gap < -bin_size else "VALUE OVERLAP / STABLE")
    sample_count = len(round_trades)
    venues = len({str(x.get("venue")) for x in round_trades if x.get("venue")})
    quality = ("USABLE" if sample_count >= 30 and venues >= 3 else
               "PARTIAL" if sample_count >= 10 and venues >= 2 else "THIN")
    return {
        "available": round_profile["available"], "status": auction_state,
        "value_migration": migration, "data_quality": quality,
        "round": round_profile, "hour": hour_profile,
        "acceptance_above": accepted_above, "acceptance_below": accepted_below,
        "completed_1m_closes": len(closes), "round_trade_count": sample_count,
        "round_venue_count": venues,
        "note": ("Trade-print volume-at-price aggregated across connected spot venues. "
                 "This is an auction-location diagnostic, not consolidated exchange volume, "
                 "not an independent directional vote, and not a probability. "
                 "Thin or partial coverage must be treated cautiously."),
    }
