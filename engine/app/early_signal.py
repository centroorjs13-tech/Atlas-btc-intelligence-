"""Independent early directional signal; never feeds or mutates settlement prediction."""
from math import tanh

from .intelligence import frame_evidence, _spot_flow_evidence


def build_momentum_intelligence(frames, completed_frames=None, flow=None):
    """Fast 1m/3m/5m RSI + MACD turn detector. Diagnostic and early-signal input only."""
    frames = frames or {}
    completed_frames = completed_frames or {}
    flow = flow or {}
    weights = {"1m": 0.50, "3m": 0.30, "5m": 0.20}
    rows = {}
    parts = []
    for tf, weight in weights.items():
        live = frames.get(tf) or {}
        closed = completed_frames.get(tf) or {}
        if not live.get("ready"):
            rows[tf] = {"ready": False, "status": "WARMING", "score": 0.0}
            continue
        rsi = float(live.get("rsi") or 50.0)
        prior_rsi = float(closed.get("rsi") or rsi) if closed.get("ready") else rsi
        macd = float(live.get("macd") or 0.0)
        signal = float(live.get("macd_signal") or 0.0)
        hist = float(live.get("macd_histogram") or (macd-signal))
        prior_macd = float(closed.get("macd") or macd) if closed.get("ready") else macd
        prior_signal = float(closed.get("macd_signal") or signal) if closed.get("ready") else signal
        prior_hist = float(closed.get("macd_histogram") or (prior_macd-prior_signal)) if closed.get("ready") else hist
        atr = max(float(live.get("atr") or 0.0), abs(float(live.get("close") or 0.0))*0.00001, 1e-9)
        spread = macd-signal
        prior_spread = prior_macd-prior_signal
        spread_score = tanh(spread/max(atr*0.025,1e-9))
        hist_change = hist-prior_hist
        hist_score = tanh(hist_change/max(atr*0.018,1e-9))
        rsi_change = rsi-prior_rsi
        rsi_score = tanh(rsi_change/3.0)
        rsi_level_score = tanh((rsi-50.0)/18.0)
        score = max(-1.0,min(1.0,0.48*spread_score+0.24*hist_score+0.18*rsi_score+0.10*rsi_level_score))
        crossed_up = prior_spread <= 0 and spread > 0
        crossed_down = prior_spread >= 0 and spread < 0
        if crossed_up: macd_state = "BULLISH CROSS"
        elif crossed_down: macd_state = "BEARISH CROSS"
        else: macd_state = "ABOVE SIGNAL" if spread > 0 else "BELOW SIGNAL" if spread < 0 else "LINES TOGETHER"
        if abs(hist)>abs(prior_hist) and hist*prior_hist>=0: histogram_state="EXPANDING"
        elif abs(hist)<abs(prior_hist): histogram_state="SHRINKING"
        else: histogram_state="HOLDING"
        if hist_change>max(atr*0.002,1e-9): histogram_state += " · IMPROVING"
        elif hist_change<-max(atr*0.002,1e-9): histogram_state += " · FADING"
        rsi_state = "RISING" if rsi_change>0.35 else "FALLING" if rsi_change<-0.35 else "FLAT"
        rows[tf]={"ready":True,"score":round(score,3),"rsi":round(rsi,1),"rsi_change":round(rsi_change,2),"rsi_state":rsi_state,"macd":round(macd,4),"signal":round(signal,4),"macd_spread":round(spread,4),"macd_state":macd_state,"histogram":round(hist,4),"histogram_change":round(hist_change,4),"histogram_state":histogram_state,"crossed_up":crossed_up,"crossed_down":crossed_down}
        parts.append((score,weight))
    total_weight=sum(weight for _,weight in parts)
    score=sum(value*weight for value,weight in parts)/total_weight if total_weight else 0.0
    direction="UP" if score>=0.12 else "DOWN" if score<=-0.12 else "NEUTRAL"
    flow_score=None
    if flow.get("available") and flow.get("score") is not None: flow_score=max(-1.0,min(1.0,float(flow.get("score") or 0.0)))
    conflict=bool(flow_score is not None and abs(flow_score)>=0.22 and abs(score)>=0.16 and flow_score*score<0)
    conflict_label=("BUYERS ACTIVE · BEARISH MOMENTUM" if flow_score>0 else "SELLERS ACTIVE · BULLISH MOMENTUM") if conflict else None
    return {"available":bool(parts),"direction":direction,"score":round(score,3),"strength":round(min(100,abs(score)*100)),"timeframes":rows,"flow_score":round(flow_score,3) if flow_score is not None else None,"flow_conflict":conflict,"conflict_label":conflict_label,"note":"1m leads; 3m confirms; 5m adds context. MACD/RSI are momentum evidence, not guaranteed reversal calls."}

