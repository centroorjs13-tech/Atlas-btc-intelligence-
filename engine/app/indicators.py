"""OHLCV indicators and price-action features. All scores are evidence, not probabilities."""
from math import sqrt

def ema(values, period):
    if not values: return []
    a=2/(period+1); out=[float(values[0])]
    for x in values[1:]: out.append(float(x)*a+out[-1]*(1-a))
    return out

def rsi(values, period=14):
    if len(values)<=period: return 50.0
    changes=[b-a for a,b in zip(values,values[1:])]
    gain=sum(max(x,0) for x in changes[:period])/period
    loss=sum(max(-x,0) for x in changes[:period])/period
    for x in changes[period:]:
        gain=(gain*(period-1)+max(x,0))/period
        loss=(loss*(period-1)+max(-x,0))/period
    if loss==0: return 100.0 if gain else 50.0
    return 100-100/(1+gain/loss)

def adx_dmi(rows, period=14):
    if len(rows)<period*2+1: return {"adx":None,"plus_di":None,"minus_di":None,"trend_strength":"WARMING"}
    tr=[]; plus=[]; minus=[]
    for i in range(1,len(rows)):
        p,c=rows[i-1],rows[i]
        up=float(c["high"])-float(p["high"]); down=float(p["low"])-float(c["low"])
        plus.append(max(up,0) if up>down else 0); minus.append(max(down,0) if down>up else 0)
        tr.append(max(float(c["high"])-float(c["low"]),abs(float(c["high"])-float(p["close"])),abs(float(c["low"])-float(p["close"]))))
    def smooth(vals):
        out=[sum(vals[:period])]
        for v in vals[period:]: out.append(out[-1]-out[-1]/period+v)
        return out
    st,sp,sm=smooth(tr),smooth(plus),smooth(minus)
    dx=[]
    for t,p,m in zip(st,sp,sm):
        pdi=100*p/t if t else 0; mdi=100*m/t if t else 0
        dx.append(100*abs(pdi-mdi)/(pdi+mdi) if pdi+mdi else 0)
    adx_values=ema(dx,period)
    pdi=100*sp[-1]/st[-1] if st[-1] else 0; mdi=100*sm[-1]/st[-1] if st[-1] else 0
    value=adx_values[-1] if adx_values else 0
    return {"adx":round(value,2),"plus_di":round(pdi,2),"minus_di":round(mdi,2),
            "trend_strength":"STRONG" if value>=25 else "DEVELOPING" if value>=18 else "WEAK"}

def candle_pattern(rows):
    # Exclude the still-forming candle; score a pattern only after a later completed candle confirms it.
    closed=rows[:-1]
    if len(closed)<3: return {"pattern":"WARMING","score":0,"detail":"Waiting for a completed pattern and confirmation candle"}
    a,b,confirm=closed[-3],closed[-2],closed[-1]
    o,h,l,cl=map(float,(b["open"],b["high"],b["low"],b["close"]))
    po,ph,pl,pc=map(float,(a["open"],a["high"],a["low"],a["close"]))
    co,ch,clow,cc=map(float,(confirm["open"],confirm["high"],confirm["low"],confirm["close"]))
    rng=max(h-l,1e-12);body=abs(cl-o);upper=h-max(o,cl);lower=min(o,cl)-l
    name="NONE";raw_score=0
    if cl>o and pc<po and o<=pc and cl>=po: name="BULLISH ENGULFING";raw_score=.85
    elif cl<o and pc>po and o>=pc and cl<=po: name="BEARISH ENGULFING";raw_score=-.85
    elif body/rng<=.10: name="DOJI";raw_score=0
    elif lower>=body*2 and upper<=body*.8 and (cl-l)/rng>.6: name="HAMMER";raw_score=.55
    elif upper>=body*2 and lower<=body*.8 and (h-cl)/rng>.6: name="SHOOTING STAR";raw_score=-.55
    elif h<=ph and l>=pl: name="INSIDE BAR";raw_score=0
    elif h>ph and l<pl: name="OUTSIDE BAR";raw_score=.25 if cl>o else -.25 if cl<o else 0
    if name=="NONE": return {"pattern":name,"score":0,"detail":"No recognized completed pattern"}
    confirmed=False
    if raw_score>0: confirmed=cc>h and cc>co
    elif raw_score<0: confirmed=cc<l and cc<co
    elif name in ("DOJI","INSIDE BAR"):
        confirmed=cc>h or cc<l
        raw_score=.45 if cc>h else -.45 if cc<l else 0
    score=raw_score if confirmed else 0
    status="CONFIRMED" if confirmed else "UNCONFIRMED"
    return {"pattern":name+" · "+status,"score":score,
            "detail":f"Pattern body {body/rng:.0%} of range; following completed candle {'confirmed' if confirmed else 'has not confirmed'} the break"}

