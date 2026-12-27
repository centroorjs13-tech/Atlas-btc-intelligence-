"""Adaptive, strike-aware BTC intelligence. Scores are evidence indices, never win probabilities."""
from math import tanh
import time

# Fast charts drive the 15m decision; 1h supplies context, not veto power.
# ATLAS is 1m-first: 1m drives the live directional read; 3m/5m confirm or challenge it, while 15m/1h provide context.
TF_WEIGHTS={"1m":0.50,"3m":0.20,"5m":0.18,"15m":0.09,"1h":0.03}

def clamp(x, lo=0, hi=100):
    return max(lo, min(hi, x))

def _sign_score(value, scale):
    if value is None or scale <= 0: return 0.0
    return tanh(float(value)/float(scale))


def _factor_category(name):
    """Map correlated indicator readings into a small set of evidence families."""
    if name in ("EMA alignment", "VWAP location", "ADX / DMI trend", "Advanced trend suite"):
        return "trend"
    if name in ("MACD impulse", "RSI momentum", "Stochastic RSI", "Rate of change",
                "RSI / MACD divergence", "Williams %R"):
        return "momentum"
    if name in ("Volume-confirmed candle",):
        return "volume"
    if name in ("Rolling 15-candle behavior", "Swing structure",
                "Structure event / liquidity"):
        return "structure"
    if name in ("Momentum / resistance exhaustion",):
        return "exhaustion"
    if name in ("Volatility regime",):
        return "volatility"
    return "other"


def _regime_category_weights(volatility_regime, adx):
    """Deterministic regime adaptation; multipliers are not trained win probabilities."""
    regime = str(volatility_regime or "NORMAL").upper()
    strength = float(adx or 0.0)
    weights = {
        "trend": 1.0, "momentum": 1.0, "volume": 1.0,
        "structure": 1.0, "exhaustion": 1.0, "volatility": 1.0,
        "other": 1.0,
    }
    if regime == "EXPANDING":
        weights.update({"trend": 0.94, "momentum": 1.12, "volume": 1.18,
                        "structure": 1.04, "exhaustion": 1.08})
    elif regime == "COMPRESSED":
        weights.update({"trend": 0.90, "momentum": 1.08, "volume": 0.88,
                        "structure": 1.16, "exhaustion": 0.96})
    elif strength >= 25:
        weights.update({"trend": 1.16, "momentum": 0.94, "volume": 1.04,
                        "structure": 1.10, "exhaustion": 0.94})
    elif strength > 0 and strength < 18:
        weights.update({"trend": 0.86, "momentum": 1.12, "volume": 0.96,
                        "structure": 1.14, "exhaustion": 1.08})
    return weights

def _number_or_none(value):
    try:
        value = float(value)
        return value if value == value and abs(value) != float("inf") else None
    except (TypeError, ValueError):
        return None


def frame_evidence(frame, timeframe):
    if not frame.get("ready"): return None
    close=float(frame.get("close") or 0)
    atr=max(float(frame.get("atr") or 0),abs(close)*0.00005,1e-9)
    e9=float(frame.get("ema9",close));e21=float(frame.get("ema21",close))
    e50=float(frame.get("ema50",close))
    e200=_number_or_none(frame.get("ema200"))
    ema_stack=1 if e9>e21>e50 else -1 if e9<e21<e50 else 0
    long_trend_score=(1 if close>e200 else -1 if close<e200 else 0) if e200 is not None else 0.0
    ema_score=.7*ema_stack+.3*long_trend_score
    macd_score=_sign_score(frame.get("macd_histogram"),atr*.025)
    rsi=float(frame.get("rsi",50))
    rsi_score=max(-1,min(1,(rsi-50)/18))
    roc_score=_sign_score(frame.get("roc"),.12)
    vwap_score=_sign_score(close-float(frame.get("vwap",close)),atr*.35)
    structure=frame.get("structure") or {}
    structure_score=float(structure.get("score",0) or 0)
    vol_ratio=float(frame.get("volume_ratio",1) or 1)
    candle_pressure=float(frame.get("candle_pressure",0) or 0)
    volume_score=candle_pressure*max(0,min(1,(vol_ratio-.7)/1.3))
    bb_width=float(frame.get("bb_width_pct",0) or 0)
    atr_pct=float(frame.get("atr_pct",0) or 0)
    # Volatility is a regime descriptor; expansion confirms activity but is not directional.
    vol_regime="EXPANDING" if bb_width>0 and atr_pct>0 and bb_width>atr_pct*2.2 else "COMPRESSED" if bb_width>0 and atr_pct>0 and bb_width<atr_pct*1.25 else "NORMAL"
    adx=float(frame.get("adx") or 0);pdi=float(frame.get("plus_di") or 0);mdi=float(frame.get("minus_di") or 0)
    dmi_score=(1 if pdi>mdi else -1 if mdi>pdi else 0)*max(0,min(1,(adx-12)/25))
    pattern=frame.get("candle_pattern") or {};pattern_score=float(pattern.get("score",0) or 0)
    # Candle patterns are intentionally discounted unless volume confirms the setup.
    pattern_score*=max(.25,min(1,(vol_ratio-.5)/1.5))
    div=frame.get("divergence") or {};div_score=float(div.get("score",0) or 0)
    wr_raw=frame.get("williams_r");wr=float(wr_raw if wr_raw is not None else -50)
    wr_score=max(-.35,min(.35,(wr+50)/100))
    advanced=frame.get("advanced") or {}
    trend_pack=advanced.get("ready") and advanced or {}
    stoch = trend_pack.get("stochastic_rsi") or {}
    stoch_k = stoch.get("k")
    stoch_d = stoch.get("d")
    stoch_score = 0.0
    if stoch.get("available") and stoch_k is not None and stoch_d is not None:
        stoch_score = max(-1.0, min(1.0,
            0.65 * ((float(stoch_k) - 50.0) / 50.0)
            + 0.35 * ((float(stoch_k) - float(stoch_d)) / 30.0)))
    squeeze = trend_pack.get("squeeze") or {}
    if squeeze.get("available") and squeeze.get("on"):
        vol_regime = "COMPRESSED"
    supertrend_score=float((trend_pack.get("supertrend") or {}).get("score",0) or 0)
    zlema_score=float((trend_pack.get("zlema") or {}).get("score",0) or 0)
    cci_value=trend_pack.get("cci")
    cci_score=max(-1,min(1,float(cci_value)/200)) if cci_value is not None else 0.0
    obv_score=float((trend_pack.get("obv") or {}).get("slope",0) or 0)
    psar_score=float((trend_pack.get("parabolic_sar") or {}).get("score",0) or 0)
    advanced_trend_score=.30*supertrend_score+.25*zlema_score+.15*cci_score+.15*obv_score+.15*psar_score
    exhaustion=trend_pack.get("exhaustion") or {}
    exhaustion_score=float(exhaustion.get("score",0) or 0)
    structure_event=structure.get("event","NONE")
    event_score=.35 if structure_event=="BULLISH BOS" else -.35 if structure_event=="BEARISH BOS" else .25 if structure_event=="LOW LIQUIDITY SWEEP" else -.25 if structure_event=="HIGH LIQUIDITY SWEEP" else 0
    rolling=frame.get("rolling") or {}
    rolling_score=float(rolling.get("score",0) or 0) if rolling.get("ready") else 0.0
    factors=[
      ("Rolling 15-candle behavior",rolling_score,.10,rolling.get("detail","Waiting for completed candle history")),
      ("EMA alignment",ema_score,.15,"9/21/50 stack; price vs EMA200"),
      ("MACD impulse",macd_score,.12,f"Histogram {float(frame.get('macd_histogram',0)):.3f}"),
      ("RSI momentum",rsi_score,.08,f"RSI {rsi:.1f}"),
      ("Stochastic RSI",stoch_score,.035,
       f"K {float(stoch_k):.1f} / D {float(stoch_d):.1f} · {stoch.get('state','warming')}" if stoch.get("available") and stoch_k is not None and stoch_d is not None else "Waiting for Stochastic RSI history"),
      ("Rate of change",roc_score,.08,f"ROC {float(frame.get('roc',0)):.3f}%"),
      ("VWAP location",vwap_score,.10,f"{'above' if close>float(frame.get('vwap',close)) else 'below'} VWAP"),
      ("Swing structure",structure_score,.11,structure.get("label","forming")),
      ("ADX / DMI trend",dmi_score,.10,f"ADX {adx:.1f} · +DI {pdi:.1f} / -DI {mdi:.1f} ({frame.get('trend_strength','UNKNOWN')})"),
      ("Candlestick pattern",pattern_score,.06,f"{pattern.get('pattern','NONE')} · {pattern.get('detail','')}"),
      ("RSI / MACD divergence",div_score,.06,f"RSI {div.get('rsi','NONE')} · MACD {div.get('macd','NONE')}"),
      ("Structure event / liquidity",event_score,.06,f"{structure_event}; sweep and break signals require candle close context"),
      ("Williams %R",wr_score,.02,f"Williams %R {wr:.1f}; secondary momentum input"),
      ("Volume-confirmed candle",volume_score,.04,f"Relative volume {vol_ratio:.2f}x; close-location pressure {candle_pressure:+.2f}"),
      ("Volatility regime",0.0,.02,f"{vol_regime}; ATR {atr_pct:.3f}% · Bollinger width {bb_width:.3f}%"),
      ("Advanced trend suite",advanced_trend_score,.06,
       f"Supertrend {(trend_pack.get('supertrend') or {}).get('direction','WARMING')} · ZLEMA {(trend_pack.get('zlema') or {}).get('direction','WARMING')} · CCI {cci_value if cci_value is not None else 'warming'} · OBV {(trend_pack.get('obv') or {}).get('direction','WARMING')} · PSAR {(trend_pack.get('parabolic_sar') or {}).get('direction','WARMING')}"),
      ("Momentum / resistance exhaustion",exhaustion_score,.07,
       f"{exhaustion.get('status','WARMING')} · upside risk {exhaustion.get('upside_risk',0)}/100 · downside risk {exhaustion.get('downside_risk',0)}/100; warning only, not an automatic reversal")
    ]
    category_weights = _regime_category_weights(vol_regime, adx)
    weighted_factors = []
    for name, value, base_weight, detail in factors:
        category = _factor_category(name)
        multiplier = category_weights.get(category, 1.0)
        weighted_factors.append((name, value, base_weight * multiplier, base_weight,
                                 category, multiplier, detail))
    score = sum(value * weight for _, value, weight, _, _, _, _ in weighted_factors) / max(
        sum(weight for _, _, weight, _, _, _, _ in weighted_factors), 1e-9)
    return {
        "timeframe": timeframe, "score": score,
        "factors": [
            {"name": name, "score": round(value, 3), "detail": detail,
             "category": category, "base_weight": round(base_weight, 4),
             "regime_multiplier": round(multiplier, 3)}
            for name, value, _, base_weight, category, multiplier, detail in weighted_factors
        ],
        "volatility_regime": vol_regime, "adx": round(adx, 2),
        "category_weights": {key: round(value, 3) for key, value in category_weights.items()},
        "atr_pct": atr_pct, "bb_width_pct": bb_width,
    }


