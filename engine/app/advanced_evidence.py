"""Independent market-context diagnostics for short-horizon BTC decisions.

Volatility/regime are context, statistical readings reuse candle data and stay
inside the chart family, and cross-venue price confirmation stays inside the
existing spot-microstructure family. Nothing here is a calibrated probability.
"""
from math import sqrt
from statistics import median


def _num(value):
    try:
        value = float(value)
        return value if value == value and abs(value) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _clamp(value, low=-1.0, high=1.0):
    return max(low, min(high, float(value)))


def _returns(rows, count=60):
    closes = [_num(row.get("close")) for row in rows]
    closes = [x for x in closes if x is not None and x > 0]
    return [(closes[i] / closes[i - 1] - 1.0) * 10000.0
            for i in range(max(1, len(closes) - count), len(closes))]


def _volatility_and_regime(frames, completed_rows):
    one = frames.get("1m") or {}
    three = frames.get("3m") or {}
    rows = completed_rows.get("1m") or []
    atr_pct = _num(one.get("atr_pct"))
    adx = _num(one.get("adx"))
    rets = _returns(rows, 60)
    recent = rets[-10:]
    prior = rets[-40:-10]
    rv_recent = sqrt(sum(x * x for x in recent) / len(recent)) if len(recent) >= 5 else None
    rv_prior = sqrt(sum(x * x for x in prior) / len(prior)) if len(prior) >= 10 else None
    vol_ratio = rv_recent / rv_prior if rv_recent is not None and rv_prior and rv_prior > 0 else None
    ranges = [max(0.0, (_num(x.get("high")) or 0) - (_num(x.get("low")) or 0))
              for x in rows[-21:]]
    range_ratio = None
    if len(ranges) >= 12:
        baseline = median(ranges[:-1])
        if baseline > 0:
            range_ratio = ranges[-1] / baseline
    advanced = one.get("advanced") or {}
    squeeze = (advanced.get("squeeze") or {}).get("on")
    close = _num(one.get("close"))
    ema9, ema21 = _num(one.get("ema9")), _num(one.get("ema21"))
    directional_efficiency = None
    if len(rows) >= 12:
        closes = [_num(x.get("close")) for x in rows[-12:]]
        if all(x is not None for x in closes):
            path = sum(abs(b - a) for a, b in zip(closes, closes[1:]))
            directional_efficiency = abs(closes[-1] - closes[0]) / path if path > 0 else 0.0
    trend_strength = (adx or 0) >= 22 and (directional_efficiency or 0) >= 0.32
    expansion = (vol_ratio is not None and vol_ratio >= 1.35) or (range_ratio is not None and range_ratio >= 1.8)
    compression = bool(squeeze) or ((vol_ratio is not None and vol_ratio <= 0.72)
                                    and (range_ratio is not None and range_ratio <= 0.8))
    if expansion and trend_strength:
        regime = "VOLATILITY EXPANSION · TRENDING"
    elif expansion:
        regime = "VOLATILITY EXPANSION · UNRESOLVED"
    elif compression:
        regime = "COMPRESSION"
    elif trend_strength:
        regime = "TRENDING"
    elif (adx is not None and adx < 17) or (directional_efficiency is not None and directional_efficiency < 0.22):
        regime = "RANGING"
    else:
        regime = "TRANSITION / MIXED"
    bias = "UP" if close is not None and ema9 is not None and ema21 is not None and close > ema9 > ema21 else (
        "DOWN" if close is not None and ema9 is not None and ema21 is not None and close < ema9 < ema21 else "MIXED")
    return {
        "available": len(rows) >= 12,
        "regime": regime,
        "volatility": "EXPANDING" if expansion else "COMPRESSED" if compression else "NORMAL",
        "directional_context": bias,
        "atr_pct_1m": round(atr_pct, 5) if atr_pct is not None else None,
        "realized_vol_ratio": round(vol_ratio, 3) if vol_ratio is not None else None,
        "current_range_vs_median": round(range_ratio, 3) if range_ratio is not None else None,
        "adx_1m": round(adx, 2) if adx is not None else None,
        "directional_efficiency": round(directional_efficiency, 3) if directional_efficiency is not None else None,
        "squeeze_on": bool(squeeze) if squeeze is not None else None,
        "timeframe_context": {"1m": one.get("volatility_regime"), "3m": three.get("volatility_regime"),
                              "5m": (frames.get("5m") or {}).get("volatility_regime")},
        "note": "Regime and volatility describe conditions, not a directional vote. Expansion alone does not predict breakout direction.",
    }


