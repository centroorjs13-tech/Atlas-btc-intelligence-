"""Independent early directional signal; never feeds or mutates settlement prediction."""
from math import tanh

from .intelligence import frame_evidence, _spot_flow_evidence


def build_momentum_intelligence(frames, completed_frames=None, flow=None):
    """Fast 1m/3m/5m RSI + MACD turn detector. Diagnostic and early-signal input only."""
    frames = frames or {}
    completed_frames = completed_frames or {}
    flow = flow or {}
    weights = {"1m": 0.65, "3m": 0.25, "5m": 0.10}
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

        # 1m setup context: compression is only a watch; a breakout needs a close
        # outside the previous completed candle and meaningful relative volume.
        e9 = float(live.get("ema9") or live.get("close") or 0.0)
        e21 = float(live.get("ema21") or live.get("close") or 0.0)
        e50 = float(live.get("ema50") or live.get("close") or 0.0)
        compression_ratio = max(abs(e9-e21), abs(e21-e50), abs(e9-e50)) / atr
        ema_compressed = compression_ratio <= 0.45
        volume_ratio = float(live.get("volume_ratio") or 1.0)
        close = float(live.get("close") or 0.0)
        high = float(live.get("high") or close)
        low = float(live.get("low") or close)
        prior_high = float(closed.get("high") or 0.0) if closed.get("ready") else 0.0
        prior_low = float(closed.get("low") or 0.0) if closed.get("ready") else 0.0
        setup_score = 0.0
        setup_state = "NO CLEAR BREAK"
        if prior_high and high > prior_high and close < prior_high:
            setup_score = -0.22
            setup_state = "UPSIDE BREAK REJECTING · LIVE"
        elif prior_low and low < prior_low and close > prior_low:
            setup_score = 0.22
            setup_state = "DOWNSIDE BREAK RECLAIMING · LIVE"
        elif prior_high and close > prior_high and volume_ratio >= 1.20:
            setup_score = 0.16
            setup_state = "LIVE UPSIDE BREAK · VOLUME"
        elif prior_low and close < prior_low and volume_ratio >= 1.20:
            setup_score = -0.16
            setup_state = "LIVE DOWNSIDE BREAK · VOLUME"
        elif ema_compressed:
            setup_state = "EMA COMPRESSION · BREAKOUT WATCH"
        score = max(-1.0,min(1.0,0.42*spread_score+0.22*hist_score+0.16*rsi_score+0.08*rsi_level_score+0.12*setup_score))
        rows[tf]={"ready":True,"score":round(score,3),"rsi":round(rsi,1),"rsi_change":round(rsi_change,2),"rsi_state":rsi_state,"macd":round(macd,4),"signal":round(signal,4),"macd_spread":round(spread,4),"macd_state":macd_state,"histogram":round(hist,4),"histogram_change":round(hist_change,4),"histogram_state":histogram_state,"crossed_up":crossed_up,"crossed_down":crossed_down,"ema_compressed":ema_compressed,"ema_compression_ratio":round(compression_ratio,3),"setup_state":setup_state,"setup_score":round(setup_score,3),"volume_ratio":round(volume_ratio,2)}
        parts.append((score,weight))
    total_weight=sum(weight for _,weight in parts)
    score=sum(value*weight for value,weight in parts)/total_weight if total_weight else 0.0
    direction="UP" if score>=0.12 else "DOWN" if score<=-0.12 else "NEUTRAL"
    flow_score=None
    if flow.get("available") and flow.get("score") is not None: flow_score=max(-1.0,min(1.0,float(flow.get("score") or 0.0)))
    conflict=bool(flow_score is not None and abs(flow_score)>=0.22 and abs(score)>=0.16 and flow_score*score<0)
    conflict_label=("BUYERS ACTIVE · BEARISH MOMENTUM" if flow_score>0 else "SELLERS ACTIVE · BULLISH MOMENTUM") if conflict else None
    return {"available":bool(parts),"direction":direction,"score":round(score,3),"strength":round(min(100,abs(score)*100)),"timeframes":rows,"flow_score":round(flow_score,3) if flow_score is not None else None,"flow_conflict":conflict,"conflict_label":conflict_label,"primary_timeframe":"1m","timeframe_weights":{"1m":0.65,"3m":0.25,"5m":0.10},"one_minute_setup":rows.get("1m",{}).get("setup_state","WARMING"),"one_minute_ema_compressed":rows.get("1m",{}).get("ema_compressed"),"one_minute_histogram_state":rows.get("1m",{}).get("histogram_state","WARMING"),"note":"1m leads at 65%; 3m confirms at 25%; 5m adds 10% context. Compression is a watch, not a direction; breakout/rejection context is weighted lightly and shares the chart evidence family."}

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

    if not spot:
        return {
            "available": False, "direction": "NEUTRAL", "status": "WAITING",
            "strength": 0, "score": 0.0, "aligned_groups": [],
            "reason": "Waiting for a live BTC spot price.",
            "preliminary": False, "market_status": "SPOT PENDING",
        }

    # A fresh chart/spot lean can be published before Kalshi lists the next
    # contract. It is explicitly preliminary and is never a settlement call.
    market_pending = not market.get("available") or not market.get("ticker")
    if not market_pending:
        try:
            strike = float(market.get("floor_strike"))
            if strike <= 0 or float(spot) <= 0 or int(market.get("seconds_remaining") or 0) <= 0:
                raise ValueError("inactive market")
        except (TypeError, ValueError):
            market_pending = True

    # Fast chart family: live values provide responsiveness; completed candles
    # provide stability. The 1m/3m/5m family counts as one evidence group.
    tf_weights = {"1m": 0.50, "3m": 0.30, "5m": 0.20}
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
    # RSI/MACD momentum uses the same 1m/3m/5m candles as the fast chart.
    # Blend it into the chart family instead of counting it as a second vote.
    if chart_score is not None and momentum_score is not None:
        chart_momentum_score = 0.80 * chart_score + 0.20 * momentum_score
    else:
        chart_momentum_score = chart_score if chart_score is not None else momentum_score
    for name, value, weight in (
        ("FAST CHART + RSI/MACD", chart_momentum_score, 0.58),
        ("LIVE SPOT BUYERS / SELLERS", flow_score, 0.34),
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
        if item["name"] in ("FAST CHART + RSI/MACD", "LIVE SPOT BUYERS / SELLERS")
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
    if market_pending:
        reason += " Preliminary chart/spot assessment only; waiting for Kalshi to publish the next round's ticker and strike."
    return {
        "available": True,
        "preliminary": market_pending,
        "market_status": "STRIKE PENDING" if market_pending else "ACTIVE MARKET",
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
        "score_note": "Entry-timing evidence index; not a settlement probability and never fed into Settlement Prediction.",
    }