def _spot_flow_evidence(flow):
    """Return a quality-aware spot aggressor score with decaying prior-round context."""
    flow = flow or {}
    if not flow.get("available"):
        return {"available": False, "score": 0.0, "current_score": 0.0,
                "carryover_score": 0.0, "carryover_weight": 0.0,
                "absorption": False, "price_confirmed": False}
    current = float(flow.get("path_adjusted_score") if flow.get("path_flow_interpretation_applied")
                    and flow.get("path_adjusted_score") is not None else
                    flow.get("score") if flow.get("score") is not None else float(flow.get("delta") or 0.0) * 2.5)
    current = max(-1.0, min(1.0, current))
    carry = max(-1.0, min(1.0, float(flow.get("carryover_score") or 0.0)))
    carry_weight = max(0.0, min(0.15, float(flow.get("carryover_weight") or 0.0)))
    blended = current * (1.0 - carry_weight) + carry * carry_weight
    reaction = flow.get("price_reaction_immediate_bps")
    if reaction is None:
        reaction = flow.get("price_reaction_1m_bps")
    reaction = float(reaction) if reaction is not None else None
    price_read = str(flow.get("flow_price_read") or "")
    absorption = bool(flow.get("path_flow_interpretation_applied") and flow.get("path_absorption") or
        "ABSORBED" in price_read or (reaction is not None and abs(reaction) >= 1.0 and blended * reaction < 0))
    price_confirmed = bool(flow.get("path_flow_interpretation_applied") and flow.get("path_price_confirmed") or
        ("LIFTING PRICE" in price_read or "PRESSING PRICE LOWER" in price_read)
        or (reaction is not None and abs(reaction) >= 1.0 and blended * reaction > 0))
    if not flow.get("path_flow_interpretation_applied"):
        if absorption:
            blended *= 0.55
        elif price_confirmed:
            blended = max(-1.0, min(1.0, blended * 1.10))
    venue_consensus = flow.get("venue_consensus") or {}
    venue_disagreement = bool(venue_consensus.get("disagreement"))
    # Split exchange tape slightly reduces confidence in the composite; it does not
    # create a second vote or force a direction change.
    if venue_disagreement:
        blended *= 0.80
    return {"available": True, "score": round(max(-1.0, min(1.0, blended)), 4),
            "current_score": round(current, 4), "carryover_score": round(carry, 4),
            "carryover_weight": round(carry_weight, 3), "price_reaction_bps": reaction,
            "flow_price_read": price_read, "absorption": absorption,
            "price_confirmed": price_confirmed, "venue_disagreement": venue_disagreement,
            "venue_consensus": venue_consensus,
            "flow_acceleration": flow.get("acceleration", "WAITING"),
            "venues_live": int(flow.get("venues_live") or 0)}


def _kalshi_quote_evidence(market):
    market = market or {}
    quotes = market.get("contract_quotes") or {}
    if not quotes.get("available") or market.get("quote_stale"):
        return {"available": False, "score": 0.0}
    updated = float(quotes.get("updated") or 0)
    age = time.time() - updated if updated else 9999.0
    if age < 0 or age > 20:
        return {"available": False, "score": 0.0, "age_seconds": round(age, 1)}
    for prefix in ("up", "down"):
        bid, ask = quotes.get(prefix + "_bid"), quotes.get(prefix + "_ask")
        if bid is not None and ask is not None:
            bid, ask = float(bid), float(ask)
            if bid < 0 or ask > 1 or ask < bid or ask - bid > 0.30:
                return {"available": False, "score": 0.0, "age_seconds": round(age, 1),
                        "reason": "Contract quote is crossed, outside binary bounds or too wide."}
    def midpoint(prefix):
        bid, ask = quotes.get(prefix + "_bid"), quotes.get(prefix + "_ask")
        bid = float(bid) if bid is not None else None
        ask = float(ask) if ask is not None else None
        return (bid + ask) / 2 if bid is not None and ask is not None else ask if ask is not None else bid
    up_mid, down_mid = midpoint("up"), midpoint("down")
    if up_mid is None or down_mid is None:
        return {"available": False, "score": 0.0, "age_seconds": round(age, 1)}
    score = max(-1.0, min(1.0, (up_mid - down_mid) * 1.5))
    return {"available": True, "score": round(score, 4), "up_mid": round(up_mid, 4),
            "down_mid": round(down_mid, 4), "age_seconds": round(age, 1)}

