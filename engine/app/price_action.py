"""Multi-timeframe BTC chart reader for ATLAS.

Uses completed OHLCV candles only. Scores are directional evidence indices, not
probabilities. 1m leads; 3m/5m confirm; 15m/1h provide light context.
"""
from math import isfinite


def _n(value, default=0.0):
    try:
        result = float(value)
        return result if isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _pivots(rows, side, left=2, right=2):
    key = "high" if side == "resistance" else "low"
    found = []
    for i in range(left, len(rows) - right):
        value = _n(rows[i].get(key))
        window = [_n(row.get(key)) for row in rows[i-left:i+right+1]]
        if side == "resistance" and value == max(window) and window.count(value) == 1:
            found.append((i, value))
        elif side == "support" and value == min(window) and window.count(value) == 1:
            found.append((i, value))
    return found


def _cluster_level(pivots, spot, tolerance, side):
    eligible = [(i, p) for i, p in pivots if
                (p > spot - tolerance*.25 if side == "resistance" else p < spot + tolerance*.25)]
    if not eligible:
        return None
    clusters = []
    for index, price in sorted(eligible, key=lambda item: item[1]):
        match = next((c for c in clusters if abs(price - c["mean"]) <= tolerance), None)
        if match:
            match["values"].append(price)
            match["indices"].append(index)
            match["mean"] = sum(match["values"]) / len(match["values"])
        else:
            clusters.append({"mean": price, "values": [price], "indices": [index]})
    # Immediate obstacle detection must choose the nearest actionable swing,
    # not a more frequently tested but distant level. Touch strength breaks ties.
    chosen = min(clusters, key=lambda c: (
        (max(0.0, min(c["values"]) - tolerance*.25 - spot) if side == "resistance" else max(0.0, spot - max(c["values"]) - tolerance*.25)), -len(c["values"]), -max(c["indices"])))
    vals = chosen["values"]
    return {"price": round(chosen["mean"], 2), "touches": len(vals),
            "low": round(min(vals), 2), "high": round(max(vals), 2),
            "quality": "REPEATED" if len(vals) >= 2 else "SINGLE SWING"}


def _wick_read(bar, resistance, support, tolerance):
    if not bar:
        return {"type": "NONE", "detail": "Waiting for completed candles"}
    o, h, l, c = (_n(bar.get(k)) for k in ("open", "high", "low", "close"))
    span = max(h-l, abs(c)*1e-9, 1e-9)
    body = max(abs(c-o), span*.025)
    upper, lower = h-max(o,c), min(o,c)-l
    near_res = resistance is not None and abs(h-resistance["price"]) <= tolerance
    near_sup = support is not None and abs(l-support["price"]) <= tolerance
    if near_res and upper >= body*1.35 and (h-c)/span >= .42:
        return {"type": "RESISTANCE_REJECTION", "detail": "Upper wick rejected overhead supply"}
    if near_sup and lower >= body*1.35 and (c-l)/span >= .42:
        return {"type": "SUPPORT_REJECTION", "detail": "Lower wick rejected underfoot demand"}
    return {"type": "NONE", "detail": "No clear completed-candle wick rejection"}