def _statistical_context(frames, completed_rows):
    rows = completed_rows.get("1m") or []
    rets = _returns(rows, 61)
    zscore = None
    if len(rets) >= 25:
        sample = rets[-61:-1] if len(rets) > 60 else rets[:-1]
        if len(sample) >= 20:
            mean = sum(sample) / len(sample)
            variance = sum((x - mean) ** 2 for x in sample) / len(sample)
            sd = sqrt(variance)
            zscore = (rets[-1] - mean) / sd if sd > 1e-9 else 0.0
    one = frames.get("1m") or {}
    close, vwap, atr = _num(one.get("close")), _num(one.get("vwap")), _num(one.get("atr"))
    vwap_atr = (close - vwap) / atr if close is not None and vwap is not None and atr and atr > 0 else None
    score = _clamp((zscore or 0.0) / 3.0 * 0.65 + _clamp((vwap_atr or 0.0) / 2.5) * 0.35)
    available = zscore is not None or vwap_atr is not None
    label = ("UNUSUAL UPSIDE IMPULSE" if zscore is not None and zscore >= 2 else
             "UNUSUAL DOWNSIDE IMPULSE" if zscore is not None and zscore <= -2 else
             "ABOVE NORMAL" if zscore is not None and zscore >= 1 else
             "BELOW NORMAL" if zscore is not None and zscore <= -1 else "WITHIN RECENT DISTRIBUTION")
    return {
        "available": available, "score": round(score, 3) if available else None,
        "one_minute_return_bps": round(rets[-1], 3) if rets else None,
        "return_zscore": round(zscore, 3) if zscore is not None else None,
        "distance_from_vwap_atr": round(vwap_atr, 3) if vwap_atr is not None else None,
        "label": label if available else "WARMING",
        "sample_size": len(rets),
        "note": "Rolling 1m return z-score and VWAP distance normalized by ATR. This reuses chart prices and is folded into the chart family, not counted independently.",
    }


def _cross_exchange_price(trades, now):
    venues = {}
    for venue in ("coinbase", "binance", "kraken", "okx", "bybit"):
        selected = [x for x in trades if x.get("venue") == venue and 0 <= now - float(x.get("time", 0)) <= 60]
        selected.sort(key=lambda x: float(x.get("time", 0)))
        if len(selected) >= 2:
            first, last = _num(selected[0].get("price")), _num(selected[-1].get("price"))
            if first and last and first > 0:
                venues[venue] = {"trades": len(selected), "return_bps": (last / first - 1.0) * 10000.0}
    values = [x["return_bps"] for x in venues.values()]
    if len(values) < 2:
        return {"available": False, "venues": venues, "active_venues": len(values),
                "score": None, "agreement": None, "dispersion_bps": None,
                "status": "INSUFFICIENT VENUE COVERAGE",
                "note": "Needs at least two venues with two fresh spot prints in the rolling 60s window."}
    center = median(values)
    bullish = sum(1 for x in values if x > 0.05)
    bearish = sum(1 for x in values if x < -0.05)
    neutral = len(values) - bullish - bearish
    dispersion = max(values) - min(values)
    agreement = max(bullish, bearish) / len(values)
    score = _clamp(center / 2.0) * agreement
    status = ("VENUES SPLIT" if bullish and bearish else
              "BROAD UPSIDE PRICE CONFIRMATION" if bullish > bearish else
              "BROAD DOWNSIDE PRICE CONFIRMATION" if bearish > bullish else "NO CLEAR PRICE LEADER")
    return {
        "available": True, "venues": {k: {"trades": v["trades"], "return_bps": round(v["return_bps"], 3)}
                                      for k, v in venues.items()},
        "active_venues": len(values), "bullish": bullish, "bearish": bearish, "neutral": neutral,
        "agreement": round(agreement, 3), "median_return_bps": round(center, 3),
        "dispersion_bps": round(dispersion, 3), "score": round(score, 3),
        "status": status,
        "note": "Price agreement is a confirmation-quality input from the same spot venues as aggressor flow; it is blended into spot microstructure, never counted as another independent family.",
    }


def build_advanced_evidence(frames, completed_rows, trades, now=None):
    """Build the four requested expansions with explicit correlation boundaries."""
    import time
    now = time.time() if now is None else float(now)
    return {
        "volatility_regime": _volatility_and_regime(frames or {}, completed_rows or {}),
        "statistical_context": _statistical_context(frames or {}, completed_rows or {}),
        "cross_exchange_price": _cross_exchange_price(list(trades or []), now),
        "family_policy": {
            "volatility_regime": "CONTEXT ONLY — no directional vote",
            "statistical_context": "CHART FAMILY — correlated with OHLC price indicators",
            "cross_exchange_price": "SPOT MICROSTRUCTURE FAMILY — correlated with spot trade flow",
            "double_counting": "No new top-level vote is created by these diagnostics.",
        },
    }