def build_state(frames, flow, book, exchanges, derivatives, previous=None, completed_frames=None, completed_1m_bars=None, kalshi_market=None):
    components=[]; technical_components=[]; factor_rows=[]; active_tf={}
    regime_adaptation={}
    for tf,base_weight in TF_WEIGHTS.items():
        item=frame_evidence(frames.get(tf,{}),tf)
        if item:
            # Small adaptive adjustment: short-term evidence gets slightly more influence
            # during active volatility; 1h remains a context input.
            weight=base_weight
            if tf=="1m" and item["volatility_regime"]=="EXPANDING": weight*=1.08
            if tf=="1h": weight*=0.92
            active_tf[tf]=weight
            regime_adaptation[tf]={"regime":item["volatility_regime"],
                                   "adx":item.get("adx"),
                                   "category_weights":item.get("category_weights",{})}
            components.append((tf,item["score"],weight))
            technical_components.append((tf,item["score"],weight))
            for factor in item["factors"]: factor_rows.append({**factor,"source":tf})
    grouped={}
    for item in factor_rows: grouped.setdefault(item["name"],[]).append(item)
    factor_rows=[]
    for name,items in grouped.items():
        weight_sum=sum(active_tf.get(item["source"],0) for item in items)
        avg=sum(item["score"]*active_tf.get(item["source"],0) for item in items)/max(weight_sum,1e-9)
        detail=" · ".join(f'{item["source"]}: {item["detail"]}' for item in items)
        factor_rows.append({"name":name,"category":items[0].get("category","other"),
                            "source":"MULTI-TF INDICATORS","score":round(avg,3),"detail":detail})
    flow_evidence=_spot_flow_evidence(flow)
    flow_score=flow_evidence["score"] if flow_evidence["available"] else None
    cvd=float(flow.get("round_cvd",0) or 0);round_total=float(flow.get("round_buy_volume",0) or 0)+float(flow.get("round_sell_volume",0) or 0)
    one_minute_flow=(flow.get("windows") or {}).get("1m") or {}
    one_minute_detail=(f"rolling 1m actual notional buy ${one_minute_flow.get('buy_usd',0):,.0f} / "
                       f"sell ${one_minute_flow.get('sell_usd',0):,.0f} across "
                       f"{one_minute_flow.get('trades',0)} unique prints" if one_minute_flow.get("available")
                       else "rolling 1m notional is warming")
    if round_total>0:
        cvd_score=max(-1,min(1,cvd/round_total*2.0))
        if flow_score is not None:
            # Recent aggressor flow and round CVD share Coinbase trade prints; combine them into one vote.
            participation_score=.70*flow_score+.30*cvd_score
            components.append(("trade_participation",participation_score,.90))
            factor_rows.append({"name":"Combined aggressor flow + round CVD","source":"Cross-exchange spot USD notional + Coinbase round CVD","score":round(participation_score,3),"detail":f"Composite spot pressure buy {flow.get('buy_percent',0):.1f}% / sell {flow.get('sell_percent',0):.1f}%; {one_minute_detail}; Coinbase round CVD {cvd:+.4f} BTC."})
        else:
            components.append(("round_cvd",cvd_score,.90))
            factor_rows.append({"name":"Current-round cumulative delta","source":"Coinbase trade prints · in-memory","score":round(cvd_score,3),"detail":f"Round CVD {cvd:+.4f} BTC; buy {flow.get('round_buy_volume',0):.4f} / sell {flow.get('round_sell_volume',0):.4f} BTC"})
    elif flow_score is not None:
        components.append(("aggressor_flow",flow_score,.90))
        factor_rows.append({"name":"Aggressor trade flow","source":"Cross-exchange BTC spot trades · 15s/1m/3m","score":round(flow_score,3),"detail":f"Composite pressure buy {flow.get('buy_percent',0):.1f}% / sell {flow.get('sell_percent',0):.1f}%; {one_minute_detail}; {flow.get('venues_live',0)} venues live"})
    avwap=flow.get("anchored_vwap")
    if avwap:
        ref=frames.get("1m",{}) if frames.get("1m",{}).get("ready") else frames.get("15m",{})
        if ref.get("ready"):
            ref_close=float(ref.get("close") or 0);ref_atr=max(float(ref.get("atr") or 0),abs(ref_close)*.00005,1e-9)
            avwap_score=_sign_score(ref_close-float(avwap),ref_atr*.25)
            components.append(("round_anchored_vwap",avwap_score,.06))
            factor_rows.append({"name":"Round-anchored VWAP","source":"Coinbase trade prints","score":round(avwap_score,3),"detail":f"Spot is {ref_close-float(avwap):+.2f} from round VWAP {float(avwap):,.2f}"})
    profile=flow.get("volume_profile") or {}
    if profile.get("available"):
        factor_rows.append({"name":"Trade-print volume profile","source":"Coinbase rolling sample","score":0.0,"detail":f"Approximate POC {profile.get('point_of_control'):,.0f} · {profile.get('sample_trades')} prints · neutral level context, not directional pressure"})
    if book.get("available"):
        book_score=max(-1,min(1,float(book.get("imbalance",0))*3))
        components.append(("order_book",book_score,.12))
        factor_rows.append({"name":"Order-book imbalance","source":"Coinbase L2","score":round(book_score,3),"detail":f"Bid depth {book.get('bid_depth',0):.4f} vs ask depth {book.get('ask_depth',0):.4f}"})
    kalshi_quotes=(kalshi_market or {}).get("contract_quotes") or {}
    if kalshi_quotes.get("available") and not (kalshi_market or {}).get("quote_stale") and kalshi_quotes.get("depth_imbalance") is not None:
        kalshi_depth_score=max(-1,min(1,float(kalshi_quotes.get("depth_imbalance") or 0)*2.5))
        components.append(("kalshi_contract_depth",kalshi_depth_score,.06))
        factor_rows.append({"name":"Kalshi contract-book depth","source":"Kalshi active BTC 15m order book","score":round(kalshi_depth_score,3),"detail":f"UP bid depth {kalshi_quotes.get('up_depth',0):,.2f} vs DOWN bid depth {kalshi_quotes.get('down_depth',0):,.2f}; 5-level depth imbalance is supporting evidence only."})
    quote_evidence=_kalshi_quote_evidence(kalshi_market)
    if quote_evidence["available"]:
        components.append(("kalshi_live_contract_price",quote_evidence["score"],.20))
        factor_rows.append({"name":"Live Kalshi UP / DOWN pricing","source":"Fresh active 15m contract quotes","score":round(quote_evidence["score"],3),"detail":f"UP midpoint {quote_evidence['up_mid']*100:.1f}¢ vs DOWN midpoint {quote_evidence['down_mid']*100:.1f}¢; quote age {quote_evidence['age_seconds']:.1f}s."})
    if derivatives.get("available"):
        funding=float(derivatives.get("funding_rate",0) or 0)
        funding_score=-max(-1,min(1,(abs(funding)-0.0001)/0.0004))*(1 if funding>0 else -1 if funding<0 else 0)*0.2
        if abs(funding)>=0.0001: components.append(("funding_crowding",funding_score,.035))
        factor_rows.append({"name":"Funding / open-interest context","source":"Binance USD-M derivatives","score":round(funding_score,3),"detail":f"Funding {funding*100:.4f}% · OI {derivatives.get('open_interest',0):,.2f} · OI change {derivatives.get('oi_change_pct') if derivatives.get('oi_change_pct') is not None else 'warming'}%"})
        oi_change=derivatives.get("oi_change_pct");price_change=derivatives.get("price_change_pct")
        if oi_change is not None and price_change is not None:
            # Small confirmation weight only: OI/price behavior is a context signal, not proof of long/short positioning.
            oi_score=(1 if price_change>0 else -1 if price_change<0 else 0)*(.20 if oi_change>0 else .08 if oi_change<0 else 0)
            components.append(("price_open_interest",oi_score,.035))
            factor_rows.append({"name":"Price / open-interest divergence","source":"Binance price + USD-M OI · 4m+ sample","score":round(oi_score,3),"detail":f"{derivatives.get('price_oi_context','MIXED')} · price {price_change:+.3f}% / OI {oi_change:+.3f}%; small contextual confirmation only"})
        if derivatives.get("liquidations",{}).get("available"):
            factor_rows.append({"name":"Liquidation context","source":"Derivatives feed","score":0.0,"detail":"Liquidation data available as context only"})
        else:
            factor_rows.append({"name":"Liquidations","source":"Derivatives feed","score":0.0,"detail":derivatives.get("liquidations",{}).get("reason","Unavailable; not included")})
    if exchanges.get("available"):
        factor_rows.append({"name":"Cross-exchange basis","source":"Coinbase vs Binance","score":0.0,"detail":f"Basis {float(exchanges.get('basis_bps',0)):+.2f} bps; divergence context only"})
    total=sum(w for _,_,w in components)
    score=sum(v*w for _,v,w in components)/total if total else 0.0
    technical_total=sum(w for _,_,w in technical_components)
    technical_score=sum(v*w for _,v,w in technical_components)/technical_total if technical_total else 0.0
    lean="UP" if score>.10 else "DOWN" if score<-.10 else "NEUTRAL"
    strength=round(clamp(50+abs(score)*43))
    technical_lean="UP" if technical_score>.10 else "DOWN" if technical_score<-.10 else "NEUTRAL"
    technical_strength=round(clamp(50+abs(technical_score)*43))
    ups=sum(w for _,v,w in components if v>.18); downs=sum(w for _,v,w in components if v<-.18)
    conflict=ups>0 and downs>0
    short_scores=[frames.get(tf,{}).get("score",0) for tf in ("1m","3m","5m","15m") if frames.get(tf,{}).get("ready")]
    hourly=frames.get("1h",{})
    hourly_conflict=bool(hourly.get("ready") and len(short_scores)>=2 and
                         ((sum(short_scores)/len(short_scores)>.8 and hourly.get("score",0)<-1) or
                          (sum(short_scores)/len(short_scores)<-.8 and hourly.get("score",0)>1)))
    prior=previous or {}
    deterioration=max(0,float(prior.get("strength",50))-strength) if prior.get("lean")==lean else 0
    flow_against=flow.get("available") and flow_score is not None and ((lean=="UP" and flow_score<-.25) or (lean=="DOWN" and flow_score>.25))
    flipped=prior.get("lean") in ("UP","DOWN") and lean in ("UP","DOWN") and prior.get("lean")!=lean
    opposing_weight=downs if lean=="UP" else ups if lean=="DOWN" else max(ups,downs)
    opposing_pct=round(100*opposing_weight/max(total,1e-9))
    # Fast completed-candle evidence can warn of a turn before the broader lean changes.
    fast_items=[frame_evidence(frames.get(tf,{}),tf) for tf in ("1m","3m","5m")]
    fast_items=[x for x in fast_items if x]
    fast_score=sum(x["score"] for x in fast_items)/len(fast_items) if fast_items else 0.0
    fast_against=bool((lean=="DOWN" and fast_score>.18) or (lean=="UP" and fast_score<-.18))
    flip=round(clamp(opposing_pct*.44+deterioration*.60+(16 if flow_against else 0)+(12 if conflict else 0)+(16 if hourly_conflict else 0)+(12 if fast_against else 0)+(20 if flipped else 0)))
    risk="HIGH" if flip>=70 else "ELEVATED" if flip>=42 else "LOW"
    # Fast confirmation is built around completed 1m and 5m candles.
    # The still-forming 1m candle can influence lean, but never confirmation.
    closed_frames=completed_frames or {}
    closed_items={tf:frame_evidence(closed_frames.get(tf,{}),tf) for tf in ("1m","3m","5m","15m")}
    closed_scores={tf:(item["score"] if item else None) for tf,item in closed_items.items()}
    fast_scores={tf:closed_scores.get(tf) for tf in ("1m","3m","5m")}
    fast_ready=all(fast_scores.get(tf) is not None for tf in ("1m","3m","5m"))
    up_core=fast_ready and all(fast_scores[tf]>.08 for tf in ("1m","3m","5m"))
    down_core=fast_ready and all(fast_scores[tf]<-.08 for tf in ("1m","3m","5m"))
    recent_1m=list(completed_1m_bars or [])[-3:]
    body_dirs=[1 if float(b.get("close",0))>float(b.get("open",0)) else -1 if float(b.get("close",0))<float(b.get("open",0)) else 0 for b in recent_1m]
    up_persistence=len(body_dirs)>=2 and body_dirs[-1]==1 and sum(1 for x in body_dirs if x==1)>=2
    down_persistence=len(body_dirs)>=2 and body_dirs[-1]==-1 and sum(1 for x in body_dirs if x==-1)>=2
    fast_score=(fast_scores["1m"]*.50+fast_scores["3m"]*.30+fast_scores["5m"]*.20) if fast_ready else 0.0
    def momentum_ok(direction):
        # Momentum confirmation is intentionally sourced from fast charts only.
        for tf in ("1m","3m","5m"):
            f=closed_frames.get(tf,{})
            if not f.get("ready"): continue
            macd=float(f.get("macd_histogram") or 0); rsi=float(f.get("rsi") or 50)
            pdi=float(f.get("plus_di") or 0); mdi=float(f.get("minus_di") or 0); adx=float(f.get("adx") or 0)
            if direction=="UP" and ((macd>0 and rsi>=51) or (adx>=15 and pdi>mdi)): return True
            if direction=="DOWN" and ((macd<0 and rsi<=49) or (adx>=15 and mdi>pdi)): return True
        return False
    flow_venues=int(flow.get("venues_live",0) or 0)
    flow_veto_up=bool(flow.get("available") and flow_score is not None and ((flow_venues>=2 and flow_score<-.40) or (flow_venues==1 and flow_score<-.75)))
    flow_veto_down=bool(flow.get("available") and flow_score is not None and ((flow_venues>=2 and flow_score>.40) or (flow_venues==1 and flow_score>.75)))
    book_veto_up=bool(book.get("available") and float(book.get("imbalance",0))<-.30)
    book_veto_down=bool(book.get("available") and float(book.get("imbalance",0))>.30)
    # A lagging/neutral 15m candle only adds caution; it does not veto aligned fast charts.
    fifteen_score=closed_scores.get("15m")
    fifteen_opposes_up=fifteen_score is not None and fifteen_score<-.45
    fifteen_opposes_down=fifteen_score is not None and fifteen_score>.45
    up_context_ok=not fifteen_opposes_up or fast_score>=.30
    down_context_ok=not fifteen_opposes_down or fast_score<=-.30
    up_confirm=up_core and up_persistence and fast_score>=.15 and len(components)>=3 and momentum_ok("UP") and up_context_ok and not (flow_veto_up or book_veto_up)
    down_confirm=down_core and down_persistence and fast_score<=-.15 and len(components)>=3 and momentum_ok("DOWN") and down_context_ok and not (flow_veto_down or book_veto_down)
    confirmed="UP" if up_confirm else "DOWN" if down_confirm else "WAIT"
    confirmation_details={
      "method":"Completed 1m + 3m + 5m fast-candle agreement; 1m 2-of-3 persistence; 15m soft context; 1h background only",
      "fast_timeframes":["1m","3m","5m"],
      "completed_timeframes":[tf for tf,item in closed_items.items() if item],
      "timeframe_scores":{tf:round(v,3) if v is not None else None for tf,v in closed_scores.items()},
      "fast_timeframe_scores":{tf:round(v,3) if v is not None else None for tf,v in fast_scores.items()},
      "fast_combined_score":round(fast_score,3),
      "one_minute_candle_sequence":body_dirs,
      "one_minute_persistence_up":up_persistence,
      "one_minute_persistence_down":down_persistence,
      "fifteen_minute_context":"STRONG OPPOSING" if (fifteen_opposes_up if confirmed=="UP" else fifteen_opposes_down if confirmed=="DOWN" else False) else "ALIGNED / NEUTRAL / NOT BLOCKING",
      "hourly_context":"BACKGROUND ONLY; DOES NOT VETO FAST CONFIRMATION",
      "momentum_confirmed":momentum_ok(confirmed) if confirmed!="WAIT" else False,
      "flow_or_book_veto":(flow_veto_up or book_veto_up) if confirmed=="UP" else (flow_veto_down or book_veto_down) if confirmed=="DOWN" else False,
      "reason":"Completed 1m, 3m and 5m evidence agree, the latest 1m candle is supported by a 2-of-3 candle sequence, fast momentum confirms, and live flow/book does not strongly oppose. 15m is only a soft context check." if confirmed!="WAIT" else "Waiting for completed 1m and 5m agreement, a persistent 1m candle sequence, fast momentum support, and no strong opposing live flow/book."
    }
    direction="bullish" if score>.10 else "bearish" if score<-.10 else "balanced"
    regimes=[frames[t].get("volatility_regime") for t in ("1m","3m","5m","15m") if frames.get(t,{}).get("ready")]
    vol_regime="EXPANDING" if regimes.count("EXPANDING")>=2 else "COMPRESSED" if regimes.count("COMPRESSED")>=2 else "NORMAL / MIXED"
    reason=f"{direction.title()} multi-source lean from {len(components)} active evidence groups; fast timeframes drive the round while 1h supplies broader context."
    return {
      "lean":lean,"strength":strength,"technical_lean":technical_lean,"technical_strength":technical_strength,
      "directional_score":round(score,4),"technical_directional_score":round(technical_score,4),"spot_flow_evidence":flow_evidence,"confirmed":confirmed,"confirmation_details":confirmation_details,
      "flip_risk":flip,"flip_risk_level":risk,"fast_timeframe_reversal_warning":fast_against,"fast_timeframe_score":round(fast_score,3),
      "flip_warning":("POSSIBLE BULLISH REVERSAL" if lean=="DOWN" else "POSSIBLE BEARISH REVERSAL" if lean=="UP" else "DIRECTION UNRESOLVED") if flip>=30 else "No strong opposing reversal evidence",
      "opposing_sources":opposing_pct,"conflict":conflict,"hourly_conflict":hourly_conflict,
      "timeframe_weights":{k:round(v,3) for k,v in active_tf.items()},
      "regime_adaptation":{"method":"Deterministic category multipliers adapt evidence weighting to volatility and ADX; not learned from outcomes.","timeframes":regime_adaptation},
      "volatility_intelligence":{"regime":vol_regime,"timeframes":{t:{"atr_pct":frames[t].get("atr_pct"),"bb_width_pct":frames[t].get("bb_width_pct")} for t in frames if frames[t].get("ready")}},
      "sources_used":[x[0] for x in components],"supporting_evidence":factor_rows,
      "spot_flow_weight_target":0.30,"spot_flow_evidence":flow_evidence,
      "evidence_summary":{"up_weight":round(ups,3),"down_weight":round(downs,3),"active_weight":round(total,3),"active_groups":len(components)},
      "frames":frames,"flow":flow,"order_book":book,"exchanges":exchanges,"derivatives":derivatives,
      "reason":reason,
      "data_notes":["1m/5m/15m drive immediate 15m decisions; 1h is broader context.","Volatility regime describes movement conditions, not direction.","Cross-exchange basis, OI changes and funding remain context until reliable matched history supports interpretation.","Candle patterns are discounted unless relative volume supports them; divergence and structure events are warnings, not standalone entries.","Volume Profile is an approximate rolling trade-print POC, not full-exchange volume-at-price.","Liquidations are explicitly unavailable unless a reliable feed is connected.","Unavailable or stale sources are excluded rather than fabricated."]
    }


