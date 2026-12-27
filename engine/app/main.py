import asyncio,json,os,time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime,timezone
import httpx,websockets
from fastapi import FastAPI,WebSocket,WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from .indicators import calculate,structure,ema
from .advanced_indicators import calculate_advanced
from .intelligence import build_state,build_kalshi_prediction,build_strike_technical_lean,build_market_path_forecast,build_swing_levels
from .early_signal import build_early_directional_signal, build_momentum_intelligence
from .scenarios import build_market_scenarios
from .kalshi import fetch_current_market,fetch_market_orderbook
from .opportunity import build_entry_opportunity,stabilize_prediction
from .conviction import build_prediction_conviction
from .rolling_candles import analyze_rolling_candles
from .price_action import build_price_action_intelligence
from . import spot_pressure

BARS={k:deque(maxlen=1200) for k in ("1m","3m","5m","15m","1h")}
TRADES=deque(maxlen=5000);BOOK={"available":False};EXCH={"available":False};DERIV={"available":False}
BOOK_BIDS={};BOOK_ASKS={}
PRICE={};PRICE_TS={};LAST_TICK=0;PREVIOUS=None;TASKS=[];KALSHI={"available":False,"reason":"Waiting for first Kalshi poll"}
ROUND_TICKER=None;ROUND_TIMELINE=deque(maxlen=90);LAST_TIMELINE_SAMPLE=0
HISTORY_STATUS={"1m":{"status":"WARMING","reason":"Historical candles not loaded"}}
ROUND_START_TS=0;ROUND_CVD=0.0;ROUND_BUY=0.0;ROUND_SELL=0.0;ROUND_PV=0.0;ROUND_VOLUME=0.0;ROUND_CARRYOVER={};DERIV_HISTORY=deque(maxlen=120)
KALSHI_QUOTE_HISTORY=deque(maxlen=120);QUOTE_HISTORY_TICKER=None;LAST_QUOTE_SAMPLE=0.0
PREDICTION_MEMORY={"ticker":None,"side":"WAIT","candidate":None,"samples":0,"last_sample":0.0}
PATH_MEMORY={"ticker":None,"side":"SIDEWAYS","candidate":None,"candidate_samples":0,"last_sample":0}

def add_tick(price,size=0,side=None,source="coinbase",timestamp=None):
 global LAST_TICK,ROUND_CVD,ROUND_BUY,ROUND_SELL,ROUND_PV,ROUND_VOLUME
 now=float(timestamp or time.time());minute=int(now)//60*60;PRICE[source]=price;PRICE_TS[source]=time.time();LAST_TICK=now
 if source!="coinbase": return
 bars=BARS["1m"];last=bars[-1] if bars else None
 if not last or last["time"]!=minute:
  bars.append({"time":minute,"open":last["close"] if last else price,"high":price,"low":price,"close":price,"volume":0.0});last=bars[-1]
 last["high"]=max(last["high"],price);last["low"]=min(last["low"],price);last["close"]=price
 if size and source=="coinbase":last["volume"]+=size
 if size and side:
  spot_pressure.record_trade("coinbase",side,price,size,now)
  trade={"time":now,"price":price,"size":size,"side":side};TRADES.append(trade)
  if side=="buy":ROUND_CVD+=size;ROUND_BUY+=size
  else:ROUND_CVD-=size;ROUND_SELL+=size
  if ROUND_START_TS and now>=ROUND_START_TS:
   ROUND_PV+=price*size;ROUND_VOLUME+=size

async def preload_history():
 global HISTORY_STATUS
 async with httpx.AsyncClient(timeout=15) as client:
  for tf,seconds in (("1m",60),("5m",300),("15m",900),("1h",3600)):
   last_error=None
   for attempt in range(3):
    try:
     response=await client.get("https://api.exchange.coinbase.com/products/BTC-USD/candles",params={"granularity":seconds})
     response.raise_for_status(); data=response.json()
     if not isinstance(data,list) or not data: raise ValueError("Coinbase returned an empty candle-history response")
     if tf=="1m" and len(data)<165: raise ValueError(f"Coinbase returned only {len(data)} one-minute candles; 165 are needed to seed 55 three-minute candles")
     normalized={}
     for x in data:
      row={"time":int(x[0]),"low":float(x[1]),"high":float(x[2]),"open":float(x[3]),"close":float(x[4]),"volume":float(x[5])}
      normalized[row["time"]]=row
     BARS[tf].clear()
     for stamp in sorted(normalized): BARS[tf].append(normalized[stamp])
     HISTORY_STATUS[tf]={"status":"LIVE","count":len(BARS[tf]),"source":"Coinbase Exchange historical candles","updated":time.time()}
     last_error=None
     break
    except Exception as exc:
     last_error=str(exc)
     HISTORY_STATUS[tf]={"status":"RETRYING" if attempt<2 else "MISSING","count":len(BARS[tf]),"reason":last_error,"source":"Coinbase Exchange historical candles"}
     await asyncio.sleep(1.5*(attempt+1))
   if last_error:
    HISTORY_STATUS[tf]["status"]="MISSING"