def _fvg_read(rows, spot, tolerance):
    """Find recent three-candle imbalances and track mitigation/inversion."""
    found = []
    start = max(0, len(rows)-65)
    for i in range(start+2, len(rows)):
        a, middle, c = rows[i-2], rows[i-1], rows[i]
        ah, al = _n(a.get("high")), _n(a.get("low"))
        ch, cl = _n(c.get("high")), _n(c.get("low"))
        if cl > ah:
            low, high, side = ah, cl, "BULLISH"
        elif ch < al:
            low, high, side = ch, al, "BEARISH"
        else:
            continue
        width = high-low
        if width <= max(tolerance*.18, spot*.000015):
            continue
        subsequent = rows[i+1:]
        mitigated = False
        inverted = False
        rejected = False
        for bar in subsequent:
            bh, bl, bc = _n(bar.get("high")), _n(bar.get("low")), _n(bar.get("close"))
            if side == "BULLISH":
                if bl <= high: mitigated = True
                if bc < low: inverted = True
                if bl <= high and bc > high: rejected = True
            else:
                if bh >= low: mitigated = True
                if bc > high: inverted = True
                if bh >= low and bc < low: rejected = True
        age = len(subsequent)
        state = "INVERTED" if inverted else "MITIGATED / REJECTED" if mitigated and rejected else "MITIGATED" if mitigated else "FRESH"
        distance = low-spot if spot < low else spot-high if spot > high else 0.0
        found.append({"side": side, "low": round(low, 2), "high": round(high, 2),
                      "midpoint": round((low+high)/2, 2), "width": round(width, 2),
                      "state": state, "fresh": not mitigated, "mitigated": mitigated,
                      "inverted": inverted, "rejected": rejected, "age_candles": age,
                      "distance": round(distance, 2), "nearby": abs(distance) <= tolerance*2})
    # Recent and nearby zones first; retain a few for context.
    found.sort(key=lambda x: (x["age_candles"], abs(x["distance"])))
    active = [x for x in found if not x["inverted"]]
    return {"available": bool(found), "zones": found[:8],
            "nearest_active": min(active, key=lambda x: (abs(x["distance"]), x["age_candles"])) if active else None,
            "fresh_count": sum(1 for x in found if x["fresh"]),
            "inverted_count": sum(1 for x in found if x["inverted"])}