def build_swing_levels(frames, spot, price_action=None):
    """Combine confirmed frame pivots with the shared completed-candle swing-zone reader."""
    levels_by_timeframe = {}
    supports = []
    resistances = []
    pa_frames = (price_action or {}).get("timeframes") or {}
    for tf in ("1m", "3m", "5m", "15m"):
        structure = (frames.get(tf) or {}).get("structure") or {}
        pa = pa_frames.get(tf) or {}
        pa_res = pa.get("resistance") if pa.get("ready") else None
        pa_sup = pa.get("support") if pa.get("ready") else None
        high = pa_res.get("price") if pa_res else structure.get("swing_high")
        low = pa_sup.get("price") if pa_sup else structure.get("swing_low")
        item = {"timeframe": tf, "event": pa.get("event", structure.get("event", "NONE")),
                "label": pa.get("status", structure.get("label", "BUILDING")),
                "support": float(low) if low is not None else None,
                "resistance": float(high) if high is not None else None,
                "support_zone": pa_sup, "resistance_zone": pa_res,
                "support_strength": pa_sup.get("strength") if pa_sup else None,
                "resistance_strength": pa_res.get("strength") if pa_res else None}
        levels_by_timeframe[tf] = item
        if spot and low is not None:
            zone_low = float(pa_sup.get("low", low)) if pa_sup else float(low)
            zone_high = float(pa_sup.get("high", low)) if pa_sup else float(low)
            if zone_low <= float(spot):
                supports.append({**item, "price": float(low),
                    "distance": max(0.0, float(spot)-zone_high)})
        if spot and high is not None:
            zone_low = float(pa_res.get("low", high)) if pa_res else float(high)
            zone_high = float(pa_res.get("high", high)) if pa_res else float(high)
            if zone_high >= float(spot):
                resistances.append({**item, "price": float(high),
                    "distance": max(0.0, zone_low-float(spot))})
    supports.sort(key=lambda x: (x["distance"], 0 if x["timeframe"] == "1m" else 1,
                                -(x.get("support_strength") or 0)))
    resistances.sort(key=lambda x: (x["distance"], 0 if x["timeframe"] == "1m" else 1,
                                   -(x.get("resistance_strength") or 0)))
    return {
        "available": bool(supports or resistances),
        "levels_by_timeframe": levels_by_timeframe,
        "supports": supports[:4], "resistances": resistances[:4],
        "nearest_support": supports[0] if supports else None,
        "nearest_resistance": resistances[0] if resistances else None,
        "note": "1m-led completed-candle zones with 3m/5m confirmation; provisional extremes are labeled and down-weighted."
    }