async def history_recovery():
 while True:
  if HISTORY_STATUS.get("1m",{}).get("status")=="MISSING":
   await preload_history()
  await asyncio.sleep(45)


def aggregate():
 # Keep the historical higher-timeframe candles and update only their active candle
 # from the latest 1m bars. This avoids destroying the 1h warm-up history.
 rows=list(BARS["1m"])
 # Rebuild 3m candles from preloaded/live 1m history so 3m indicators
 # are usable immediately after startup instead of warming for hours.
 if rows:
  grouped={}
  for candle in rows:
   bucket=candle["time"]//180*180
   grouped.setdefault(bucket,[]).append(candle)
  BARS["3m"].clear()
  for bucket,members in sorted(grouped.items()):
   BARS["3m"].append({"time":bucket,"open":members[0]["open"],"high":max(x["high"] for x in members),
    "low":min(x["low"] for x in members),"close":members[-1]["close"],
    "volume":sum(x.get("volume",0) for x in members)})
 for tf,seconds in (("5m",300),("15m",900),("1h",3600)):
  if not rows: continue
  bucket=rows[-1]["time"]//seconds*seconds
  members=[b for b in rows if b["time"]//seconds*seconds==bucket]
  if not members: continue
  active={"time":bucket,"open":members[0]["open"],"high":max(x["high"] for x in members),
    "low":min(x["low"] for x in members),"close":members[-1]["close"],
    "volume":sum(x.get("volume",0) for x in members)}
  bars=BARS[tf]
  if bars and bars[-1]["time"]==bucket: bars[-1]=active
  elif not bars or bars[-1]["time"]<bucket: bars.append(active)

def flow_state():
 # Cross-venue spot aggressor pressure is the primary participation input.
 # Round VWAP remains Coinbase-anchored below; no contract or perpetual flow is mixed in.
 return spot_pressure.build_state(round_start_ts=ROUND_START_TS)

def update_book(side, price, size):
 book=BOOK_BIDS if side=="buy" else BOOK_ASKS
 p=float(price);q=float(size)
 if q<=0:book.pop(p,None)
 else:book[p]=q

def book_state():
 if not BOOK.get("updated") or time.time()-BOOK["updated"]>12:
  return {"available":False,"reason":"Waiting for a fresh synchronized Coinbase L2 snapshot"}
 bids=sorted(BOOK_BIDS.items(),reverse=True)[:20]
 asks=sorted(BOOK_ASKS.items())[:20]
 bid_depth=sum(q for _,q in bids);ask_depth=sum(q for _,q in asks);total=bid_depth+ask_depth
 if not total:return {"available":False,"reason":"Order book is empty"}
 imbalance=(bid_depth-ask_depth)/total
 return {"available":True,"bid_depth":bid_depth,"ask_depth":ask_depth,"imbalance":imbalance,"score":imbalance*3,"bid_levels":len(bids),"ask_levels":len(asks),"source":"Coinbase L2 snapshot + live deltas","updated":BOOK["updated"]}

async def coinbase():
 while True:
  try:
   async with websockets.connect("wss://ws-feed.exchange.coinbase.com",ping_interval=20) as ws:
    await ws.send(json.dumps({"type":"subscribe","product_ids":["BTC-USD"],"channels":["ticker","matches","level2"]}))
    async for raw in ws:
     m=json.loads(raw);typ=m.get("type")
     if typ=="ticker" and m.get("price"):add_tick(float(m["price"]))
     elif typ=="match":
      side="sell" if m.get("side")=="buy" else "buy"
      add_tick(float(m["price"]),float(m["size"]),side,"coinbase",datetime.fromisoformat(m["time"].replace("Z","+00:00")).timestamp())
     elif typ=="snapshot" and m.get("product_id")=="BTC-USD":
      BOOK_BIDS.clear();BOOK_ASKS.clear()
      for p,q in m.get("bids",[]):update_book("buy",p,q)
      for p,q in m.get("asks",[]):update_book("sell",p,q)
      BOOK["updated"]=time.time()
     elif typ=="l2update" and m.get("product_id")=="BTC-USD":
      for side,p,q in m.get("changes",[]):update_book(side,p,q)
      BOOK["updated"]=time.time()
  except Exception:await asyncio.sleep(2)

async def binance():
 while True:
  try:
   # The global Binance endpoint returns HTTP 451 from this US-hosted engine; use Binance.US public spot market data.
   url="wss://stream.binance.us:9443/stream?streams=btcusdt@trade/btcusdt@bookTicker"
   async with websockets.connect(url,ping_interval=20,ping_timeout=20,open_timeout=10) as ws:
    spot_pressure._connected("binance")
    async for raw in ws:
     m=json.loads(raw).get("data",{})
     if m.get("e")=="trade":
      now=time.time();price=float(m["p"]);size=float(m["q"])
      side="sell" if bool(m.get("m")) else "buy"
      spot_pressure.record_trade("binance",side,price,size,m.get("T"))
      PRICE["binance"]=price;PRICE_TS["binance"]=now
     elif m.get("e")=="bookTicker":
      bid=float(m["b"]);ask=float(m["a"]);PRICE["binance"]=(bid+ask)/2;PRICE_TS["binance"]=time.time();EXCH.update({"available":True,"binance_price":(bid+ask)/2,"spread":ask-bid,"updated":time.time()})
  except asyncio.CancelledError:
   raise
  except Exception as exc:
   spot_pressure._failed("binance",exc)
   print(f"Binance spot feed reconnecting: {exc}")
   await asyncio.sleep(3)

async def kalshi_feed():
 global KALSHI
 # Discover markets on a short cadence, accelerating near the 15-minute boundary.
 # Keep order-book polling separate and back off on API rate limits.
 backoff=5
 next_discovery=0.0
 async with httpx.AsyncClient(timeout=8) as client:
  while True:
   now=time.time()
   if KALSHI.get("available"):
    close_ts=float(KALSHI.get("close_ts") or 0)
    KALSHI["seconds_remaining"]=max(0,int(close_ts-now))
   else:
    close_ts=0.0
   active=bool(KALSHI.get("available") and close_ts>now)
   remaining=close_ts-now if active else 0.0
   discovery_interval=2.0 if active and remaining<=20 else 12.0
   if not active:
    discovery_interval=2.0
   if not active or now>=next_discovery:
    result=await fetch_current_market(client)
    checked_at=time.time()
    next_discovery=checked_at+discovery_interval
    if result.get("available"):
     if result.get("ticker")!=KALSHI.get("ticker"):
      # Publish the new ticker/strike together; snapshot() detects this ticker
      # change and resets round-scoped measurements on its next one-second pass.
      KALSHI=result
     else:
      old_quotes=KALSHI.get("contract_quotes")
      KALSHI.update(result)
      KALSHI["stale"]=False
      KALSHI.pop("feed_warning",None)
      if old_quotes:KALSHI["contract_quotes"]=old_quotes
     backoff=5
    elif active:
     # Preserve the last valid strike during a transient discovery error.
     KALSHI.update({"stale":True,"feed_warning":result.get("reason","Kalshi discovery temporarily unavailable")})
     next_discovery=checked_at+max(discovery_interval,backoff)
    else:
     previous=KALSHI.copy()
     reason=result.get("reason","No active Kalshi contract")
     previous.update({"available":False,"stale":True,"reason":reason,"feed_warning":reason,"checked_at":result.get("checked_at")})
     KALSHI=previous
     # A successful response with no active market is not a rate limit: retry
     # quickly so the next round is picked up as soon as Kalshi publishes it.
     rate_limited=("429" in str(reason) or "Too Many Requests" in str(reason))
     if rate_limited:
      next_discovery=checked_at+backoff
      backoff=min(backoff*2,30)
     else:
      backoff=2
      next_discovery=checked_at+2.0

   if KALSHI.get("available") and KALSHI.get("ticker"):
    quotes=await fetch_market_orderbook(client,KALSHI["ticker"])
    if quotes.get("available"):
     KALSHI["contract_quotes"]=quotes
     KALSHI["quote_updated"]=quotes.get("updated")
     KALSHI["quote_stale"]=False
     backoff=5
     remaining=float(KALSHI.get("close_ts") or 0)-time.time()
     await asyncio.sleep(1.5 if 0 < remaining <= 20 else 5)
     continue

    yes_bid=_safe_float(KALSHI.get("yes_bid_dollars"))
    yes_ask=_safe_float(KALSHI.get("yes_ask_dollars"))
    no_bid=_safe_float(KALSHI.get("no_bid_dollars"))
    no_ask=_safe_float(KALSHI.get("no_ask_dollars"))
    if yes_ask is None and no_bid is not None:yes_ask=1.0-no_bid
    if no_ask is None and yes_bid is not None:no_ask=1.0-yes_bid
    previous_quotes=KALSHI.get("contract_quotes") or {}
    if not previous_quotes.get("available") or time.time()-float(previous_quotes.get("updated") or 0)>20:
     try:quote_checked=datetime.fromisoformat(str(KALSHI.get("checked_at") or "").replace("Z","+00:00")).timestamp()
     except (TypeError,ValueError):quote_checked=0.0
     KALSHI["contract_quotes"]={"available":any(v is not None for v in (yes_bid,yes_ask,no_bid,no_ask)),
      "up_bid":yes_bid,"up_ask":yes_ask,"down_bid":no_bid,"down_ask":no_ask,
      "up_spread":(yes_ask-yes_bid) if yes_ask is not None and yes_bid is not None else None,
      "down_spread":(no_ask-no_bid) if no_ask is not None and no_bid is not None else None,
      "up_depth":None,"down_depth":None,"depth_imbalance":None,"updated":quote_checked,
      "source":"Kalshi market-summary quote fallback","reason":quotes.get("reason")}
    KALSHI["quote_stale"]=(not bool(KALSHI.get("contract_quotes",{}).get("available")) or time.time()-float(KALSHI.get("contract_quotes",{}).get("updated") or 0)>20)
    error=quotes.get("reason","Kalshi order book temporarily unavailable")
    if "429" in error or "Too Many Requests" in error:
     await asyncio.sleep(backoff)
     backoff=min(backoff*2,30)
    else:
     await asyncio.sleep(5)
   else:
    await asyncio.sleep(min(max(2.0,backoff),10))
    backoff=min(backoff*2,30)

def _safe_float(value):
 try:
  return float(value) if value is not None else None
 except (TypeError,ValueError):
  return None

async def derivatives():
 global DERIV
 async with httpx.AsyncClient(timeout=8) as client:
  while True:
   try:
    f=await client.get("https://fapi.binance.com/fapi/v1/premiumIndex",params={"symbol":"BTCUSDT"});o=await client.get("https://fapi.binance.com/fapi/v1/openInterest",params={"symbol":"BTCUSDT"});f.raise_for_status();o.raise_for_status()
    now=time.time();funding=float(f.json()["lastFundingRate"]);oi=float(o.json()["openInterest"]);px=PRICE.get("binance") if now-PRICE_TS.get("binance",0)<30 else None
    DERIV_HISTORY.append({"time":now,"funding_rate":funding,"open_interest":oi,"price":px})
    old=next((x for x in DERIV_HISTORY if now-x["time"]>=240),None)
    oi_change=((oi/old["open_interest"])-1)*100 if old and old["open_interest"] else None
    price_change=((px/old["price"])-1)*100 if old and old.get("price") and px else None
    context="INSUFFICIENT HISTORY"
    if oi_change is not None and price_change is not None:
     context="PRICE UP / OI UP" if price_change>0 and oi_change>0 else "PRICE DOWN / OI UP" if price_change<0 and oi_change>0 else "PRICE UP / OI DOWN" if price_change>0 and oi_change<0 else "PRICE DOWN / OI DOWN" if price_change<0 and oi_change<0 else "MIXED"
    DERIV={"available":True,"funding_rate":funding,"open_interest":oi,"source":"Binance public USD-M REST","updated":now,"history_samples":len(DERIV_HISTORY),"oi_change_pct":oi_change,"price_change_pct":price_change,"price_oi_context":context,"funding_change":funding-old["funding_rate"] if old else None,"liquidations":{"available":False,"reason":"No reliable liquidation feed configured; excluded from scoring."}}
   except Exception:DERIV={"available":False,"reason":"Derivatives endpoint unavailable"}
   await asyncio.sleep(30)

def snapshot():
 global ROUND_TICKER,ROUND_TIMELINE,LAST_TIMELINE_SAMPLE,ROUND_START_TS,ROUND_CVD,ROUND_BUY,ROUND_SELL,ROUND_PV,ROUND_VOLUME,ROUND_CARRYOVER,EXCH,PREDICTION_MEMORY,PATH_MEMORY,KALSHI_QUOTE_HISTORY,QUOTE_HISTORY_TICKER,LAST_QUOTE_SAMPLE
 aggregate()
 frames={k:calculate(list(v)) for k,v in BARS.items()}
 for k,f in frames.items(): f["advanced"]=calculate_advanced(list(BARS[k]))
 now_ts=time.time()
 tf_seconds={"1m":60,"3m":180,"5m":300,"15m":900,"1h":3600}
 completed_rows={tf:[b for b in list(BARS[tf]) if int(b.get("time",0))+tf_seconds[tf]<=now_ts] for tf in BARS}
 for tf in BARS:
  frames[tf]["rolling"]=analyze_rolling_candles(completed_rows[tf][-15:])
 completed_frames={tf:calculate(rows) for tf,rows in completed_rows.items()}
 for tf,frame in completed_frames.items(): frame["advanced"]=calculate_advanced(completed_rows[tf])
 for k,f in frames.items():
  f["structure"]=structure(list(BARS[k]))
  if f.get("ready"):f["structure_score"]=f["structure"]["score"]
 for k,f in completed_frames.items():
  f["structure"]=structure(completed_rows[k])
  if f.get("ready"):f["structure_score"]=f["structure"]["score"]
 cb=PRICE.get("coinbase");bn=PRICE.get("binance")
 if cb and bn and time.time()-PRICE_TS.get("coinbase",0)<15 and time.time()-PRICE_TS.get("binance",0)<15:
  basis=(bn-cb)/cb*10000
  EXCH.update({"available":True,"coinbase_price":cb,"binance_price":bn,"basis_bps":basis,"score":0,"updated":time.time(),"note":"Basis is divergence context, not directional pressure."})
 else:
  EXCH={"available":False,"reason":"Waiting for fresh synchronized Coinbase and Binance prices"}
 ticker=KALSHI.get("ticker") if KALSHI.get("available") else None
 if ticker and ticker!=ROUND_TICKER:
  if ROUND_TICKER:
   prior_pressure=spot_pressure.build_state(now_ts)
   ROUND_CARRYOVER={"score":prior_pressure.get("score"),"delta":prior_pressure.get("delta"),
    "captured_at":now_ts,"from_ticker":ROUND_TICKER,"available":bool(prior_pressure.get("available"))}
  else:
   ROUND_CARRYOVER={}
  ROUND_TICKER=ticker;ROUND_TIMELINE.clear();LAST_TIMELINE_SAMPLE=0
  ROUND_START_TS=float(KALSHI.get("open_ts") or time.time())
  ROUND_CVD=0.0;ROUND_BUY=0.0;ROUND_SELL=0.0;ROUND_PV=0.0;ROUND_VOLUME=0.0
  for trade in TRADES:
   if trade["time"]>=ROUND_START_TS:
    if trade["side"]=="buy":ROUND_CVD+=trade["size"];ROUND_BUY+=trade["size"]
    else:ROUND_CVD-=trade["size"];ROUND_SELL+=trade["size"]
    ROUND_PV+=trade["price"]*trade["size"];ROUND_VOLUME+=trade["size"]
 flow=flow_state()
 carry_age=max(0.0,now_ts-float(ROUND_CARRYOVER.get("captured_at") or now_ts)) if ROUND_CARRYOVER else 9999.0
 carry_weight=0.15*max(0.0,1.0-carry_age/240.0) if ROUND_CARRYOVER.get("available") else 0.0
 flow["carryover_score"]=ROUND_CARRYOVER.get("score") if carry_weight>0 else 0.0
 flow["carryover_weight"]=round(carry_weight,3)
 flow["carryover_age_seconds"]=round(carry_age,1) if carry_weight>0 else None
 flow["carryover_from_ticker"]=ROUND_CARRYOVER.get("from_ticker") if carry_weight>0 else None
 round_vwap=ROUND_PV/ROUND_VOLUME if ROUND_VOLUME else None
 profile={}
 for trade in list(TRADES)[-5000:]:
  bucket=round(trade["price"]/25)*25
  profile[bucket]=profile.get(bucket,0.0)+trade["size"]
 poc=max(profile,key=profile.get) if profile else None
 flow["anchored_vwap"]=round(round_vwap,2) if round_vwap else None
 flow["anchored_vwap_available"]=round_vwap is not None
 flow["volume_profile"]={"available":bool(profile),"point_of_control":poc,"bucket_usd":25,"sample_trades":min(len(TRADES),5000),"source":"Coinbase classified trade prints; rolling bounded sample","note":"Approximate trade-print profile, not full-exchange volume-at-price."}
 # Keep the existing prediction inputs unchanged. CVD is surfaced as a separate
 # diagnostic only, not injected as an additional settlement-model vote.
 state=build_state(frames,flow,book_state(),EXCH,DERIV,PREVIOUS,completed_frames,completed_rows.get("1m",[])[-3:],KALSHI)
 momentum_intelligence=build_momentum_intelligence(frames,completed_frames,flow)
 state["momentum_intelligence"]=momentum_intelligence
 confirmed_side=state.get("confirmed","WAIT")
 momentum_opposes_confirmation=(confirmed_side=="UP" and momentum_intelligence.get("direction")=="DOWN") or (confirmed_side=="DOWN" and momentum_intelligence.get("direction")=="UP")
 if confirmed_side in ("UP","DOWN") and momentum_opposes_confirmation and abs(float(momentum_intelligence.get("score") or 0.0))>=0.24:
  state["confirmed"]="WAIT"
  details=state.get("confirmation_details") or {}
  details["momentum_confirmed"]=False
  details["momentum_conflict"]=True
  details["reason"]="Fast RSI / MACD momentum is opposing the otherwise-confirmed direction; confirmation is withheld until momentum aligns or the conflict clears."
  state["confirmation_details"]=details
 # Momentum can raise reversal risk and inform the early lean, but does not directly
 # rewrite the official settlement side or its underlying scoring inputs.
 current_lean=state.get("lean","NEUTRAL")
 momentum_side=momentum_intelligence.get("direction","NEUTRAL")
 momentum_score=abs(float(momentum_intelligence.get("score") or 0.0))
 momentum_opposes=(current_lean=="UP" and momentum_side=="DOWN") or (current_lean=="DOWN" and momentum_side=="UP")
 if momentum_opposes and momentum_score>=0.18:
  momentum_risk=min(88,round(25+momentum_score*38+(14 if momentum_intelligence.get("flow_conflict") else 0)))
  state["flip_risk"]=max(int(state.get("flip_risk") or 0),momentum_risk)
  state["flip_risk_level"]="HIGH" if state["flip_risk"]>=70 else "ELEVATED" if state["flip_risk"]>=42 else "LOW"
  state["flip_warning"]="RSI / MACD MOMENTUM SHIFT AGAINST CURRENT LEAN"
 flow_display=dict(flow)
 flow_display["round_cvd"]=round(ROUND_CVD,8)
 flow_display["round_buy_volume"]=round(ROUND_BUY,8)
 flow_display["round_sell_volume"]=round(ROUND_SELL,8)
 flow_display["round_volume"]=round(ROUND_VOLUME,8)
 flow_display["round_cvd_available"]=ROUND_VOLUME>0
 state["spot_pressure"]=flow_display
 timeframe_health={}
 for tf,seconds in tf_seconds.items():
  count=len(completed_rows[tf]);last=BARS[tf][-1] if BARS[tf] else None
  source="Coinbase 1m candles aggregated into 3m" if tf=="3m" else HISTORY_STATUS.get(tf,{}).get("source","Coinbase history / live feed")
  required=55
  status="LIVE" if frames[tf].get("ready") else "WARMING" if count else "MISSING"
  reason=None if status=="LIVE" else (f"Need {required} completed candles for full indicator pack; have {count}." if count else HISTORY_STATUS.get("1m",{}).get("reason","Waiting for candle history."))
  timeframe_health[tf]={"status":status,"completed_candles":count,"required_candles":required,"last_candle_age_seconds":round(max(0,now_ts-(int(last.get("time",0))+seconds)),1) if last else None,"source":source,"reason":reason}
 state["timeframe_health"]=timeframe_health
 state["kalshi_market"]=KALSHI.copy()
 now=time.time()
 if cb and now-PRICE_TS.get("coinbase",0)<15:spot=cb;spot_source="Coinbase";spot_age=now-PRICE_TS["coinbase"]
 elif bn and now-PRICE_TS.get("binance",0)<15:spot=bn;spot_source="Binance";spot_age=now-PRICE_TS["binance"]
 else:spot=None;spot_source=None;spot_age=None
 raw_prediction=build_kalshi_prediction(KALSHI,spot,frames,state.get("technical_directional_score",0),state.get("confirmed","WAIT"),{k:list(v) for k,v in BARS.items()},flow)
 state["raw_kalshi_prediction"]=raw_prediction
 state["kalshi_prediction"]=raw_prediction
 state["swing_levels"]=build_swing_levels(frames,spot)
 # Separate chart-reading diagnostics; intentionally excluded from all prediction inputs.
 state["price_action_intelligence"]=build_price_action_intelligence(completed_rows,frames,spot)

 # Track actual Kalshi repricing across fresh order-book snapshots. Stale quotes
 # and extremely wide spreads are excluded from rapid-repricing alerts.
 quote_momentum={"available":False,"alert":False,"reason":"Waiting for fresh Kalshi quote history."}
 quotes=KALSHI.get("contract_quotes") or {}
 quote_updated=float(quotes.get("updated") or 0)
 quote_age=max(0.0,time.time()-quote_updated) if quote_updated else 9999.0
 if quotes.get("available") and not KALSHI.get("quote_stale") and quote_age<=20:
  q_up_bid=_safe_float(quotes.get("up_bid"));q_up_ask=_safe_float(quotes.get("up_ask"))
  q_down_bid=_safe_float(quotes.get("down_bid"));q_down_ask=_safe_float(quotes.get("down_ask"))
  q_up=(q_up_bid+q_up_ask)/2 if q_up_bid is not None and q_up_ask is not None else q_up_ask
  q_down=(q_down_bid+q_down_ask)/2 if q_down_bid is not None and q_down_ask is not None else q_down_ask
  q_up_spread=(q_up_ask-q_up_bid) if q_up_ask is not None and q_up_bid is not None else None
  q_down_spread=(q_down_ask-q_down_bid) if q_down_ask is not None and q_down_bid is not None else None
  paired_quotes_reliable=(q_up is not None and q_down is not None
   and (q_up_spread is None or q_up_spread<=0.30)
   and (q_down_spread is None or q_down_spread<=0.30))
  if paired_quotes_reliable:
   quote_momentum={"available":True,"alert":False,"price_available":True,
    "price_score":max(-1.0,min(1.0,(q_up-q_down)*1.5)),
    "up_mid":round(q_up,4),"down_mid":round(q_down,4),"quote_age_seconds":round(quote_age,1),
    "reason":"Fresh paired Kalshi contract prices are included as a market-consensus input."}
 if ticker and ticker!=QUOTE_HISTORY_TICKER:
  QUOTE_HISTORY_TICKER=ticker;KALSHI_QUOTE_HISTORY.clear();LAST_QUOTE_SAMPLE=0.0
 if quotes.get("available") and not KALSHI.get("quote_stale") and quote_age<=20 and quote_updated>LAST_QUOTE_SAMPLE:
  up_bid=_safe_float(quotes.get("up_bid"));up_ask=_safe_float(quotes.get("up_ask"))
  down_bid=_safe_float(quotes.get("down_bid"));down_ask=_safe_float(quotes.get("down_ask"))
  up_mid=(up_bid+up_ask)/2 if up_bid is not None and up_ask is not None else up_ask
  down_mid=(down_bid+down_ask)/2 if down_bid is not None and down_ask is not None else down_ask
  if up_mid is not None or down_mid is not None:
   KALSHI_QUOTE_HISTORY.append({"updated":quote_updated,"up":up_mid,"down":down_mid})
   LAST_QUOTE_SAMPLE=quote_updated
  prior=next((x for x in reversed(KALSHI_QUOTE_HISTORY) if 8<=quote_updated-x["updated"]<=25),None)
  if prior:
   up_change=(up_mid-prior["up"]) if up_mid is not None and prior.get("up") is not None else None
   down_change=(down_mid-prior["down"]) if down_mid is not None and prior.get("down") is not None else None
   chosen=("UP",up_change) if up_change is not None and (down_change is None or abs(up_change)>=abs(down_change)) else ("DOWN",down_change) if down_change is not None else (None,None)
   side,change=chosen
   spread_up=(up_ask-up_bid) if up_ask is not None and up_bid is not None else None
   spread_down=(down_ask-down_bid) if down_ask is not None and down_bid is not None else None
   chosen_spread=spread_up if side=="UP" else spread_down
   alert=bool(change is not None and abs(change)>=0.20 and (chosen_spread is None or chosen_spread<=0.30))
   quote_momentum={"available":True,"alert":alert,"side":side if alert else None,
    "up_change_cents":round(up_change*100,1) if up_change is not None else None,
    "down_change_cents":round(down_change*100,1) if down_change is not None else None,
    "window_seconds":round(quote_updated-prior["updated"],1),"quote_age_seconds":round(quote_age,1),
    "up_mid":round(up_mid,4) if up_mid is not None else None,"down_mid":round(down_mid,4) if down_mid is not None else None,
    "price_available":bool(up_mid is not None and down_mid is not None and (spread_up is None or spread_up<=0.30) and (spread_down is None or spread_down<=0.30)),
    "price_score":max(-1.0,min(1.0,(up_mid-down_mid)*1.5)) if up_mid is not None and down_mid is not None and (spread_up is None or spread_up<=0.30) and (spread_down is None or spread_down<=0.30) else None,
    "reason":"Fresh Kalshi midpoint moved at least 20¢ within 8–25 seconds." if alert else "Fresh quotes have not crossed the rapid-repricing threshold."}
 state["market_path_forecast"]=build_market_path_forecast(
  frames,completed_frames,completed_rows.get("1m",[])[-15:],
  list(BARS["1m"])[-1] if BARS["1m"] else None,KALSHI,spot,
  raw_prediction,quote_momentum,PATH_MEMORY,flow)
 PATH_MEMORY=state["market_path_forecast"].get("path_memory",PATH_MEMORY)
 state["market_scenarios"]=build_market_scenarios(frames,state["market_path_forecast"],state["swing_levels"],spot,KALSHI,flow)
 # Compute the independent strike lens before finalizing settlement direction.
 state["strike_technical_lean"]=build_strike_technical_lean(KALSHI,spot,raw_prediction,flow,book_state())
 state["early_directional_signal"]=build_early_directional_signal(
  frames,completed_frames,flow,book_state(),KALSHI,spot,
  state["strike_technical_lean"],quote_momentum,momentum_intelligence)
 # Reassess the raw settlement view using the live path and independent participation/quote confirmation.
 state["kalshi_prediction"],PREDICTION_MEMORY=stabilize_prediction(
  raw_prediction,KALSHI.get("ticker"),PREDICTION_MEMORY,time.time(),
  state["market_path_forecast"],state["strike_technical_lean"],flow,book_state(),
  quote_momentum,state["swing_levels"])
 # Evaluate both contracts independently; this does not change the official settlement side.
 state["entry_opportunities"]={}
 for opportunity_side in ("ABOVE","BELOW"):
  side_prediction=dict(state["kalshi_prediction"])
  if side_prediction.get("available"):
   side_prediction["side"]=opportunity_side
   state["entry_opportunities"]["UP" if opportunity_side=="ABOVE" else "DOWN"]=build_entry_opportunity(KALSHI,side_prediction,spot)
 state["entry_opportunity"]=build_entry_opportunity(KALSHI,state["kalshi_prediction"],spot)
 state["prediction_conviction"]=build_prediction_conviction(
  state["kalshi_prediction"],state["early_directional_signal"],state["market_path_forecast"],
  flow,frames,state["strike_technical_lean"],book_state())
 state["opportunity_intelligence"]={
  "available":bool(KALSHI.get("available") and KALSHI.get("contract_quotes",{}).get("available")),
  "ticker":KALSHI.get("ticker"),"seconds_remaining":KALSHI.get("seconds_remaining"),
  "sides":state["entry_opportunities"],
  "note":"UP and DOWN target-touch probabilities and time estimates are separate provisional model estimates."
 }
 state["kalshi_contract_quotes"]=KALSHI.get("contract_quotes")
 now=time.time()
 if KALSHI.get("available") and now-LAST_TIMELINE_SAMPLE>=10:
  ROUND_TIMELINE.append({"elapsed_seconds":max(0,int(now-(ROUND_START_TS or now))),"lean":state["lean"],"strength":state["strength"],"flip_risk":state["flip_risk"],"primary":state["kalshi_prediction"].get("side","WAIT")})
  LAST_TIMELINE_SAMPLE=now
 state["round_timeline"]={"ticker":ROUND_TICKER,"samples":list(ROUND_TIMELINE)}
 state["candles"]={k:list(v)[-180:] for k,v in BARS.items()}
 state["chart_indicators"]={}
 from .indicators import rsi as calc_rsi
 for tf,bars in BARS.items():
  closes=[float(x["close"]) for x in bars]
  e12,e26=ema(closes,12),ema(closes,26)
  macd_line=[a-b for a,b in zip(e12,e26)]
  macd_signal=ema(macd_line,9)
  rsi_values=[calc_rsi(closes[:i+1]) if i>=14 else None for i in range(len(closes))]
  state["chart_indicators"][tf]={"ema9":ema(closes,9)[-48:],"ema21":ema(closes,21)[-48:],"ema50":ema(closes,50)[-48:],"rsi14":rsi_values[-48:],"macd":macd_line[-48:],"macd_signal":macd_signal[-48:],"macd_histogram":[a-b for a,b in zip(macd_line[-48:],macd_signal[-48:])] }
 state.update({"price":spot,"price_source":spot_source,"prices":PRICE.copy(),"feed_age_seconds":max(0,spot_age) if spot_age is not None else None,"timestamp":datetime.now(timezone.utc).isoformat()})
 return state

@asynccontextmanager
async def lifespan(app):
 global TASKS
 # Start serving health checks immediately; public candle-history requests must not
 # block FastAPI startup while Railway is waiting for /health.
 TASKS=[asyncio.create_task(preload_history()),asyncio.create_task(history_recovery()),
  asyncio.create_task(coinbase()),asyncio.create_task(binance()),
  asyncio.create_task(spot_pressure.kraken_spot()),asyncio.create_task(spot_pressure.okx_spot()),asyncio.create_task(spot_pressure.bybit_spot()),
  asyncio.create_task(derivatives()),asyncio.create_task(kalshi_feed())]
 yield
 for t in TASKS:t.cancel()
 await asyncio.gather(*TASKS,return_exceptions=True)

app=FastAPI(title="BTC Intelligence Pro Python Engine",version="0.1.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv("CORS_ORIGINS","*").split(","),allow_methods=["*"],allow_headers=["*"])
@app.get("/health")
async def health():return {"ok":True,"service":"btc-intelligence-python"}
@app.get("/api/state")
async def get_state():
 global PREVIOUS
 s=snapshot();PREVIOUS={"lean":s["lean"],"strength":s["strength"]};return s
@app.websocket("/ws")
async def stream(ws:WebSocket):
 global PREVIOUS
 await ws.accept()
 try:
  while True:
   s=snapshot();PREVIOUS={"lean":s["lean"],"strength":s["strength"]}
   await ws.send_json(s);await asyncio.sleep(1)
 except (WebSocketDisconnect,RuntimeError):pass