def build_early_directional_signal(frames, completed_frames=None, flow=None, book=None,
                                   market=None, spot=None, strike_lean=None,
                                   quote_momentum=None, momentum=None):
    """Read fast directional evidence independently of the settlement model.

    The output is an evidence signal (not a settlement probability). It does not
    accept settlement_prediction as an input and cannot change that prediction.
    """
    frames = frames or {}
    completed_frames = completed_frames or {}
    flow = flow or {}
    book = book or {}
    market = market or {}
    strike_lean = strike_lean or {}
    quote_momentum = quote_momentum or {}
    momentum = momentum or {}

    if not market.get("available") or not market.get("ticker") or not spot:
        return {
            "available": False, "direction": "NEUTRAL", "status": "WAITING",
            "strength": 0, "score": 0.0, "aligned_groups": [],
            "reason": "Waiting for the active BTC 15-minute strike and live spot price.",
        }
    try:
        strike = float(market.get("floor_strike"))
        if strike <= 0 or float(spot) <= 0 or int(market.get("seconds_remaining") or 0) <= 0:
            raise ValueError("inactive market")
    except (TypeError, ValueError):
        return {
            "available": False, "direction": "NEUTRAL", "status": "WAITING",
            "strength": 0, "score": 0.0, "aligned_groups": [],
            "reason": "The active strike or round timing is unavailable.",
        }

    # Fast chart family: live values provide responsiveness; completed candles
    # provide stability. The 1m/3m/5m family counts as one evidence group.
    tf_weights = {"1m": 0.45, "3m": 0.35, "5m": 0.20}
    chart_parts = []
    timeframe_scores = {}
    for tf, weight in tf_weights.items():
        live = frame_evidence(frames.get(tf, {}), tf)
        closed = frame_evidence(completed_frames.get(tf, {}), tf)
        if live and closed:
            value = 0.40 * float(live["score"]) + 0.60 * float(closed["score"])
        elif closed:
            value = float(closed["score"])
        elif live:
            value = float(live["score"])
        else:
            timeframe_scores[tf] = None
            continue
        timeframe_scores[tf] = round(value, 3)
        chart_parts.append((value, weight))
    chart_score = (
        sum(value * weight for value, weight in chart_parts)
        / sum(weight for _, weight in chart_parts)
        if chart_parts else None
    )

    # Separate live spot aggressor pressure from chart evidence.
    flow_evidence = _spot_flow_evidence(flow)
    flow_score = float(flow_evidence["score"]) if flow_evidence.get("available") else None

    # Book and fresh Kalshi repricing are smaller, separate confirmation groups.
    book_score = None
    if book.get("available") and book.get("imbalance") is not None:
        book_score = max(-1.0, min(1.0, tanh(float(book.get("imbalance") or 0) * 2.0)))

    quote_score = None
    if quote_momentum.get("price_available") and quote_momentum.get("price_score") is not None:
        quote_score = max(-1.0, min(1.0, float(quote_momentum["price_score"])))
    elif quote_momentum.get("alert") and quote_momentum.get("side") in ("UP", "DOWN"):
        quote_score = 0.60 if quote_momentum["side"] == "UP" else -0.60

    groups = []
    momentum_score = max(-1.0, min(1.0, float(momentum.get("score") or 0.0))) if momentum.get("available") else None
    for name, value, weight in (
        ("FAST CHARTS", chart_score, 0.36),
        ("LIVE SPOT BUYERS / SELLERS", flow_score, 0.34),
        ("RSI + MACD MOMENTUM", momentum_score, 0.22),
        ("COINBASE ORDER BOOK", book_score, 0.04),
        ("KALSHI LIVE REPRICING", quote_score, 0.04),
    ):
        if value is not None:
            groups.append({"name": name, "score": round(value, 3), "weight": weight})

    total_weight = sum(item["weight"] for item in groups)
    if not total_weight:
        return {
            "available": False, "direction": "NEUTRAL", "status": "WAITING",
            "strength": 0, "score": 0.0, "aligned_groups": [],
            "timeframe_scores": timeframe_scores,
            "reason": "Waiting for usable fast-chart or live market-pressure evidence.",
        }

    score = sum(item["score"] * item["weight"] for item in groups) / total_weight
    direction = "UP" if score >= 0.13 else "DOWN" if score <= -0.13 else "NEUTRAL"
    aligned = [
        item["name"] for item in groups
        if (direction == "UP" and item["score"] >= 0.16)
        or (direction == "DOWN" and item["score"] <= -0.16)
    ]
    opposing = [
        item["name"] for item in groups
        if (direction == "UP" and item["score"] <= -0.16)
        or (direction == "DOWN" and item["score"] >= 0.16)
    ]

    # "Confirmed" means multiple evidence families agree; a single huge feed
    # can only produce EMERGING. This is not a win probability or a trade entry.
    core_aligned = [
        item for item in groups
        if item["name"] in ("FAST CHARTS", "LIVE SPOT BUYERS / SELLERS")
        and ((direction == "UP" and item["score"] >= 0.24)
             or (direction == "DOWN" and item["score"] <= -0.24))
    ]
    confirmed = (
        direction != "NEUTRAL"
        and abs(score) >= 0.30
        and len(aligned) >= 2
        and bool(core_aligned)
    )
    if direction == "NEUTRAL":
        status = "MIXED" if opposing or any(abs(item["score"]) >= 0.16 for item in groups) else "NEUTRAL"
    else:
        status = "CONFIRMED" if confirmed else "EMERGING"

    strength = round(max(0, min(100, 50 + abs(score) * 45)))
    strike_side = strike_lean.get("side")
    strike_direction = "UP" if strike_side == "ABOVE" else "DOWN" if strike_side == "BELOW" else "NEUTRAL"
    strike_agrees = direction != "NEUTRAL" and strike_direction == direction
    supporting = ", ".join(aligned) if aligned else "no evidence group has a clear directional edge"
    reason = (
        f"{direction} pressure is {status.lower()}: {supporting}."
        if direction != "NEUTRAL"
        else "Directional evidence is mixed; no early UP or DOWN advantage is established."
    )
    if opposing:
        reason += " Conflicting pressure: " + ", ".join(opposing) + "."
    if strike_direction != "NEUTRAL":
        reason += f" Kalshi Strike Lean is {strike_direction} and {'agrees' if strike_agrees else 'disagrees'}."
    return {
        "available": True,
        "direction": direction,
        "status": status,
        "strength": strength,
        "score": round(score, 3),
        "aligned_groups": aligned,
        "opposing_groups": opposing,
        "timeframe_scores": timeframe_scores,
        "momentum_intelligence": momentum,
        "flow_momentum_conflict": bool(momentum.get("flow_conflict")),
        "components": groups,
        "strike_lean_direction": strike_direction,
        "strike_lean_agrees": strike_agrees,
        "market_ticker": market.get("ticker"),
        "reason": reason,
        "score_note": "Independent early directional evidence index; not a settlement probability and never fed into Settlement Prediction.",
    }