def build_market_path_forecast(frames, completed_frames=None, completed_1m_bars=None,
                               active_1m_bar=None, market=None, spot=None,
                               settlement_prediction=None, quote_momentum=None,
                               previous_path=None, flow=None):
    """Stable short-term path forecast: completed history leads, live candle is a small early-warning input."""
    if not spot:
        return {"available": False, "status": "WAITING FOR LIVE SPOT", "reason": "Live BTC price is unavailable."}
    completed_frames = completed_frames or {}
    completed_1m_bars = list(completed_1m_bars or [])
    previous_path = previous_path or {}
    ticker = (market or {}).get("ticker")
    if previous_path.get("ticker") != ticker:
        previous_path = {}

    timeframe_scores = {}
    closed_scores = {}
    rolling_scores = {}
    for tf in ("1m", "3m", "5m"):
        live_item = frame_evidence(frames.get(tf, {}), tf)
        closed_item = frame_evidence(completed_frames.get(tf, {}), tf)
        rolling = (frames.get(tf, {}).get("rolling") or {})
        timeframe_scores[tf] = round(live_item["score"], 3) if live_item else None
        closed_scores[tf] = round(closed_item["score"], 3) if closed_item else None
        rolling_scores[tf] = float(rolling.get("score", 0) or 0) if rolling.get("ready") else None

    # Blend live indicators with completed-candle indicators and the 15-candle
    # sequence. An unfinished candle can influence the read, but cannot dominate it.
    blended_scores = {}
    for tf in ("1m", "3m", "5m"):
        parts = []
        if timeframe_scores[tf] is not None:
            parts.append((timeframe_scores[tf], 0.20))
        if closed_scores[tf] is not None:
            parts.append((closed_scores[tf], 0.40))
        if rolling_scores[tf] is not None:
            parts.append((rolling_scores[tf], 0.40))
        blended_scores[tf] = (sum(v*w for v,w in parts) / sum(w for _,w in parts)) if parts else None

    active_move = 0.0
    active_atr = 0.0
    active_volume = 0.0
    impulse_score = 0.0
    if active_1m_bar:
        active_open = float(active_1m_bar.get("open") or spot)
        active_move = float(spot) - active_open
        one = frames.get("1m", {})
        active_atr = max(float(one.get("atr") or 0), float(spot) * 0.00005)
        active_volume = float(active_1m_bar.get("volume") or 0)
        impulse_scale = max(active_atr * 0.45, float(spot) * 0.00012)
        impulse_score = tanh(active_move / max(impulse_scale, 1e-9))

    # 1m is the primary live path driver; 3m and 5m confirm its move.
    tf_weights = {"1m": 0.55, "3m": 0.27, "5m": 0.18}
    active = [(tf, blended_scores[tf], tf_weights[tf]) for tf in tf_weights if blended_scores[tf] is not None]
    active_weight = sum(x[2] for x in active)
    combined = sum(score * weight for _, score, weight in active) / max(active_weight, 1e-9) if active else 0.0
    # Intrabar impulse is a warning only. It cannot independently flip the path.
    technical_path_score = max(-1.0, min(1.0, combined + impulse_score * 0.06))
    flow_evidence = _spot_flow_evidence(flow)
    flow_score = flow_evidence["score"] if flow_evidence["available"] else 0.0
    quote_score = float((quote_momentum or {}).get("price_score") or 0.0)
    path_parts = [(technical_path_score, 0.50)]
    if flow_evidence["available"]: path_parts.append((flow_score, 0.35))
    if (quote_momentum or {}).get("price_available"): path_parts.append((quote_score, 0.15))
    path_weight = sum(weight for _, weight in path_parts)
    combined = sum(value * weight for value, weight in path_parts) / max(path_weight, 1e-9)

    bodies = []
    for bar in completed_1m_bars[-15:]:
        op = float(bar.get("open") or 0)
        cl = float(bar.get("close") or 0)
        bodies.append(1 if cl > op else -1 if cl < op else 0)
    persistence = sum(bodies[-5:]) / max(len(bodies[-5:]), 1) if bodies else 0.0

    up_votes = sum(1 for tf in ("1m", "3m", "5m") if blended_scores[tf] is not None and blended_scores[tf] > 0.12)
    down_votes = sum(1 for tf in ("1m", "3m", "5m") if blended_scores[tf] is not None and blended_scores[tf] < -0.12)
    acceleration_threshold = max(active_atr * 0.85, float(spot) * 0.0010) if active_atr else float(spot) * 0.0010
    explosive_up = bool(active_1m_bar and active_move >= acceleration_threshold and impulse_score >= 0.65)
    explosive_down = bool(active_1m_bar and active_move <= -acceleration_threshold and impulse_score <= -0.65)

    flow_up = flow_evidence["available"] and flow_score >= 0.38
    flow_down = flow_evidence["available"] and flow_score <= -0.38
    up_support = up_votes >= 2 or (up_votes >= 1 and flow_up)
    down_support = down_votes >= 2 or (down_votes >= 1 and flow_down)
    raw_candidate = "UP" if combined >= 0.20 and up_support else "DOWN" if combined <= -0.20 and down_support else "SIDEWAYS"
    flow_conflict = bool(flow_evidence["available"] and abs(flow_score) >= 0.30 and
                          ((flow_score > 0 and technical_path_score < -0.12) or
                           (flow_score < 0 and technical_path_score > 0.12)))
    quote_conflict = bool((quote_momentum or {}).get("price_available")
        and abs(quote_score) >= 0.75 and quote_score * technical_path_score < -0.09)
    market_conflict = flow_conflict or quote_conflict
    last_closed_ts = int(completed_1m_bars[-1].get("time", 0)) if completed_1m_bars else 0
    has_prior_path = bool(previous_path.get("side"))
    stable_side = previous_path.get("side", "SIDEWAYS")
    candidate = previous_path.get("candidate")
    candidate_samples = int(previous_path.get("candidate_samples", 0) or 0)
    last_sample = int(previous_path.get("last_sample", 0) or 0)

    # Only count a confirmation when a NEW completed 1m candle arrives.
    if not has_prior_path and raw_candidate in ("UP", "DOWN"):
        stable_side = raw_candidate
        candidate, candidate_samples = None, 0
    elif raw_candidate == stable_side:
        candidate, candidate_samples = None, 0
    elif raw_candidate == "SIDEWAYS":
        candidate, candidate_samples = "SIDEWAYS", candidate_samples + (1 if last_closed_ts and last_closed_ts != last_sample else 0)
        if candidate_samples >= 3:
            stable_side = "SIDEWAYS"
            candidate, candidate_samples = None, 0
    else:
        if raw_candidate != candidate:
            candidate, candidate_samples = raw_candidate, 0
        if last_closed_ts and last_closed_ts != last_sample:
            candidate_samples += 1
        # A true path change needs two distinct completed 1m closes and
        # multi-timeframe agreement. A single green/red candle is insufficient.
        if candidate_samples >= 2 and ((raw_candidate == "UP" and up_votes >= 2) or (raw_candidate == "DOWN" and down_votes >= 2)):
            stable_side = raw_candidate
            candidate, candidate_samples = None, 0

    if last_closed_ts:
        last_sample = last_closed_ts

    if stable_side == "UP":
        status = "BULLISH CONTINUATION" if combined >= 0.20 and up_support else "BULLISH TREND · PULLBACK WATCH"
        if explosive_down:
            status = "COUNTERTREND DOWN IMPULSE · CONFIRMATION PENDING"
    elif stable_side == "DOWN":
        status = "BEARISH CONTINUATION" if combined <= -0.20 and down_support else "BEARISH TREND · PULLBACK WATCH"
        if explosive_up:
            status = "COUNTERTREND UP IMPULSE · CONFIRMATION PENDING"
    else:
        status = "BULLISH PRESSURE BUILDING" if raw_candidate == "UP" else "BEARISH PRESSURE BUILDING" if raw_candidate == "DOWN" else "MIXED / CONSOLIDATING"
        if explosive_up or explosive_down:
            status = "INTRABAR IMPULSE · AWAITING CLOSE"

    if market_conflict:
        if flow_conflict and quote_conflict and flow_score > 0 and quote_score > 0:
            status = "BUYING PRESSURE + UP REPRICING VS BEARISH CHART · REVERSAL WATCH"
        elif flow_conflict:
            status = "BUYING PRESSURE VS BEARISH CHART · REVERSAL WATCH" if flow_score > 0 else "SELLING PRESSURE VS BULLISH CHART · REVERSAL WATCH"
        else:
            status = "UP CONTRACT REPRICING VS BEARISH CHART · REVERSAL WATCH" if quote_score > 0 else "DOWN CONTRACT REPRICING VS BULLISH CHART · REVERSAL WATCH"

    held = (settlement_prediction or {}).get("side")
    opposing = (held == "BELOW" and (combined >= 0.20 or explosive_up)) or (held == "ABOVE" and (combined <= -0.20 or explosive_down))
    strong_opposing = (held == "BELOW" and combined >= 0.42 and up_votes >= 2) or (held == "ABOVE" and combined <= -0.42 and down_votes >= 2)
    thesis_status = "FLOW + KALSHI / CHART DISAGREEMENT" if flow_conflict and quote_conflict else "FLOW / CHART DISAGREEMENT" if flow_conflict else "KALSHI / CHART DISAGREEMENT" if quote_conflict else "INVALIDATION PRESSURE" if strong_opposing else "OPPOSING MOMENTUM BUILDING" if opposing else "NO STRONG OPPOSING PRESSURE"

    strike = None
    distance = None
    seconds = int((market or {}).get("seconds_remaining") or 0)
    recovery = "STRIKE DATA UNAVAILABLE"
    expected_remaining = None
    if market and market.get("floor_strike"):
        strike = float(market["floor_strike"])
        distance = float(spot) - strike
        atr1 = float((frames.get("1m") or {}).get("atr") or 0)
        atr3 = float((frames.get("3m") or {}).get("atr") or 0)
        atr5 = float((frames.get("5m") or {}).get("atr") or 0)
        estimates = [x for x in (atr1, atr3 / (3 ** 0.5) if atr3 else 0, atr5 / (5 ** 0.5) if atr5 else 0) if x > 0]
        if estimates and seconds > 0:
            per_minute = sum(estimates) / len(estimates)
            expected_remaining = per_minute * (max(seconds, 1) / 60) ** 0.5
            gap = abs(distance)
            recovery = "ALREADY ABOVE STRIKE" if distance >= 0 else "WITHIN ESTIMATED MOVE RANGE" if gap <= expected_remaining else "LARGE MOVE REQUIRED"
        elif distance is not None:
            recovery = "BUILDING VOLATILITY HISTORY"

    quote_momentum = quote_momentum or {}
    quote_alert = quote_momentum.get("alert", False)
    if quote_alert and quote_momentum.get("side") in ("UP", "DOWN"):
        quote_side = quote_momentum["side"]
        if (quote_side == "UP" and held == "BELOW") or (quote_side == "DOWN" and held == "ABOVE"):
            thesis_status = "KALSHI / SETTLEMENT DISAGREEMENT"

    next_memory = {"ticker": ticker, "side": stable_side, "candidate": candidate,
                   "candidate_samples": candidate_samples, "last_sample": last_sample}
    return {
        "available": bool(active), "status": status, "side": stable_side,
        "candidate_side": candidate, "candidate_confirmation_candles": candidate_samples,
        "score": round(combined, 3), "technical_score": round(technical_path_score, 3),
        "spot_flow_score": round(flow_score, 3) if flow_evidence["available"] else None,
        "spot_flow": flow_evidence, "flow_chart_conflict": flow_conflict,
        "kalshi_quote_conflict": quote_conflict, "market_evidence_conflict": market_conflict,
        "kalshi_quote_score": quote_score if (quote_momentum or {}).get("price_available") else None,
        "strength_index": round(clamp(50 + abs(combined) * 50)),
        "timeframe_scores": timeframe_scores, "completed_timeframe_scores": closed_scores,
        "rolling_15_scores": rolling_scores, "blended_timeframe_scores": blended_scores,
        "timeframe_weights": tf_weights, "up_votes": up_votes, "down_votes": down_votes,
        "active_1m_move": round(active_move, 2), "active_1m_impulse_score": round(impulse_score, 3),
        "active_1m_volume": round(active_volume, 6), "one_minute_candle_sequence": bodies,
        "candle_persistence_score": round(persistence, 3),
        "explosive_move": "UP" if explosive_up else "DOWN" if explosive_down else None,
        "thesis_status": thesis_status, "opposes_settlement_prediction": bool(opposing),
        "strongly_opposes_settlement_prediction": bool(strong_opposing),
        "path_memory": next_memory, "strike_price": strike,
        "distance_to_strike": round(distance, 2) if distance is not None else None,
        "estimated_remaining_move": round(expected_remaining, 2) if expected_remaining is not None else None,
        "strike_recovery_status": recovery, "seconds_remaining": seconds,
        "kalshi_repricing": quote_momentum,
        "reason": "Path combines 1m/3m/5m chart structure, high-weight spot aggressor flow and fresh Kalshi contract repricing. Strong flow opposing the chart is surfaced as a reversal watch instead of being hidden by bearish continuation."
    }