def divergence(rows, period=5):
    if len(rows)<period*4+5: return {"rsi":"UNAVAILABLE","macd":"UNAVAILABLE","score":0}
    closes=[float(x["close"]) for x in rows]
    mid=len(rows)-period
    old=closes[mid-period:mid];new=closes[mid:]
    fast,slow=ema(closes,12),ema(closes,26)
    hist=[a-b for a,b in zip(fast,slow)]
    # Compare price swing extremes with oscillator values at the corresponding extrema.
    old_hi=mid-period+max(range(len(old)),key=lambda i:old[i])
    new_hi=mid+max(range(len(new)),key=lambda i:new[i])
    old_lo=mid-period+min(range(len(old)),key=lambda i:old[i])
    new_lo=mid+min(range(len(new)),key=lambda i:new[i])
    rsi_old_hi=rsi(closes[:old_hi+1]);rsi_new_hi=rsi(closes[:new_hi+1])
    rsi_old_lo=rsi(closes[:old_lo+1]);rsi_new_lo=rsi(closes[:new_lo+1])
    rsi_signal="NONE";score=0
    if closes[new_hi]>closes[old_hi] and rsi_new_hi<rsi_old_hi-3: rsi_signal="BEARISH";score-=.55
    elif closes[new_lo]<closes[old_lo] and rsi_new_lo>rsi_old_lo+3: rsi_signal="BULLISH";score+=.55
    macd_signal="NONE"
    if closes[new_hi]>closes[old_hi] and hist[new_hi]<hist[old_hi]: macd_signal="BEARISH";score-=.25
    elif closes[new_lo]<closes[old_lo] and hist[new_lo]>hist[old_lo]: macd_signal="BULLISH";score+=.25
    return {"rsi":rsi_signal,"macd":macd_signal,"score":max(-1,min(1,score))}