def _level_metrics(rows, level, side, tolerance):
    """Measure repeated zone interactions without treating every candle as a new touch."""
    low, high = level["low"], level["high"]
    touch_indices, rejection_indices, failed_breakout_indices = [], [], []
    positive_volumes = sorted(_n(bar.get("volume")) for bar in rows if _n(bar.get("volume")) > 0)
    median_volume = positive_volumes[len(positive_volumes)//2] if positive_volumes else 0.0
    volume_confirmed_rejections = 0
    last_intersection = None
    last_rejection = None
    last_failed = None
    for i, bar in enumerate(rows):
        o, h, l, close = (_n(bar.get(k)) for k in ("open", "high", "low", "close"))
        intersects = h >= low - tolerance * .35 and l <= high + tolerance * .35
        span = max(h-l, 1e-9)
        body = max(abs(close-o), span*.025)
        upper, lower = h-max(o, close), min(o, close)-l
        if intersects:
            # Count a visit once; several adjacent candles at the same level are
            # one interaction, not multiple independent tests.
            if last_intersection is None or i-last_intersection > 2:
                touch_indices.append(i)
            last_intersection = i
            rejected = (upper >= body*.8 and close < (low+high)/2) if side == "resistance" else (
                lower >= body*.8 and close > (low+high)/2)
            if rejected and (last_rejection is None or i-last_rejection > 2):
                rejection_indices.append(i)
                last_rejection = i
                if median_volume > 0 and _n(bar.get("volume")) >= median_volume * 1.25:
                    volume_confirmed_rejections += 1
        if side == "resistance":
            failed_breakout = h > high+tolerance*.15 and close < high-tolerance*.05
        else:
            failed_breakout = l < low-tolerance*.15 and close > low+tolerance*.05
        if failed_breakout and (last_failed is None or i-last_failed > 2):
            failed_breakout_indices.append(i)
            last_failed = i
    last_touch_age = len(rows)-1-touch_indices[-1] if touch_indices else None
    closes = [_n(x.get("close")) for x in rows[-2:]]
    broken = bool(len(closes) == 2 and (
        all(x > high+tolerance*.12 for x in closes) if side == "resistance"
        else all(x < low-tolerance*.12 for x in closes)))
    held = bool(len(closes) == 2 and (
        all(x < low for x in closes) if side == "resistance"
        else all(x > high for x in closes)))
    # A retest must occur AFTER the latest confirmed two-close breakout.
    # A touch before the breakout cannot retroactively count as acceptance.
    breakout_confirm_indices = []
    for i in range(1, len(rows)):
        previous_close = _n(rows[i-1].get("close"))
        current_close = _n(rows[i].get("close"))
        if side == "resistance":
            confirmed_now = previous_close > high+tolerance*.12 and current_close > high+tolerance*.12
            was_already_confirmed = (i >= 2 and
                _n(rows[i-2].get("close")) > high+tolerance*.12)
        else:
            confirmed_now = previous_close < low-tolerance*.12 and current_close < low-tolerance*.12
            was_already_confirmed = (i >= 2 and
                _n(rows[i-2].get("close")) < low-tolerance*.12)
        if confirmed_now and not was_already_confirmed:
            breakout_confirm_indices.append(i)
    last_breakout = breakout_confirm_indices[-1] if breakout_confirm_indices else None
    retest = bool(broken and last_breakout is not None and any(
        (_n(bar.get("low")) <= high+tolerance*.35
         and _n(bar.get("high")) >= low-tolerance*.35
         and _n(bar.get("close")) > high) if side == "resistance" else
        (_n(bar.get("high")) >= low-tolerance*.35
         and _n(bar.get("low")) <= high+tolerance*.35
         and _n(bar.get("close")) < low)
        for bar in rows[last_breakout+1:]))
    touch_count, rejection_count = len(touch_indices), len(rejection_indices)
    failed_count = len(failed_breakout_indices)
    strength = min(1.0, .18 + min(touch_count, 5)*.08
                   + min(rejection_count, 4)*.11 + min(failed_count, 3)*.15
                   + min(volume_confirmed_rejections, 3)*.05)
    if last_touch_age is not None:
        strength *= max(.55, 1.0-last_touch_age/max(1, len(rows))*.65)
    status = ("BREAKOUT ACCEPTED / RETEST HELD" if retest else
              "BREAKOUT ABOVE ZONE — RETEST PENDING" if broken else
              "FAILED BREAKOUT / REJECTION" if failed_count else
              "REJECTION / HOLDING" if held and rejection_count else "ACTIVE ZONE")
    return {
        "touches": touch_count, "rejections": rejection_count,
        "failed_breakouts": failed_count, "breakout_retest": retest,
        "volume_confirmed_rejections": volume_confirmed_rejections,
        "median_volume_baseline": round(median_volume, 6) if median_volume > 0 else None,
        "last_touch_age_candles": last_touch_age,
        "strength": round(strength, 3), "status": status,
        "low": round(low, 2), "high": round(high, 2),
    }


def _provisional_extreme(rows, side, spot, tolerance):
    """Return a clearly provisional nearby extreme only when confirmed pivots are absent."""
    sample = rows[-40:]
    if len(sample) < 5:
        return None
    values = [_n(x.get("high" if side == "resistance" else "low")) for x in sample]
    price = max(values) if side == "resistance" else min(values)
    if side == "resistance" and price < spot-tolerance:
        return None
    if side == "support" and price > spot+tolerance:
        return None
    return {"price": round(price, 2), "low": round(price-tolerance*.25, 2),
            "high": round(price+tolerance*.25, 2), "touches": 1,
            "rejections": 0, "last_touch_age_candles": None,
            "strength": .15, "quality": "PROVISIONAL EXTREME",
            "status": "UNCONFIRMED — PROVISIONAL"}

def _timeframe_read(rows, frame, spot, tf):
    closed = list(rows or [])[-100:]
    if len(closed) < 8 or not spot:
        return {"ready": False, "timeframe": tf, "status": "WARMING",
                "detail": "Need at least 8 completed candles"}
    recent = closed[-40:]
    highs = [_n(x.get("high")) for x in recent]
    lows = [_n(x.get("low")) for x in recent]
    closes = [_n(x.get("close")) for x in recent]
    opens = [_n(x.get("open")) for x in recent]
    atr = max(_n(frame.get("atr")), _n(spot)*.00008, 1e-8)
    tolerance = max(atr*.22, _n(spot)*.00008)
    resistance = _cluster_level(_pivots(recent, "resistance"), spot, tolerance, "resistance")
    support = _cluster_level(_pivots(recent, "support"), spot, tolerance, "support")
    if resistance is None:
        resistance = _provisional_extreme(recent, "resistance", spot, tolerance)
    if support is None:
        support = _provisional_extreme(recent, "support", spot, tolerance)
    if resistance is not None:
        resistance["low"] = round(float(resistance.get("low", resistance["price"]))-tolerance*.25, 2)
        resistance["high"] = round(float(resistance.get("high", resistance["price"]))+tolerance*.25, 2)
        resistance.update(_level_metrics(recent, resistance, "resistance", tolerance))
        resistance["quality"] = resistance.get("quality", "CONFIRMED SWING ZONE")
        if resistance["quality"] == "PROVISIONAL EXTREME":
            resistance["strength"] = min(.25, resistance.get("strength", .15))
    if support is not None:
        support["low"] = round(float(support.get("low", support["price"]))-tolerance*.25, 2)
        support["high"] = round(float(support.get("high", support["price"]))+tolerance*.25, 2)
        support.update(_level_metrics(recent, support, "support", tolerance))
        support["quality"] = support.get("quality", "CONFIRMED SWING ZONE")
        if support["quality"] == "PROVISIONAL EXTREME":
            support["strength"] = min(.25, support.get("strength", .15))
    res_dist = max(0.0, resistance["low"]-spot) if resistance else None
    sup_dist = max(0.0, spot-support["high"]) if support else None
    near_res = res_dist is not None and 0 <= res_dist <= atr*.75
    near_sup = sup_dist is not None and 0 <= sup_dist <= atr*.75
    wick = _wick_read(recent[-1], resistance, support, tolerance)

    # Compare confirmed swing pivots to identify HH/HL vs LH/LL structure.
    ph, pl = _pivots(recent, "resistance"), _pivots(recent, "support")
    highs_p = [x[1] for x in ph[-3:]]
    lows_p = [x[1] for x in pl[-3:]]
    hh = len(highs_p)>=2 and highs_p[-1] > highs_p[-2]+tolerance*.15
    lh = len(highs_p)>=2 and highs_p[-1] < highs_p[-2]-tolerance*.15
    hl = len(lows_p)>=2 and lows_p[-1] > lows_p[-2]+tolerance*.15
    ll = len(lows_p)>=2 and lows_p[-1] < lows_p[-2]-tolerance*.15
    structure = "HIGHER HIGHS / HIGHER LOWS" if hh and hl else "LOWER HIGHS / LOWER LOWS" if lh and ll else "HIGHER HIGH / LOWER LOW" if hh and ll else "LOWER HIGH / HIGHER LOW" if lh and hl else "MIXED / RANGE"

    # Break of structure / change of character only uses prior confirmed pivots.
    prior_high = ph[-1][1] if ph else None
    prior_low = pl[-1][1] if pl else None
    last = recent[-1]
    close = closes[-1]
    prev_close = closes[-2]
    bos_up = prior_high is not None and close > prior_high+tolerance*.08 and prev_close <= prior_high+tolerance*.08
    bos_down = prior_low is not None and close < prior_low-tolerance*.08 and prev_close >= prior_low-tolerance*.08
    previous_trend = "UP" if hh and hl else "DOWN" if lh and ll else "MIXED"
    choch_up = bos_up and previous_trend == "DOWN"
    choch_down = bos_down and previous_trend == "UP"

    # Sweep requires a wick through a prior swing and a close back inside.
    prior_high_pool = ph[-1][1] if ph else None
    prior_low_pool = pl[-1][1] if pl else None
    sweep_high = prior_high_pool is not None and _n(last.get("high")) > prior_high_pool+tolerance*.05 and close < prior_high_pool
    sweep_low = prior_low_pool is not None and _n(last.get("low")) < prior_low_pool-tolerance*.05 and close > prior_low_pool

    # Displacement: body relative to ATR plus close location in candle range.
    span=max(_n(last.get("high"))-_n(last.get("low")),1e-9)
    body=close-_n(last.get("open"))
    displacement=abs(body)/atr
    close_location=(close-_n(last.get("low")))/span
    impulse = (1 if body>0 else -1 if body<0 else 0) if displacement>=.75 and (close_location>=.78 or close_location<=.22) else 0

    fvg = _fvg_read(recent, spot, tolerance)
    nearest_fvg = fvg.get("nearest_active")
    fvg_score = 0.0
    if nearest_fvg and nearest_fvg.get("nearby"):
        side_score = 1 if nearest_fvg["side"]=="BULLISH" else -1
        fvg_score = side_score * (.18 if nearest_fvg["fresh"] else .08)
        if nearest_fvg.get("rejected"):
            fvg_score += side_score*.08
    bias = str(frame.get("bias") or "NEUTRAL").upper()
    score = .25*(1 if bias=="UP" else -1 if bias=="DOWN" else 0)
    score += .24*(1 if hh and hl else -1 if lh and ll else 0)
    score += .17*(1 if bos_up or choch_up or sweep_low else -1 if bos_down or choch_down or sweep_high else 0)
    score += .13*impulse
    score += fvg_score
    if wick["type"]=="RESISTANCE_REJECTION": score-=.18
    elif wick["type"]=="SUPPORT_REJECTION": score+=.18
    if near_res and bias=="UP": score-=.08
    if near_sup and bias=="DOWN": score+=.08
    score=max(-1.0,min(1.0,score))

    if choch_up: event="BULLISH CHOCH"
    elif choch_down: event="BEARISH CHOCH"
    elif bos_up: event="BULLISH BOS"
    elif bos_down: event="BEARISH BOS"
    elif sweep_low: event="LOW SWEEP / RECLAIM"
    elif sweep_high: event="HIGH SWEEP / REJECTION"
    else: event="NONE"
    if wick["type"]=="RESISTANCE_REJECTION": interaction="RESISTANCE REJECTION"
    elif wick["type"]=="SUPPORT_REJECTION": interaction="SUPPORT REJECTION"
    elif bos_up: interaction="BULLISH BREAK OF STRUCTURE"
    elif bos_down: interaction="BEARISH BREAK OF STRUCTURE"
    elif near_res: interaction="TESTING RESISTANCE"
    elif near_sup: interaction="TESTING SUPPORT"
    else: interaction="BETWEEN KEY LEVELS"

    # Regime from recent range and true range relative to ATR.
    ranges=[max(_n(x.get("high"))-_n(x.get("low")),0) for x in recent[-10:]]
    avg_range=sum(ranges)/max(1,len(ranges))
    prior_ranges=[max(_n(x.get("high"))-_n(x.get("low")),0) for x in recent[-30:-10]]
    baseline=sum(prior_ranges)/max(1,len(prior_ranges)) if prior_ranges else avg_range
    regime="EXPANSION" if baseline and avg_range>baseline*1.35 else "COMPRESSION" if baseline and avg_range<baseline*.72 else "NORMAL"
    return {
        "ready": True, "timeframe": tf, "status": interaction,
        "resistance": resistance, "support": support,
        "resistance_distance": round(res_dist,2) if res_dist is not None else None,
        "support_distance": round(sup_dist,2) if sup_dist is not None else None,
        "resistance_strength": resistance.get("strength") if resistance else None,
        "support_strength": support.get("strength") if support else None,
        "resistance_blocking": bool(resistance and resistance["low"] <= spot + atr*.75 and resistance.get("status") != "BREAKOUT ACCEPTED / RETEST HELD"),
        "support_holding": bool(support and support["high"] >= spot - atr*.75 and support.get("status") != "BREAKOUT ACCEPTED / RETEST HELD"),
        "near_resistance": near_res, "near_support": near_sup,
        "structure": structure, "higher_high": hh, "higher_low": hl,
        "lower_high": lh, "lower_low": ll,
        "event": event, "bos_up": bos_up, "bos_down": bos_down,
        "choch_up": choch_up, "choch_down": choch_down,
        "sweep_high": sweep_high, "sweep_low": sweep_low,
        "wick": wick, "displacement_atr": round(displacement,3),
        "impulse_direction": "UP" if impulse>0 else "DOWN" if impulse<0 else "NONE",
        "regime": regime, "fvg": fvg,
        "trend_bias": bias, "continuation_score": round(score,3),
        "continuation_quality": "STRONG" if abs(score)>=.48 else "DEVELOPING" if abs(score)>=.22 else "MIXED",
        "detail": f"{interaction}; {structure.lower()}; {event.lower()}; {regime.lower()} volatility.",
        "candles_read": len(recent),
    }


def _nearest(reads, side, spot):
    candidates=[]
    for item in reads:
        level=item.get(side)
        if not level: continue
        low=_n(level.get("low",level.get("price")))
        high=_n(level.get("high",level.get("price")))
        if side=="resistance" and high >= spot:
            distance=max(0.0,low-spot)
        elif side=="support" and low <= spot:
            distance=max(0.0,spot-high)
        else:
            continue
        candidates.append((distance, -_n(level.get("strength")), 0 if item.get("timeframe")=="1m" else 1, level, item["timeframe"]))
    if not candidates: return None
    distance,_,_,level,tf=min(candidates,key=lambda x:(x[0],x[1],x[2]))
    return {**level,"distance":round(distance,2),"source_timeframe":tf}


def build_price_action_intelligence(completed_rows, frames, spot):
    """Read multi-timeframe market structure; only completed candles can confirm events."""
    completed_rows,frames=completed_rows or {},frames or {}
    if not spot:
        return {"available":False,"status":"WAITING FOR LIVE PRICE",
                "summary":"Waiting for a fresh spot price and completed candles.",
                "timeframes":{},"prediction_impact":"NOT SCORED — live price unavailable"}
    tfs=("1m","3m","5m","15m","1h")
    reads={tf:_timeframe_read(completed_rows.get(tf,[]),frames.get(tf,{}),spot,tf) for tf in tfs}
    weights={"1m":.55,"3m":.23,"5m":.15,"15m":.05,"1h":.02}
    active=[(tf,reads[tf]) for tf in tfs if reads[tf].get("ready")]
    if not active:
        return {"available":False,"status":"WARMING","summary":"Waiting for completed 1m/3m/5m chart history.",
                "timeframes":reads,"prediction_impact":"NOT SCORED — insufficient completed candles"}
    total=sum(weights[tf] for tf,item in active)
    score=sum(item["continuation_score"]*weights[tf] for tf,item in active)/total
    fast=[reads[tf] for tf in ("1m","3m","5m") if reads[tf].get("ready")]
    fast_total=sum(weights[tf] for tf in ("1m","3m","5m") if reads[tf].get("ready"))
    fast_score=sum(reads[tf]["continuation_score"]*weights[tf] for tf in ("1m","3m","5m") if reads[tf].get("ready"))/max(fast_total,1e-9)
    direction="UP" if score>=.16 else "DOWN" if score<=-.16 else "MIXED"
    resistance,support=_nearest([item for _,item in active],"resistance",spot),_nearest([item for _,item in active],"support",spot)
    obstacle_context={"status":"CLEAR","blocking_side":None,"strength":0.0,"distance":None}
    if resistance and not resistance.get("status", "").startswith("BREAKOUT ACCEPTED") and resistance.get("distance", float("inf")) <= max(_n(frames.get("1m",{}).get("atr"))*.75, _n(spot)*.00008):
        obstacle_context={"status":"RESISTANCE REJECTION / FAILED BREAKOUT" if resistance.get("rejections",0)>0 or resistance.get("failed_breakouts",0)>0 else "OVERHEAD RESISTANCE ZONE",
            "blocking_side":"UP","strength":resistance.get("strength",.15),
            "distance":round(max(0.0,resistance.get("low",resistance["price"])-spot),2),
            "zone":resistance,"timeframe":resistance.get("source_timeframe")}
    elif support and not support.get("status", "").startswith("BREAKOUT ACCEPTED") and support.get("distance", float("inf")) <= max(_n(frames.get("1m",{}).get("atr"))*.75, _n(spot)*.00008):
        obstacle_context={"status":"SUPPORT REJECTION / FAILED BREAKDOWN" if support.get("rejections",0)>0 or support.get("failed_breakouts",0)>0 else "UNDERFOOT SUPPORT ZONE",
            "blocking_side":"DOWN","strength":support.get("strength",.15),
            "distance":round(max(0.0,spot-support.get("high",support["price"])),2),
            "zone":support,"timeframe":support.get("source_timeframe")}
    fvg_rows=[{"timeframe":tf,**(item.get("fvg") or {})} for tf,item in active if item.get("fvg",{}).get("nearest_active")]
    nearest_fvg=min(fvg_rows,key=lambda x:abs(_n(x["nearest_active"].get("distance")))) if fvg_rows else None
    events=[{"timeframe":tf,"event":item["event"]} for tf,item in active if item.get("event")!="NONE"]
    reversals=[]
    for tf,item in active:
        if item.get("sweep_high") or item.get("choch_down") or item.get("wick",{}).get("type")=="RESISTANCE_REJECTION":
            reversals.append("BEARISH")
        if item.get("sweep_low") or item.get("choch_up") or item.get("wick",{}).get("type")=="SUPPORT_REJECTION":
            reversals.append("BULLISH")
    reversal_risk=min(95,round(18+18*len(set(reversals))+
        12*sum(1 for _,x in active if x.get("choch_up") or x.get("choch_down"))+
        8*sum(1 for _,x in active if x.get("sweep_high") or x.get("sweep_low"))))
    opposition=any((direction=="UP" and x=="BEARISH") or (direction=="DOWN" and x=="BULLISH") for x in reversals)
    if opposition: reversal_risk=min(95,reversal_risk+12)
    status=next((x["status"] for x in fast if x["status"] not in ("BETWEEN KEY LEVELS",)), "CLEARER PATH")
    summary=(f"{direction} completed-candle structure; 1m leads, 3m/5m confirm, 15m/1h contextual. "
             f"{len(events)} confirmed structure event(s); reversal watch {'elevated' if reversal_risk>=55 else 'contained'}; "
             f"nearest obstacle: {obstacle_context.get('status', 'CLEAR').lower()}.")
    return {
        "available":True,"status":status,"direction":direction,
        "continuation_score":round(score,3),"fast_score":round(fast_score,3),
        "continuation_quality":"STRONG" if abs(score)>=.48 else "DEVELOPING" if abs(score)>=.22 else "MIXED",
        "resistance":resistance,"support":support,"obstacle_context":obstacle_context,
        "upside_room":round(max(0.0,resistance.get("low",resistance["price"])-spot),2) if resistance else None,
        "downside_room":round(max(0.0,spot-support.get("high",support["price"])),2) if support else None,
        "nearest_fvg":nearest_fvg,"structure_events":events,
        "reversal_risk":reversal_risk,"reversal_opposition":opposition,
        "timeframes":reads,"summary":summary,
        "prediction_impact":"INTEGRATED INTO CHART FAMILY — modest blend; not an independent vote",
        "weights":weights,
        "method_note":"Completed candles only for BOS/CHOCH, sweeps, FVG mitigation and rejection. Current live candle remains a separate fast-input source."
    }