def build_kalshi_prediction(market, spot, frames, directional_score, technical_confirmation="WAIT", bars_by_tf=None, flow=None, price_action=None, swing_frames=None):
    if not market or not market.get("available") or not spot:
        reason=market.get("reason","Waiting for the active Kalshi BTC 15-minute market and its published strike.") if market else "Waiting for Kalshi market discovery."
        return {"available":False,"side":"WAIT","confirmed_side":"WAIT","strength":0,"reason":reason}
    try:
        strike=float(market["floor_strike"]);spot=float(spot);seconds=max(0,int(market.get("seconds_remaining",0)))
    except (TypeError,ValueError,KeyError):
        return {"available":False,"side":"WAIT","confirmed_side":"WAIT","strength":0,"reason":"Kalshi market data is incomplete; no strike prediction is being issued."}
    if strike<=0 or seconds<=0:
        return {"available":False,"side":"WAIT","confirmed_side":"WAIT","strength":0,"reason":"The current Kalshi market is closing or its strike is invalid."}
    fast_items={tf:frame_evidence(frames.get(tf,{}),tf) for tf in ("1m","3m","5m")}
    fast_scores={tf:(item["score"] if item else None) for tf,item in fast_items.items()}
    fast_ready=all(fast_scores.get(tf) is not None for tf in ("1m","3m","5m"))
    fast_weights={"1m":.50,"3m":.30,"5m":.20}
    active_fast=[tf for tf in fast_weights if fast_scores.get(tf) is not None]
    fast_score=sum(float(fast_scores[tf])*fast_weights[tf] for tf in active_fast)/sum(fast_weights[tf] for tf in active_fast) if active_fast else 0.0
    distance=spot-strike
    if distance<0:
        gap_status="UPWARD MOMENTUM IS CLOSING THE GAP" if fast_score>.08 else "DOWNWARD MOMENTUM IS WIDENING THE GAP" if fast_score<-.08 else "GAP MOMENTUM IS NEUTRAL"
    else:
        gap_status="UPWARD MOMENTUM IS BUILDING THE CUSHION" if fast_score>.08 else "DOWNWARD MOMENTUM IS ERODING THE CUSHION" if fast_score<-.08 else "CUSHION MOMENTUM IS NEUTRAL"
    horizons=(("1m",60,.35),("3m",180,.30),("5m",300,.20),("15m",900,.15))
    projections=[]
    for tf,period,weight in horizons:
        frame=frames.get(tf,{})
        atr=float(frame.get("atr") or 0) if frame.get("ready") else 0
        if atr>0: projections.append((atr*(max(seconds,15)/period)**.5,weight,tf))
    total_weight=sum(x[1] for x in projections)
    atr_projection=sum(v*w for v,w,_ in projections)/total_weight if total_weight else spot*.0005*(max(seconds,15)/900)**.5
    bars_by_tf=bars_by_tf or {}
    market_open=float(market.get("open_ts") or 0)
    round_bars=[b for b in bars_by_tf.get("1m",[]) if float(b.get("time",0))>=market_open]
    round_projection=None
    realized_weight=0.0
    if len(round_bars)>=4:
        closes=[float(b["close"]) for b in round_bars if float(b.get("close") or 0)>0]
        returns=[abs(closes[j]/closes[j-1]-1) for j in range(1,len(closes)) if closes[j-1]>0]
        if len(returns)>=3:
            realized=sum(returns[-8:])/len(returns[-8:])
            round_projection=spot*realized*(max(seconds,15)/60)**.5
            realized_weight=min(.35,.15+max(0,len(returns)-3)*.04)
    base_move=(1-realized_weight)*atr_projection+realized_weight*round_projection if round_projection is not None else atr_projection
    regimes=[frames[t].get("volatility_regime") for t in ("1m","5m","15m") if frames.get(t,{}).get("ready")]
    expanding=regimes.count("EXPANDING");compressed=regimes.count("COMPRESSED")
    regime_multiplier=1.12 if expanding>=2 else .90 if compressed>=2 else 1.0
    momentum_multiplier=1.08 if abs(fast_score)>=.50 else 1.0
    adaptive_multiplier=max(.82,min(1.28,regime_multiplier*momentum_multiplier))
    expected=max(base_move*adaptive_multiplier,spot*.00008)
    directional=float(directional_score or 0)
    trend=tanh(directional*2.2)
    fast_component=tanh(fast_score*2.0)
    elapsed=max(0.0,min(1.0,1.0-seconds/900.0))
    # Keep the 1m-led chart family primary while retaining strike cushion,
    # actual spot participation and fresh Kalshi pricing as distinct evidence.
    # Fixed shares when all independent inputs are live: chart is primary,
    # spot flow is substantial, Kalshi pricing is separate, and strike cushion
    # remains a smaller settlement-context input.
    distance_weight=.15
    chart_weight=.45
    flow_evidence=_spot_flow_evidence(flow)
    flow_weight=.30 if flow_evidence["available"] else 0.0
    quote_evidence=_kalshi_quote_evidence(market)
    quote_weight=.10 if quote_evidence["available"] else 0.0
    raw_weights=[distance_weight,chart_weight,flow_weight,quote_weight]
    weight_total=sum(raw_weights)
    if flow_evidence["available"] and quote_evidence["available"]:
        # Preserve the explicitly designed shares exactly when all inputs exist.
        distance_weight,chart_weight,flow_weight,quote_weight=.15,.45,.30,.10
    else:
        distance_weight,chart_weight,flow_weight,quote_weight=[w/weight_total for w in raw_weights]
    fast_weight=round(chart_weight*.65,3)
    broad_weight=round(chart_weight-fast_weight,3)
    chart_component=fast_component*.65+trend*.35
    distance_score=tanh((distance/max(expected,1e-9))*.90)
    flow_component=flow_evidence["score"] if flow_evidence["available"] else 0.0
    quote_component=quote_evidence["score"] if quote_evidence["available"] else 0.0
    combined=distance_weight*distance_score+chart_weight*chart_component+flow_weight*flow_component+quote_weight*quote_component
    # Explicit late-round feasibility adjustment: a side that requires crossing
    # farther than the remaining volatility budget is penalized, not blindly vetoed.
    distance_z=distance/max(expected,1e-9)
    late_feasibility_adjustment=0.0
    if seconds <= 180 and abs(distance_z) >= 1.15:
        late_strength=min(0.22,(abs(distance_z)-1.15)*0.12)
        late_feasibility_adjustment=late_strength if distance>0 else -late_strength
        combined=max(-1.0,min(1.0,combined+late_feasibility_adjustment))
    drift_factor=max(-.16,min(.16,fast_score*.14+directional*.03+flow_component*.08+quote_component*.04))
    projected_center=spot+expected*drift_factor
    expected_low=projected_center-expected
    expected_high=projected_center+expected
    pa_15m=(price_action or {}).get("timeframes",{}).get("15m",{})
    pa_15m_res=pa_15m.get("resistance") if pa_15m.get("ready") else None
    pa_15m_sup=pa_15m.get("support") if pa_15m.get("ready") else None
    swing_high=pa_15m_res.get("price") if pa_15m_res else None
    swing_low=pa_15m_sup.get("price") if pa_15m_sup else None
    resistance=(float(swing_high)-spot) if swing_high is not None else None
    support=(spot-float(swing_low)) if swing_low is not None else None
    magnet=None;magnet_distance=None;structure_adjustment=1.0
    if resistance is not None and 0<=resistance<=expected*.45:
        magnet="NEAR RESISTANCE";magnet_distance=resistance
    elif support is not None and 0<=support<=expected*.45:
        magnet="NEAR SUPPORT";magnet_distance=support
    # Directional location penalties are applied once below using the
    # strength-weighted 1m-led zone, avoiding a second overlapping 15m penalty.
    swing_levels=build_swing_levels(swing_frames if swing_frames is not None else frames,spot,price_action)
    nearest_resistance=swing_levels.get("nearest_resistance")
    nearest_support=swing_levels.get("nearest_support")
    swing_adjustment=0.0
    # Respect nearby confirmed swing levels as real location constraints.
    # A bullish score approaching overhead supply is discounted more strongly;
    # support applies the symmetric adjustment to bearish calls. This remains
    # inside the existing settlement score (not a new independent evidence vote).
    resistance_distance = nearest_resistance.get("distance") if nearest_resistance else None
    support_distance = nearest_support.get("distance") if nearest_support else None
    obstacle_context = {"status": "CLEAR", "blocking_side": None, "strength": 0.0,
                         "distance": None, "zone": None}
    if combined > 0 and resistance_distance is not None:
        obstacle = nearest_resistance or {}
        strength = float(obstacle.get("resistance_strength") or
                         (obstacle.get("resistance_zone") or {}).get("strength") or 0.20)
        resistance_active = (obstacle.get("resistance_zone") or {}).get("status") != "BREAKOUT ACCEPTED / RETEST HELD"
        if resistance_active and resistance_distance <= expected * 0.30:
            swing_adjustment = -min(0.18, 0.045 + 0.135*strength)
        elif resistance_active and resistance_distance <= expected * 0.60:
            swing_adjustment = -min(0.12, 0.025 + 0.095*strength)
        elif resistance_active and resistance_distance <= expected:
            swing_adjustment = -min(0.06, 0.01 + 0.05*strength)
        if resistance_active and resistance_distance <= expected*.60:
            obstacle_context = {"status": "RESISTANCE BLOCKING UPSIDE", "blocking_side": "ABOVE",
                "strength": round(strength,3), "distance": round(resistance_distance,2),
                "zone": obstacle.get("resistance_zone"), "timeframe": obstacle.get("timeframe")}
    elif combined < 0 and support_distance is not None:
        obstacle = nearest_support or {}
        strength = float(obstacle.get("support_strength") or
                         (obstacle.get("support_zone") or {}).get("strength") or 0.20)
        support_active = (obstacle.get("support_zone") or {}).get("status") != "BREAKOUT ACCEPTED / RETEST HELD"
        if support_active and support_distance <= expected * 0.30:
            swing_adjustment = min(0.18, 0.045 + 0.135*strength)
        elif support_active and support_distance <= expected * 0.60:
            swing_adjustment = min(0.12, 0.025 + 0.095*strength)
        elif support_active and support_distance <= expected:
            swing_adjustment = min(0.06, 0.01 + 0.05*strength)
        if support_active and support_distance <= expected*.60:
            obstacle_context = {"status": "SUPPORT HOLDING DOWNSIDE", "blocking_side": "BELOW",
                "strength": round(strength,3), "distance": round(support_distance,2),
                "zone": obstacle.get("support_zone"), "timeframe": obstacle.get("timeframe")}
    combined=max(-1.0,min(1.0,combined+swing_adjustment))
    hourly_item=frame_evidence(frames.get("1h",{}),"1h")
    hourly_score=hourly_item["score"] if hourly_item else 0.0
    hourly_side="UP" if hourly_score>.10 else "DOWN" if hourly_score<-.10 else "MIXED"
    side="ABOVE" if combined>=.12 else "BELOW" if combined<=-.12 else "NEUTRAL"
    # A directional call must have at least one actual directional evidence
    # family behind it. Strike distance alone can describe position, but cannot
    # manufacture an UP/DOWN signal when chart, spot participation and Kalshi
    # repricing provide no support for that side.
    directional_support = {
        "chart": chart_component,
        "spot_flow": flow_component if flow_evidence["available"] else None,
        "kalshi": quote_component if quote_evidence["available"] else None,
    }
    support_threshold = 0.10
    supporting_sources = [
        name for name, value in directional_support.items()
        if value is not None and value * (1 if side == "ABOVE" else -1) >= support_threshold
    ] if side in ("ABOVE", "BELOW") else []
    opposing_sources = [
        name for name, value in directional_support.items()
        if value is not None and value * (1 if side == "ABOVE" else -1) <= -support_threshold
    ] if side in ("ABOVE", "BELOW") else []
    unsupported_direction = side in ("ABOVE", "BELOW") and not supporting_sources

    # Late-round settlement reality check: fresh Kalshi pricing is the direct
    # market estimate of the binary outcome, not just another small vote.
    # Keep early momentum separate from the settlement-side decision.
    settlement_feasibility_override = None
    quote_up = quote_evidence.get("up_mid") if quote_evidence.get("available") else None
    quote_down = quote_evidence.get("down_mid") if quote_evidence.get("available") else None
    meaningful_gap = abs(distance) >= max(10.0, expected * 0.12)
    if seconds <= 360 and meaningful_gap and quote_up is not None and quote_down is not None:
        if distance < 0 and quote_up <= 0.12:
            side = "BELOW"
            unsupported_direction = False
            settlement_feasibility_override = {
                "active": True, "side": "BELOW",
                "reason": (f"Spot is {abs(distance):,.2f} below strike with {seconds}s remaining; "
                           f"fresh Kalshi UP midpoint is only {quote_up*100:.1f}¢. "
                           "Late settlement pricing and strike position override bullish momentum for the settlement call."),
                "kalshi_up_mid": round(quote_up, 4), "kalshi_down_mid": round(quote_down, 4),
            }
        elif distance > 0 and quote_down <= 0.12:
            side = "ABOVE"
            unsupported_direction = False
            settlement_feasibility_override = {
                "active": True, "side": "ABOVE",
                "reason": (f"Spot is {abs(distance):,.2f} above strike with {seconds}s remaining; "
                           f"fresh Kalshi DOWN midpoint is only {quote_down*100:.1f}¢. "
                           "Late settlement pricing and strike position override bearish momentum for the settlement call."),
                "kalshi_up_mid": round(quote_up, 4), "kalshi_down_mid": round(quote_down, 4),
            }
    if unsupported_direction:
        side = "NEUTRAL"
    strength=round(clamp(50+abs(combined)*48)) if not unsupported_direction else 50
    if settlement_feasibility_override:
        strength = max(55, min(88, strength))
    ready_frames=sum(1 for f in frames.values() if f.get("ready"))
    confirmed=("ABOVE" if settlement_feasibility_override["side"]=="ABOVE" else "BELOW") if settlement_feasibility_override else ("ABOVE" if side=="ABOVE" and combined>=.34 and ready_frames>=2 and technical_confirmation=="UP" else "BELOW" if side=="BELOW" and combined<=-.34 and ready_frames>=2 and technical_confirmation=="DOWN" else "WAIT")
    coverage=round(100*sum(1 for tf in ("1m","3m","5m","15m","1h") if frames.get(tf,{}).get("ready"))/5)
    confidence_breakdown=[
      {"name":"Strike distance / cushion","score":round(distance_score,3),"weight":round(distance_weight,3),"detail":f"{abs(distance):,.2f} {'above' if distance>=0 else 'below'} target; {distance/max(expected,1e-9):+.2f} expected moves"},
      {"name":"Chart family · 1m-led fast momentum","score":round(fast_component,3),"weight":round(fast_weight,3),"detail":gap_status},
      {"name":"Chart family · multi-timeframe trend","score":round(trend,3),"weight":round(broad_weight,3),"detail":f"Multi-timeframe chart score {directional:+.3f}"},
      {"name":"Live spot buyer / seller pressure","score":round(flow_component,3),"weight":round(flow_weight,3),"detail":("Buyer/seller pressure adjusted for price response and prior-round carryover." if flow_evidence["available"] else "Spot flow unavailable; excluded.")},
      {"name":"Live Kalshi contract repricing","score":round(quote_component,3),"weight":round(quote_weight,3),"detail":(f"UP {quote_evidence.get('up_mid',0)*100:.1f}¢ vs DOWN {quote_evidence.get('down_mid',0)*100:.1f}¢; fresh quote consensus." if quote_evidence["available"] else "Fresh paired Kalshi quotes unavailable; excluded.")},
      {"name":"1h background context","score":round(hourly_score,3),"weight":0.0,"detail":f"{hourly_side}; context only, not a veto"}
    ]
    return {
      "available":True,"side":side,"confirmed_side":confirmed,"strength":strength,
      "settlement_feasibility_override":settlement_feasibility_override or {"active":False,"side":None,"reason":None},
      "evidence_score":round(combined,3),"technical_evidence_score":round(directional,3),
      "directional_evidence_gate":{"passed":not unsupported_direction,"supporting_sources":supporting_sources,
        "opposing_sources":opposing_sources,"reason":"At least one directional chart/spot/Kalshi family supports this side." if not unsupported_direction else "No directional evidence family supports this side; strike distance alone cannot create a call."},
      "swing_level_adjustment":{"score_adjustment":round(swing_adjustment,3),
        "nearest_resistance_distance":round(resistance_distance,2) if resistance_distance is not None else None,
        "nearest_support_distance":round(support_distance,2) if support_distance is not None else None,
        "note":"Strength-weighted 1m-led swing zones temper calls approaching nearby obstacles."},
      "obstacle_context":obstacle_context,
      "spot_flow_evidence":flow_evidence,"spot_flow_weight":round(flow_weight,3),
      "kalshi_quote_evidence":quote_evidence,"kalshi_quote_weight":round(quote_weight,3),
      "distance_component":round(distance_score,3),"distance_weight":round(distance_weight,3),
      "technical_weight":round(broad_weight,3),"chart_family_weight":round(chart_weight,3),
      "fast_technical_component":round(fast_component,3),
      "fast_technical_weight":round(fast_weight,3),
      "fast_timeframe_scores":{tf:round(v,3) if v is not None else None for tf,v in fast_scores.items()},
      "spot_price":round(spot,2),"strike_price":strike,"distance_to_strike":round(distance,2),
      "expected_remaining_move":round(expected,2),"expected_move_low":round(expected_low,2),"expected_move_high":round(expected_high,2),
      "expected_move_method":"1m-led ATR projection (35% 1m / 30% 3m / 20% 5m / 15% 15m) + sample-weighted live round volatility + volatility-regime and fast-momentum adjustment",
      "expected_move_components":{tf:round(value,2) for value,_,tf in projections},
       "expected_move_atr_weights":{tf:weight for tf,_,weight in horizons},
      "round_realized_projection":round(round_projection,2) if round_projection is not None else None,
      "realized_volatility_weight":round(realized_weight,2),"adaptive_move_multiplier":round(adaptive_multiplier,3),
      "volatility_regime_counts":{"expanding":expanding,"compressed":compressed},
      "distance_in_expected_moves":round(distance/max(expected,1e-9),3),
      "late_round_feasibility":{"active":seconds<=180,"distance_in_expected_moves":round(distance_z,3),
        "score_adjustment":round(late_feasibility_adjustment,3),
        "status":"STRIKE CUSHION FAVORS ABOVE" if seconds<=180 and distance_z>=1.15 else "STRIKE CUSHION FAVORS BELOW" if seconds<=180 and distance_z<=-1.15 else "NO STRONG LATE FEASIBILITY EDGE"},
      "projected_reference":round(projected_center,2),"projected_drift":round(projected_center-spot,2),
      "seconds_remaining":seconds,"market_ticker":market.get("ticker"),
      "volatility_regime":frames.get("15m",{}).get("volatility_regime","UNKNOWN"),
      "strike_magnet":{"level":magnet,"distance":round(magnet_distance,2) if magnet_distance is not None else None,"support":swing_low,"resistance":swing_high,"score_adjustment":structure_adjustment},
      "swing_structure":{"nearest_support":nearest_support,"nearest_resistance":nearest_resistance,"score_adjustment":round(swing_adjustment,3),"levels_by_timeframe":swing_levels["levels_by_timeframe"]},
      "hourly_context":{"bias":hourly_side,"score":round(hourly_score,3)},
      "confidence_breakdown":confidence_breakdown,
      "data_coverage":{"ready_timeframes":ready_frames,"total_timeframes":5,"coverage_index":coverage,"fast_pair_ready":fast_ready},
      "reason":f"Projected remaining zone {expected_low:,.2f}–{expected_high:,.2f}; spot is {abs(distance):,.2f} {'above' if distance>=0 else 'below'} target ({distance/max(expected,1e-9):+.2f} expected moves). 1m/5m: {gap_status.lower()}.",
      "benchmark_note":"Exchange spot is a proxy. Official Kalshi settlement uses CF Benchmarks BRTI opening and closing 60-second averages; live benchmark averages are not yet connected to this calculation.",
      "score_note":"Strength and component scores are evidence indices, not calibrated win probabilities. Fast momentum and broader technical trend are one 1m-led chart family, not independent votes. The projected zone is a volatility-based estimate, not a guaranteed boundary."
    }