def structure(rows):
    """Describe swing structure, liquidity pools and breakout quality from OHLCV bars."""
    bars=rows[-80:]
    empty={"label":"BUILDING","score":0,"swing_high":None,"swing_low":None,"event":"NONE",
           "trend":"UNKNOWN","equal_highs":False,"equal_lows":False,"breakout_quality":"NONE",
           "range_position":None,"volume_confirmation":False,"detail":"Waiting for confirmed swing pivots"}
    if len(bars)<12:return empty
    highs=[];lows=[]
    for i in range(2,len(bars)-2):
        left=bars[i-2:i];right=bars[i+1:i+3]
        if float(bars[i]["high"])>max(float(x["high"]) for x in left) and float(bars[i]["high"])>=max(float(x["high"]) for x in right):
            highs.append((i,float(bars[i]["high"])))
        if float(bars[i]["low"])<min(float(x["low"]) for x in left) and float(bars[i]["low"])<=min(float(x["low"]) for x in right):
            lows.append((i,float(bars[i]["low"])))
    last=bars[-1];close=float(last["close"]);high=float(last["high"]);low=float(last["low"])
    ranges=[max(float(x["high"])-float(x["low"]),0.0) for x in bars[-20:]]
    typical_range=sorted(ranges)[len(ranges)//2] if ranges else max(close*.0001,1e-9)
    tolerance=max(typical_range*.22,close*.00008)
    eq_hi=any(abs(a[1]-b[1])<=tolerance for a,b in zip(highs[-5:-1],highs[-4:]))
    eq_lo=any(abs(a[1]-b[1])<=tolerance for a,b in zip(lows[-5:-1],lows[-4:]))
    prevhigh=highs[-1][1] if highs else None
    prevlow=lows[-1][1] if lows else None
    up=len(highs)>=2 and len(lows)>=2 and highs[-1][1]>highs[-2][1] and lows[-1][1]>lows[-2][1]
    down=len(highs)>=2 and len(lows)>=2 and highs[-1][1]<highs[-2][1] and lows[-1][1]<lows[-2][1]
    trend="UPTREND" if up else "DOWNTREND" if down else "RANGE / MIXED"
    event="NONE"
    if prevhigh is not None and close>prevhigh:event="BULLISH BOS"
    elif prevlow is not None and close<prevlow:event="BEARISH BOS"
    elif prevhigh is not None and high>prevhigh and close<prevhigh:event="HIGH LIQUIDITY SWEEP"
    elif prevlow is not None and low<prevlow and close>prevlow:event="LOW LIQUIDITY SWEEP"
    volumes=[float(x.get("volume",0) or 0) for x in bars[-21:-1]]
    base_volume=sum(volumes)/len(volumes) if volumes else 0.0
    last_volume=float(last.get("volume",0) or 0)
    volume_ratio=last_volume/base_volume if base_volume>0 else 1.0
    volume_confirmation=volume_ratio>=1.25
    breakout_quality="NONE"
    if event in ("BULLISH BOS","BEARISH BOS"):
        directional_close=(close-prevhigh) if event=="BULLISH BOS" else (prevlow-close)
        breakout_quality="STRONG" if volume_confirmation and directional_close>=typical_range*.12 else "DEVELOPING"
    elif event.endswith("SWEEP"):
        breakout_quality="FAILED BREAK / REJECTION"
    score=1 if up else -1 if down else 0
    if event=="BULLISH BOS":score=max(score,.8 if volume_confirmation else .65)
    if event=="BEARISH BOS":score=min(score,-.8 if volume_confirmation else -.65)
    if event=="HIGH LIQUIDITY SWEEP":score=min(score,-.4)
    if event=="LOW LIQUIDITY SWEEP":score=max(score,.4)
    all_hi=max(float(x["high"]) for x in bars);all_lo=min(float(x["low"]) for x in bars)
    range_position=(close-all_lo)/max(all_hi-all_lo,1e-9)
    label="HH + HL" if up else "LH + LL" if down else "MIXED SWINGS"
    if len(highs)<2 or len(lows)<2:label="RANGE / FORMING"
    details=[label,event.replace("_"," ").lower()]
    if eq_hi:details.append("equal-high liquidity")
    if eq_lo:details.append("equal-low liquidity")
    if event in ("BULLISH BOS","BEARISH BOS"):details.append(("volume-confirmed " if volume_confirmation else "unconfirmed-volume ")+breakout_quality.lower()+" break")
    return {"label":label,"score":score,"swing_high":prevhigh,"swing_low":prevlow,"event":event,
            "trend":trend,"equal_highs":eq_hi,"equal_lows":eq_lo,
            "equal_high_level":round(sum(x[1] for x in highs[-4:])/len(highs[-4:]),2) if eq_hi else None,
            "equal_low_level":round(sum(x[1] for x in lows[-4:])/len(lows[-4:]),2) if eq_lo else None,
            "breakout_quality":breakout_quality,"volume_confirmation":volume_confirmation,
            "volume_ratio":round(volume_ratio,2),"range_position":round(range_position,3),
            "detail":"; ".join(details)}

def calculate(rows):
    if len(rows)<55:
        return {"ready":False,"bias":"WARMING","rsi":50,"macd":0,"macd_histogram":0}
    c=[float(x["close"]) for x in rows]
    e9,e21,e50=(ema(c,n) for n in (9,21,50))
    # Do not label a short-history EMA as a true 200-period EMA.
    e200=ema(c,200)[-1] if len(c)>=200 else None
    fast,slow=ema(c,12),ema(c,26); macd_line=[a-b for a,b in zip(fast,slow)]
    signal_line=ema(macd_line,9); macd=macd_line[-1]; histogram=macd-signal_line[-1]
    rv=rsi(c);roc=(c[-1]/c[-6]-1)*100 if c[-6] else 0
    vol_num=vol_den=0
    for b in rows[-50:]:
        v=float(b.get("volume",0) or 0);vol_num+=((float(b["high"])+float(b["low"])+float(b["close"]))/3)*v;vol_den+=v
    vwap=vol_num/vol_den if vol_den else c[-1]
    trs=[]
    for i,b in enumerate(rows[-15:]):
        prev=float(rows[max(0,len(rows)-15+i-1)]["close"])
        trs.append(max(float(b["high"])-float(b["low"]),abs(float(b["high"])-prev),abs(float(b["low"])-prev)))
    atr=sum(trs)/len(trs);mid=sum(c[-20:])/20
    sd=sqrt(sum((x-mid)**2 for x in c[-20:])/20)
    bb_upper=mid+2*sd;bb_lower=mid-2*sd;bb_width_pct=((bb_upper-bb_lower)/mid*100) if mid else 0
    bb_percent_b=(c[-1]-bb_lower)/(bb_upper-bb_lower) if bb_upper>bb_lower else .5
    atr_pct=atr/c[-1]*100 if c[-1] else 0
    regime="EXPANDING" if bb_width_pct>atr_pct*2.2 else "COMPRESSED" if bb_width_pct<atr_pct*1.25 else "NORMAL"
    recent_vol=[float(x.get("volume",0) or 0) for x in rows[-20:]]
    base_vol=sum(recent_vol[:-1])/max(1,len(recent_vol)-1);volume_ratio=recent_vol[-1]/base_vol if base_vol>0 else 1.0
    last=rows[-1];rng=max(float(last["high"])-float(last["low"]),1e-9)
    candle_pressure=max(-1,min(1,((float(last["close"])-float(last["low"]))/rng)*2-1))
    ema_trend=1 if e9[-1]>e21[-1]>e50[-1] else -1 if e9[-1]<e21[-1]<e50[-1] else 0
    long_trend=1 if e200 is not None and c[-1]>e200 else -1 if e200 is not None and c[-1]<e200 else 0
    dmi=adx_dmi(rows);pattern=candle_pattern(rows);div=divergence(rows[:-1])
    wr=-100*(max(float(x["high"]) for x in rows[-14:])-c[-1])/max(max(float(x["high"]) for x in rows[-14:])-min(float(x["low"]) for x in rows[-14:]),1e-12)
    score=ema_trend*1.5+long_trend*.5+(1 if histogram>0 else -1 if histogram<0 else 0)+(1 if rv>55 else -1 if rv<45 else 0)+(1 if roc>.025 else -1 if roc<-.025 else 0)+(1 if c[-1]>vwap else -1)
    return {"ready":True,"bias":"UP" if score>=2 else "DOWN" if score<=-2 else "MIXED","score":score,
      "rsi":rv,"macd":macd,"macd_signal":signal_line[-1],"macd_histogram":histogram,"roc":roc,
      "ema9":e9[-1],"ema21":e21[-1],"ema50":e50[-1],"ema200":e200,"ema_trend":ema_trend,
      "vwap":vwap,"atr":atr,"atr_pct":atr_pct,"volatility_regime":regime,
      "bb_upper":bb_upper,"bb_mid":mid,"bb_lower":bb_lower,"bb_width_pct":bb_width_pct,
      "bb_percent_b":bb_percent_b,"volume_ratio":volume_ratio,"candle_pressure":candle_pressure,
      "adx":dmi["adx"],"plus_di":dmi["plus_di"],"minus_di":dmi["minus_di"],"trend_strength":dmi["trend_strength"],
      "williams_r":round(wr,2),"candle_pattern":pattern,"divergence":div,"close":c[-1]}