def build_strike_technical_lean(market, spot, prediction, flow=None, book=None):
    """Independent strike-relative technical lens; evidence index, not probability."""
    # Temporary refresh failures do not invalidate a still-open cached contract.
    if (not market or not market.get("available")
            or not market.get("ticker") or not market.get("floor_strike")
            or int(market.get("seconds_remaining") or 0) <= 0
            or not spot or not prediction or not prediction.get("available")):
        return {"available": False, "side": "WAIT", "strength": 0,
                "reason": "Waiting for an active, unexpired Kalshi strike and live technical data."}

    components = []
    breakdown = []
    distance_z = float(prediction.get("distance_in_expected_moves") or 0)
    distance_score = tanh(distance_z * 0.90)
    components.append(("Strike cushion", distance_score, 0.34))
    breakdown.append({"name": "Strike cushion", "score": round(distance_score, 3),
                      "detail": f"Spot is {abs(float(spot)-float(market['floor_strike'])):,.2f} "
                                f"{'above' if float(spot)>=float(market['floor_strike']) else 'below'} "
                                "the active strike, scaled by expected remaining movement."})

    fast_scores = prediction.get("fast_timeframe_scores") or {}
    available_fast = [(tf, fast_scores.get(tf)) for tf in ("1m", "3m", "5m") if fast_scores.get(tf) is not None]
    if available_fast:
        if len(available_fast) >= 2:
            weights = {"1m": 0.50, "3m": 0.30, "5m": 0.20}
            fast_raw = sum(float(value) * weights[tf] for tf, value in available_fast) / sum(weights[tf] for tf, _ in available_fast)
        else:
            fast_raw = float(available_fast[0][1])
        fast_score = tanh(fast_raw * 2.0)
        components.append(("1m / 3m / 5m momentum", fast_score, 0.28))
        breakdown.append({"name": "1m / 3m / 5m momentum", "score": round(fast_score, 3),
                          "detail": f"Fast technical score {fast_raw:+.3f}; "
                                    f"{'both fast timeframes ready' if len(available_fast)==2 else available_fast[0][0]+' only'}."})

    flow = flow or {}
    book = book or {}
    vwap = flow.get("anchored_vwap")
    if vwap is not None:
        scale = max(float(prediction.get("expected_remaining_move") or 0) * 0.25,
                    float(spot) * 0.00005, 1e-9)
        vwap_score = tanh((float(spot) - float(vwap)) / scale)
        components.append(("Round VWAP", vwap_score, 0.05))
        breakdown.append({"name": "Round VWAP", "score": round(vwap_score, 3),
                          "detail": f"Spot is {float(spot)-float(vwap):+.2f} from the current-round anchored VWAP."})

    flow_evidence = _spot_flow_evidence(flow)
    if flow_evidence["available"]:
        pressure_score = tanh(flow_evidence["score"] * 1.25)
        components.append(("Live spot buyer / seller pressure", pressure_score, 0.35))
        breakdown.append({"name": "Live spot buyer / seller pressure", "score": round(pressure_score, 3),
                          "detail": f"Current flow {flow_evidence['current_score']:+.3f}; carryover weight {flow_evidence['carryover_weight']:.0%}; "
                                    f"{'possible absorption' if flow_evidence['absorption'] else 'price confirms pressure' if flow_evidence['price_confirmed'] else 'price response mixed'}."})
    if book.get("available"):
        book_pressure = tanh(float(book.get("imbalance", 0) or 0) * 2.0)
        components.append(("Coinbase order-book pressure", book_pressure, 0.06))
        breakdown.append({"name": "Coinbase order-book pressure", "score": round(book_pressure, 3),
                          "detail": "Live bid/ask depth imbalance; supporting evidence only."})

    kalshi_quotes = market.get("contract_quotes") or {}
    if kalshi_quotes.get("available") and not market.get("quote_stale") and kalshi_quotes.get("depth_imbalance") is not None:
        depth_score = tanh(float(kalshi_quotes.get("depth_imbalance") or 0) * 2.0)
        components.append(("Kalshi contract-book depth", depth_score, 0.08))
        breakdown.append({"name": "Kalshi contract-book depth", "score": round(depth_score, 3),
                          "detail": f"UP bid depth {float(kalshi_quotes.get('up_depth') or 0):.2f} vs DOWN bid depth {float(kalshi_quotes.get('down_depth') or 0):.2f}; supporting market-side pressure."})

    total_weight = sum(weight for _, _, weight in components)
    combined = sum(score * weight for _, score, weight in components) / max(total_weight, 1e-9)
    side = "ABOVE" if combined > 0.10 else "BELOW" if combined < -0.10 else "NEUTRAL"
    strength = round(clamp(50 + abs(combined) * 45))
    return {
        "available": True, "side": side, "strength": strength,
        "stale_feed": bool(market.get("stale")),
        "feed_warning": market.get("feed_warning"),
        "evidence_score": round(combined, 3),
        "distance_in_expected_moves": round(distance_z, 3),
        "fast_timeframe_scores": fast_scores,
        "components": breakdown,
        "active_weight": round(total_weight, 3),
        "market_ticker": market.get("ticker"),
        "reason": f"{side} strike-relative technical lean from strike cushion, fast momentum"
                   + (", round VWAP" if vwap is not None else "")
                   + (" and live spot pressure." if flow_evidence["available"] or book.get("available") else ".")
                   + (" Using the last verified, still-open strike while Kalshi refresh is delayed." if market.get("stale") else ""),
        "score_note": "Evidence index, not a calibrated probability. Shares some underlying market inputs with the settlement model; do not add the two scores together."
    }
