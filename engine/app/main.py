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
from . import derivatives_pressure
from . import combined_tug
from .cross_intelligence import build_cross_intelligence
from .signal_intelligence import build_signal_intelligence
from .brain_coordinator import coordinate_brains
from .advanced_evidence import build_advanced_evidence
from .auction_intelligence import build_auction_intelligence
from .path_intelligence import build_path_intelligence, build_entry_timing_intelligence
from .micro_timeframes import update_micro_candles, build_micro_timeframe_intelligence, MICRO_BARS
from .coinbase_feed import recoverable_missing_trades

BARS={k:deque(maxlen=1200) for k in ("1m","3m","5m","15m","1h")}
SNAPSHOT_CACHE=None;SNAPSHOT_CACHE_AT=0.0;SNAPSHOT_LOCK=asyncio.Lock()
COINBASE_LAST_TRADE_ID=None;COINBASE_TRADE_GAP=False;COINBASE_GAP_AT=0.0
COINBASE_RECOVERY_LOCK=asyncio.Lock();COINBASE_SEEN_TRADE_IDS=set();COINBASE_SEEN_TRADE_ORDER=deque(maxlen=5000)
TRADES=deque(maxlen=5000);BOOK={"available":False};EXCH={"available":False};DERIV={"available":False}
BOOK_BIDS={};BOOK_ASKS={}
BOOK_HISTORY=deque(maxlen=120);BOOK_HISTORY_LAST_TS=0.0
PRICE={};PRICE_TS={};LAST_TICK=0;PREVIOUS=None;TASKS=[];KALSHI={"available":False,"reason":"Waiting for first Kalshi poll"}
ROUND_TICKER=None
HISTORY_STATUS={"1m":{"status":"WARMING","reason":"Historical candles not loaded"}}
ROUND_START_TS=0;ROUND_CVD=0.0;ROUND_BUY=0.0;ROUND_SELL=0.0;ROUND_PV=0.0;ROUND_VOLUME=0.0;ROUND_CARRYOVER={}
ROUND_TRANSITIONS={"ticker":None,"round_expired_detected_at":None,"market_discovered_at":None,"strike_loaded_at":None,"quote_available_at":None,"preliminary_signal_at":None,"settlement_prediction_at":None,"discovery_duration_ms":None,"market_open_to_discovery_ms":None};DERIV_HISTORY=deque(maxlen=120)
KALSHI_QUOTE_HISTORY=deque(maxlen=120);QUOTE_HISTORY_TICKER=None;LAST_QUOTE_SAMPLE=0.0
PREDICTION_MEMORY={"ticker":None,"side":"WAIT","candidate":None,"samples":0,"last_sample":0.0}
PATH_MEMORY={"ticker":None,"side":"SIDEWAYS","candidate":None,"candidate_samples":0,"last_sample":0}

def add_tick(price,size=0,side=None,source="coinbase",timestamp=None):
 global LAST_TICK,ROUND_CVD,ROUND_BUY,ROUND_SELL,ROUND_PV,ROUND_VOLUME
 now=float(timestamp or time.time());minute=int(now)//60*60;PRICE[source]=price;PRICE_TS[source]=time.time();LAST_TICK=now
 if source!="coinbase": return
 update_micro_candles(price,now,size)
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

def _history_needs_recovery(status):
 return any((status.get(tf) or {}).get("status")=="MISSING"
            for tf in ("1m","5m","15m","1h"))


async def history_recovery():
 while True:
  # Retry any failed historical timeframe, not only 1m. A healthy 1m feed
  # must not leave a failed 5m/15m/1h history permanently warming.
  if _history_needs_recovery(HISTORY_STATUS):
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
 result=spot_pressure.build_state(round_start_ts=ROUND_START_TS)
 gap_active=bool(COINBASE_TRADE_GAP and COINBASE_GAP_AT and time.time()-COINBASE_GAP_AT<=900)
 result["coinbase_trade_gap_detected"]=gap_active
 result["coinbase_trade_gap_age_seconds"]=round(time.time()-COINBASE_GAP_AT,1) if gap_active else None
 if gap_active:
  result["data_quality_warning"]="Coinbase heartbeat/match sequence gap detected within the last 15 minutes; Coinbase cumulative delta may be incomplete. Flow direction is discounted until recovery or the warning window expires."
  result["coinbase_gap_score_discount"]=0.50
  if result.get("score") is not None:result["score"]=round(float(result["score"])*.50,3)
  if result.get("delta") is not None:result["delta"]=round(float(result["delta"])*.50,4)
  for item in (result.get("windows") or {}).values():
   if item.get("delta") is not None:item["delta"]=round(float(item["delta"])*.50,4)
  for item in (result.get("groups") or {}).values():
   if item.get("delta") is not None:item["delta"]=round(float(item["delta"])*.50,4)
  delta=result.get("delta")
  result["side"]="BUYERS" if delta is not None and delta>=.12 else "SELLERS" if delta is not None and delta<=-.12 else "BALANCED" if delta is not None else "WAITING"
 return result

def update_book(side, price, size):
 book=BOOK_BIDS if side=="buy" else BOOK_ASKS
 p=float(price);q=float(size)
 if q<=0:book.pop(p,None)
 else:book[p]=q

def book_state():
 global BOOK_HISTORY_LAST_TS
 age=time.time()-float(BOOK.get("updated") or 0)
 if not BOOK.get("updated") or age<0 or age>12:
  return {"available":False,"reason":"Waiting for a fresh synchronized Coinbase L2 snapshot"}
 bids=sorted(BOOK_BIDS.items(),reverse=True)[:20]
 asks=sorted(BOOK_ASKS.items())[:20]
 bid_depth=sum(q for _,q in bids);ask_depth=sum(q for _,q in asks);total=bid_depth+ask_depth
 if not total:return {"available":False,"reason":"Order book is empty"}
 imbalance=(bid_depth-ask_depth)/total
 updated=float(BOOK["updated"])
 if updated>BOOK_HISTORY_LAST_TS:
  BOOK_HISTORY.append({"time":updated,"bid_depth":bid_depth,"ask_depth":ask_depth,"imbalance":imbalance})
  BOOK_HISTORY_LAST_TS=updated
 recent=[x for x in BOOK_HISTORY if 0<=time.time()-x["time"]<=30]
 prior=recent[:-1][-8:]
 bid_replenishment=ask_replenishment=None
 if len(prior)>=3:
  bid_floor=min(x["bid_depth"] for x in prior)
  ask_floor=min(x["ask_depth"] for x in prior)
  bid_replenishment=(bid_depth/bid_floor-1)*100 if bid_floor>0 else None
  ask_replenishment=(ask_depth/ask_floor-1)*100 if ask_floor>0 else None
 if bid_replenishment is not None and bid_replenishment>=25 and bid_replenishment>=(ask_replenishment or 0)+10:
  replenishment_status="BID DEPTH REPLENISHING"
 elif ask_replenishment is not None and ask_replenishment>=25 and ask_replenishment>=(bid_replenishment or 0)+10:
  replenishment_status="ASK DEPTH REPLENISHING"
 else:
  replenishment_status="NO CLEAR DEPTH REPLENISHMENT"
 return {"available":True,"bid_depth":bid_depth,"ask_depth":ask_depth,"imbalance":imbalance,"score":imbalance*3,"bid_levels":len(bids),"ask_levels":len(asks),"source":"Coinbase L2 snapshot + live deltas","updated":BOOK["updated"],
  "depth_replenishment":{"available":len(prior)>=3,"status":replenishment_status,
   "bid_replenishment_pct":round(bid_replenishment,1) if bid_replenishment is not None else None,
   "ask_replenishment_pct":round(ask_replenishment,1) if ask_replenishment is not None else None,
   "samples":len(recent),"window_seconds":30,
   "note":"Depth change is descriptive order-book context, not a standalone directional vote."}}

def _remember_coinbase_trade_id(trade_id):
 if trade_id in COINBASE_SEEN_TRADE_IDS:return
 if len(COINBASE_SEEN_TRADE_ORDER)==COINBASE_SEEN_TRADE_ORDER.maxlen:
  expired=COINBASE_SEEN_TRADE_ORDER.popleft()
  COINBASE_SEEN_TRADE_IDS.discard(expired)
 COINBASE_SEEN_TRADE_ORDER.append(trade_id)
 COINBASE_SEEN_TRADE_IDS.add(trade_id)

async def recover_coinbase_gap(after_id,before_id):
 global COINBASE_LAST_TRADE_ID,COINBASE_TRADE_GAP,COINBASE_GAP_AT,ROUND_CVD,ROUND_BUY,ROUND_SELL,ROUND_PV,ROUND_VOLUME
 try:
  after_id=int(after_id);before_id=int(before_id)
 except (TypeError,ValueError):
  return
 if before_id-after_id<=1:return
 async with COINBASE_RECOVERY_LOCK:
  gap_marker=COINBASE_GAP_AT
  try:
   async with httpx.AsyncClient(timeout=5) as client:
    response=await client.get("https://api.exchange.coinbase.com/products/BTC-USD/trades",params={"limit":1000})
    response.raise_for_status()
    missing=recoverable_missing_trades(after_id,before_id,response.json())
   if missing is None:
    print(f"Coinbase match gap {after_id}->{before_id} could not be fully recovered from the public trade endpoint.")
    return
   recovered=0
   for row in missing:
    trade_id=int(row["trade_id"])
    if trade_id in COINBASE_SEEN_TRADE_IDS:continue
    side="sell" if str(row.get("side","")).lower()=="buy" else "buy"
    price=float(row["price"]);size=float(row["size"])
    stamp=datetime.fromisoformat(str(row["time"]).replace("Z","+00:00")).timestamp()
    spot_pressure.record_trade("coinbase",side,price,size,stamp)
    TRADES.append({"time":stamp,"price":price,"size":size,"side":side})
    if ROUND_START_TS and stamp>=ROUND_START_TS:
     if side=="buy":ROUND_CVD+=size;ROUND_BUY+=size
     else:ROUND_CVD-=size;ROUND_SELL+=size
     ROUND_PV+=price*size;ROUND_VOLUME+=size
    _remember_coinbase_trade_id(trade_id)
    recovered+=1
   COINBASE_LAST_TRADE_ID=max(COINBASE_LAST_TRADE_ID or 0,before_id-1)
   if COINBASE_GAP_AT==gap_marker:
    COINBASE_TRADE_GAP=False;COINBASE_GAP_AT=0.0
   print(f"Recovered {recovered}/{len(missing)} missing Coinbase match prints for IDs {after_id+1}-{before_id-1}.")
  except Exception as exc:
   print(f"Coinbase trade-gap recovery failed: {type(exc).__name__}: {str(exc)[:160]}")

async def coinbase():
 global COINBASE_LAST_TRADE_ID,COINBASE_TRADE_GAP,COINBASE_GAP_AT
 COINBASE_LAST_TRADE_ID=None;COINBASE_TRADE_GAP=False
 while True:
  try:
   async with websockets.connect("wss://ws-feed.exchange.coinbase.com",ping_interval=20,ping_timeout=20,open_timeout=10) as ws:
    spot_pressure._connected("coinbase")
    await ws.send(json.dumps({"type":"subscribe","product_ids":["BTC-USD"],"channels":["ticker","matches","level2","heartbeat"]}))
    async for raw in ws:
     m=json.loads(raw);typ=m.get("type")
     if typ=="heartbeat" and m.get("product_id")=="BTC-USD":
      heartbeat_id=int(m.get("last_trade_id") or 0)
      if COINBASE_LAST_TRADE_ID is not None and heartbeat_id>COINBASE_LAST_TRADE_ID:
       COINBASE_TRADE_GAP=True;COINBASE_GAP_AT=time.time()
       print(f"Coinbase heartbeat detected missing match prints: last match {COINBASE_LAST_TRADE_ID}, heartbeat {heartbeat_id}")
       asyncio.create_task(recover_coinbase_gap(COINBASE_LAST_TRADE_ID,heartbeat_id+1))
     elif typ=="ticker" and m.get("price"):add_tick(float(m["price"]))
     elif typ=="match":
      trade_id=int(m.get("trade_id") or 0)
      previous_trade_id=COINBASE_LAST_TRADE_ID
      if previous_trade_id is not None and trade_id>previous_trade_id+1:
       COINBASE_TRADE_GAP=True;COINBASE_GAP_AT=time.time()
       print(f"Coinbase match sequence gap: {previous_trade_id} -> {trade_id}")
       asyncio.create_task(recover_coinbase_gap(previous_trade_id,trade_id))
      COINBASE_LAST_TRADE_ID=max(COINBASE_LAST_TRADE_ID or trade_id,trade_id)
      if trade_id not in COINBASE_SEEN_TRADE_IDS:
       side="sell" if m.get("side")=="buy" else "buy"
       add_tick(float(m["price"]),float(m["size"]),side,"coinbase",datetime.fromisoformat(m["time"].replace("Z","+00:00")).timestamp())
       _remember_coinbase_trade_id(trade_id)
     elif typ=="snapshot" and m.get("product_id")=="BTC-USD":
      BOOK_BIDS.clear();BOOK_ASKS.clear()
      for p,q in m.get("bids",[]):update_book("buy",p,q)
      for p,q in m.get("asks",[]):update_book("sell",p,q)
      BOOK["updated"]=time.time()
     elif typ=="l2update" and m.get("product_id")=="BTC-USD":
      for side,p,q in m.get("changes",[]):update_book(side,p,q)
      BOOK["updated"]=time.time()
  except asyncio.CancelledError:
   raise
  except Exception as exc:
   spot_pressure._failed("coinbase",exc)
   print(f"Coinbase spot feed reconnecting: {exc}")
   await asyncio.sleep(2)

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

async def kalshi_discovery_feed():
 global KALSHI
 # Market discovery is independent of order-book polling. When Kalshi exposes
 # the next ticker early, stage it without replacing the still-active contract.
 backoff=2.0
 next_discovery=0.0
 async with httpx.AsyncClient(timeout=5) as client:
  while True:
   now=time.time()
   active=bool(KALSHI.get("available") and float(KALSHI.get("close_ts") or 0)>now)
   close_ts=float(KALSHI.get("close_ts") or 0)
   remaining=close_ts-now if active else 0.0
   if KALSHI.get("available") and close_ts and close_ts<=now and ROUND_TRANSITIONS.get("expiry_ticker")!=KALSHI.get("ticker"):
    ROUND_TRANSITIONS["round_expired_detected_at"]=now
    ROUND_TRANSITIONS["expiry_ticker"]=KALSHI.get("ticker")
   staged=KALSHI.get("next_market")
   if staged and float(staged.get("open_ts") or 0)<=now<float(staged.get("close_ts") or 0):
    old_ticker=KALSHI.get("ticker")
    if not active or old_ticker==staged.get("ticker"):
     preloaded_at=float(KALSHI.get("next_market_discovered_at") or now)
     preload_duration=KALSHI.get("next_market_discovery_duration_ms")
     KALSHI=dict(staged)
     KALSHI.update({"stale":False,"discovery_state":"PRELOADED MARKET ACTIVATED","discovery_checked_at":now,
                    "next_market_discovered_at":preloaded_at,"next_market_discovery_duration_ms":preload_duration})
     KALSHI.pop("next_market",None)
     open_ts=float(KALSHI.get("open_ts") or now)
     ROUND_TRANSITIONS.update({"ticker":KALSHI.get("ticker"),"market_discovered_at":preloaded_at,
       "market_activated_at":now,"preload_lead_seconds":round(max(0,open_ts-preloaded_at),1),
       "strike_loaded_at":preloaded_at if KALSHI.get("floor_strike") else None,
       "market_open_to_discovery_ms":round(max(0,(preloaded_at-open_ts)*1000)),
       "discovery_duration_ms":KALSHI.get("discovery_duration_ms",0),
       "round_expired_detected_at":(ROUND_TRANSITIONS.get("round_expired_detected_at") or now) if old_ticker else None,
       "quote_available_at":None,"preliminary_signal_at":None,"settlement_prediction_at":None})
     active=True
     remaining=float(KALSHI.get("close_ts") or 0)-now
   if now>=next_discovery:
    started=time.time()
    result=await fetch_current_market(client)
    checked_at=time.time()
    duration_ms=round((checked_at-started)*1000)
    discovered_next=result.get("next_market")
    if discovered_next:
     current_ticker=KALSHI.get("ticker")
     if discovered_next.get("ticker")!=current_ticker:
      KALSHI["next_market"]=discovered_next
      KALSHI["next_market_discovered_at"]=checked_at
      KALSHI["next_market_discovery_duration_ms"]=duration_ms
    if result.get("available"):
     current_still_active=bool(KALSHI.get("available") and float(KALSHI.get("close_ts") or 0)>checked_at)
     same_ticker=result.get("ticker")==KALSHI.get("ticker")
     if current_still_active and not same_ticker:
      # Never switch away from an unexpired contract. Treat the newly found
      # contract as a staged next round instead.
      KALSHI["next_market"]=result
      KALSHI["next_market_discovered_at"]=checked_at
      KALSHI["next_market_discovery_duration_ms"]=duration_ms
     else:
      old_quotes=KALSHI.get("contract_quotes") if same_ticker else None
      old_quote_age=checked_at-float((old_quotes or {}).get("updated") or 0)
      KALSHI=result
      if discovered_next and discovered_next.get("ticker")!=KALSHI.get("ticker"):
       KALSHI["next_market_discovered_at"]=checked_at
       KALSHI["next_market_discovery_duration_ms"]=duration_ms
      if old_quotes and old_quotes.get("ticker")==KALSHI.get("ticker") and 0<=old_quote_age<=20:
       KALSHI["contract_quotes"]=old_quotes
       KALSHI["quote_updated"]=old_quotes.get("updated")
       KALSHI["quote_stale"]=False
      else:
       KALSHI["contract_quotes"]={"available":False,"ticker":KALSHI.get("ticker"),"reason":"Waiting for a fresh quote snapshot for this exact ticker."}
       KALSHI["quote_stale"]=True
      KALSHI.update({"stale":False,"discovery_state":"MARKET FOUND",
                     "discovery_duration_ms":duration_ms,"discovery_checked_at":checked_at})
      ROUND_TRANSITIONS.update({"ticker":KALSHI.get("ticker"),
       "market_discovered_at":ROUND_TRANSITIONS.get("market_discovered_at") if same_ticker else checked_at,
       "strike_loaded_at":(ROUND_TRANSITIONS.get("strike_loaded_at") if same_ticker else checked_at if KALSHI.get("floor_strike") else None),
       "discovery_duration_ms":ROUND_TRANSITIONS.get("discovery_duration_ms") if same_ticker else duration_ms,
       "market_open_to_discovery_ms":(ROUND_TRANSITIONS.get("market_open_to_discovery_ms") if same_ticker else round(max(0,(checked_at-float(KALSHI.get("open_ts") or checked_at))*1000))),
       "quote_available_at":ROUND_TRANSITIONS.get("quote_available_at") if same_ticker else None,
       "preload_lead_seconds":ROUND_TRANSITIONS.get("preload_lead_seconds") if same_ticker else None,
       "market_activated_at":ROUND_TRANSITIONS.get("market_activated_at") if same_ticker else checked_at,
       "preliminary_signal_at":ROUND_TRANSITIONS.get("preliminary_signal_at") if same_ticker else None,
       "settlement_prediction_at":ROUND_TRANSITIONS.get("settlement_prediction_at") if same_ticker else None})
      KALSHI.pop("feed_warning",None)
      backoff=2.0
      new_remaining=float(KALSHI.get("close_ts") or 0)-checked_at
      next_discovery=checked_at+(12.0 if new_remaining>60 else 2.0)
    else:
     reason=result.get("reason","No active Kalshi contract")
     rate_limited=("429" in str(reason) or "Too Many Requests" in str(reason))
     if discovered_next:
      KALSHI["next_market"]=discovered_next
     if active:
      KALSHI.update({"stale":True,"feed_warning":reason,"discovery_state":"RETRYING MARKET DISCOVERY",
                     "discovery_duration_ms":duration_ms,"discovery_checked_at":checked_at})
     else:
      KALSHI.update({"available":False,"stale":True,"reason":reason,"feed_warning":reason,
                     "contract_quotes":{"available":False,"ticker":KALSHI.get("ticker"),"reason":"No active contract; prior-round quotes invalidated."},
                     "quote_stale":True,"quote_state":"WAITING FOR ACTIVE MARKET",
                     "discovery_state":"WAITING FOR NEXT MARKET","discovery_duration_ms":duration_ms,
                     "discovery_checked_at":checked_at})
     if rate_limited:
      next_discovery=checked_at+backoff
      backoff=min(backoff*2,8.0)
     else:
      backoff=2.0
      next_discovery=checked_at+1.5
   await asyncio.sleep(0.25)


async def kalshi_orderbook_feed():
 global KALSHI
 # Quotes are useful confirmation, but must never block market discovery.
 backoff=2.0
 async with httpx.AsyncClient(timeout=5) as client:
  while True:
   market=KALSHI.copy()
   ticker=market.get("ticker") if market.get("available") else None
   if not ticker:
    await asyncio.sleep(1.0)
    continue
   quotes=await fetch_market_orderbook(client,ticker)
   checked_at=time.time()
   # Do not let a slow response for the prior round overwrite the new round.
   if KALSHI.get("ticker")!=ticker:
    continue
   if quotes.get("available"):
    quotes["ticker"]=ticker
    KALSHI["contract_quotes"]=quotes
    KALSHI["quote_updated"]=quotes.get("updated")
    KALSHI["quote_stale"]=False
    KALSHI["quote_state"]="LIVE"
    if ROUND_TRANSITIONS.get("ticker")==ticker and ROUND_TRANSITIONS.get("quote_available_at") is None:ROUND_TRANSITIONS["quote_available_at"]=checked_at
    backoff=2.0
    remaining=float(KALSHI.get("close_ts") or 0)-checked_at
    await asyncio.sleep(1.5 if 0 < remaining <= 20 else 3.0)
    continue

   yes_bid=_safe_float(KALSHI.get("yes_bid_dollars"))
   yes_ask=_safe_float(KALSHI.get("yes_ask_dollars"))
   no_bid=_safe_float(KALSHI.get("no_bid_dollars"))
   no_ask=_safe_float(KALSHI.get("no_ask_dollars"))
   if yes_ask is None and no_bid is not None:yes_ask=1.0-no_bid
   if no_ask is None and yes_bid is not None:no_ask=1.0-yes_bid
   previous_quotes=KALSHI.get("contract_quotes") or {}
   previous_age=checked_at-float(previous_quotes.get("updated") or 0)
   if not previous_quotes.get("available") or previous_age<0 or previous_age>20:
    try:quote_checked=datetime.fromisoformat(str(KALSHI.get("checked_at") or "").replace("Z","+00:00")).timestamp()
    except (TypeError,ValueError):quote_checked=0.0
    KALSHI["contract_quotes"]={"available":any(v is not None for v in (yes_bid,yes_ask,no_bid,no_ask)),
     "ticker":ticker,"up_bid":yes_bid,"up_ask":yes_ask,"down_bid":no_bid,"down_ask":no_ask,
     "up_spread":(yes_ask-yes_bid) if yes_ask is not None and yes_bid is not None else None,
     "down_spread":(no_ask-no_bid) if no_ask is not None and no_bid is not None else None,
     "up_depth":None,"down_depth":None,"depth_imbalance":None,"updated":quote_checked,
     "source":"Kalshi market-summary quote fallback","reason":quotes.get("reason")}
   current_quote_age=checked_at-float(KALSHI.get("contract_quotes",{}).get("updated") or 0)
   KALSHI["quote_stale"]=(not bool(KALSHI.get("contract_quotes",{}).get("available")) or current_quote_age<0 or current_quote_age>20)
   error=str(quotes.get("reason","Kalshi order book temporarily unavailable"))
   KALSHI["quote_state"]="RETRYING" if ("429" in error or "Too Many Requests" in error) else "SUMMARY FALLBACK"
   if "429" in error or "Too Many Requests" in error:
    await asyncio.sleep(backoff)
    backoff=min(backoff*2,8.0)
   else:
    backoff=2.0
    await asyncio.sleep(2.0)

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
    now=time.time();funding=float(f.json()["lastFundingRate"]);oi=float(o.json()["openInterest"]);px=PRICE.get("binance") if 0<=now-PRICE_TS.get("binance",0)<30 else None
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
 global ROUND_TICKER,ROUND_START_TS,ROUND_CVD,ROUND_BUY,ROUND_SELL,ROUND_PV,ROUND_VOLUME,ROUND_CARRYOVER,EXCH,PREDICTION_MEMORY,PATH_MEMORY,KALSHI_QUOTE_HISTORY,QUOTE_HISTORY_TICKER,LAST_QUOTE_SAMPLE
 aggregate()
 now_ts=time.time()
 close_ts=float(KALSHI.get("close_ts") or 0)
 open_ts=float(KALSHI.get("open_ts") or 0)
 if KALSHI.get("available") and (close_ts<=now_ts or (open_ts and open_ts>now_ts)):
  if close_ts and close_ts<=now_ts and ROUND_TRANSITIONS.get("expiry_ticker")!=KALSHI.get("ticker"):
   ROUND_TRANSITIONS["round_expired_detected_at"]=now_ts
   ROUND_TRANSITIONS["expiry_ticker"]=KALSHI.get("ticker")
  KALSHI["available"]=False
  KALSHI["quote_stale"]=True
  KALSHI["contract_quotes"]={"available":False,"ticker":KALSHI.get("ticker"),"reason":"Previous market expired or has not opened; waiting for the matching active contract."}
  KALSHI["discovery_state"]="WAITING FOR NEXT MARKET"
 if KALSHI.get("available"):
  KALSHI["seconds_remaining"]=max(0,int(close_ts-now_ts))
 active_ticker=KALSHI.get("ticker") if KALSHI.get("available") else None
 active_quotes=KALSHI.get("contract_quotes") or {}
 if active_ticker and active_quotes.get("available") and active_quotes.get("ticker")!=active_ticker:
  KALSHI["contract_quotes"]={"available":False,"ticker":active_ticker,"reason":"Quote ticker does not match the active Kalshi market."}
  KALSHI["quote_stale"]=True
 elif not active_ticker and active_quotes.get("available"):
  KALSHI["contract_quotes"]={"available":False,"ticker":active_quotes.get("ticker"),"reason":"No active Kalshi ticker; previous contract quotes are invalid."}
  KALSHI["quote_stale"]=True
 chart_feed_age=now_ts-float(PRICE_TS.get("coinbase") or 0)
 chart_feed_fresh=0<=chart_feed_age<=20
 frames={k:calculate(list(v)) for k,v in BARS.items()}
 for k,f in frames.items(): f["advanced"]=calculate_advanced(list(BARS[k]))
 tf_seconds={"1m":60,"3m":180,"5m":300,"15m":900,"1h":3600}
 completed_rows={tf:[b for b in list(BARS[tf]) if int(b.get("time",0))+tf_seconds[tf]<=now_ts] for tf in BARS}
 for tf in BARS:
  frames[tf]["rolling"]=analyze_rolling_candles(completed_rows[tf][-15:])
 completed_frames={tf:calculate(rows) for tf,rows in completed_rows.items()}
 for tf,frame in completed_frames.items(): frame["advanced"]=calculate_advanced(completed_rows[tf])
 if not chart_feed_fresh:
  stale_reason=f"Coinbase BTC chart feed stale ({max(0,chart_feed_age):.1f}s since last update); chart evidence withheld from settlement scoring."
  for frame in list(frames.values())+list(completed_frames.values()):
   frame["ready"]=False;frame["stale"]=True;frame["stale_reason"]=stale_reason
 for k,f in frames.items():
  f["structure"]=structure(list(BARS[k]))
  if f.get("ready"):f["structure_score"]=f["structure"]["score"]
 for k,f in completed_frames.items():
  f["structure"]=structure(completed_rows[k])
  if f.get("ready"):f["structure_score"]=f["structure"]["score"]
 cb=PRICE.get("coinbase");bn=PRICE.get("binance")
 if cb and bn and 0<=time.time()-PRICE_TS.get("coinbase",0)<15 and 0<=time.time()-PRICE_TS.get("binance",0)<15:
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
  prior_ticker=ROUND_TICKER
  ROUND_TICKER=ticker
  ROUND_TRANSITIONS.update({"ticker":ticker,"round_started_at":float(KALSHI.get("open_ts") or now_ts),
   "round_expired_detected_at":(ROUND_TRANSITIONS.get("round_expired_detected_at") or now_ts) if prior_ticker else None,
   "preliminary_signal_at":None,"settlement_prediction_at":None})
  ROUND_START_TS=float(KALSHI.get("open_ts") or time.time())
  ROUND_CVD=0.0;ROUND_BUY=0.0;ROUND_SELL=0.0;ROUND_PV=0.0;ROUND_VOLUME=0.0
  for trade in TRADES:
   if trade["time"]>=ROUND_START_TS:
    if trade["side"]=="buy":ROUND_CVD+=trade["size"];ROUND_BUY+=trade["size"]
    else:ROUND_CVD-=trade["size"];ROUND_SELL+=trade["size"]
    ROUND_PV+=trade["price"]*trade["size"];ROUND_VOLUME+=trade["size"]
 spot_flow=spot_pressure.build_state(now_ts,ROUND_START_TS)
 derivatives_flow=derivatives_pressure.build_state(now_ts)
 flow=combined_tug.combine(spot_flow,derivatives_flow)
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
 # The unified spot + derivatives flow is the shared tug-of-war input for
 # settlement, early-direction, path and specialist prediction readers. Coinbase
 # round CVD remains a separately labeled diagnostic and is not double-counted.
 # Capture one consistent live order-book snapshot for every brain in this update.
 book=book_state()
 # Official settlement scoring uses completed candles only. Live/in-progress candles
 # remain available to early-signal and immediate-path readers, not the settlement vote.
 state=build_state(completed_frames,flow,book,EXCH,DERIV,PREVIOUS,completed_frames,completed_rows.get("1m",[])[-3:],KALSHI)
 state["derivatives_pressure"]=derivatives_flow
 state["spot_only_pressure"]=spot_flow
 advanced_evidence=build_advanced_evidence(frames,completed_rows,spot_pressure.TRADES,now_ts)
 state["advanced_evidence"]=advanced_evidence
 # Statistical price context reuses candle data, so it is a modest chart-family blend,
 # not a separate evidence vote. Volatility regime remains contextual only.
 statistical=advanced_evidence.get("statistical_context") or {}
 if statistical.get("available") and statistical.get("score") is not None:
  base_score=float(state.get("technical_directional_score") or 0.0)
  state["technical_directional_score"]=round(.94*base_score+.06*float(statistical["score"]),4)
  state["technical_lean"]="UP" if state["technical_directional_score"]>.10 else "DOWN" if state["technical_directional_score"]<-.10 else "NEUTRAL"
  state["technical_strength"]=round(min(100,50+abs(state["technical_directional_score"])*43))
  state["statistical_chart_blend"]={"base_score":round(base_score,4),"statistical_score":statistical["score"],"weight":.06,"note":"Statistical context is blended inside the shared chart family; not an independent vote."}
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
  status="STALE" if not chart_feed_fresh else "LIVE" if frames[tf].get("ready") else "WARMING" if count else "MISSING"
  reason=None if status=="LIVE" else (f"Need {required} completed candles for full indicator pack; have {count}." if count else HISTORY_STATUS.get("1m",{}).get("reason","Waiting for candle history."))
  timeframe_health[tf]={"status":status,"completed_candles":count,"required_candles":required,"last_candle_age_seconds":round(max(0,now_ts-(int(last.get("time",0))+seconds)),1) if last else None,"feed_age_seconds":round(max(0,chart_feed_age),1),"source":source,"reason":(f"Coinbase chart feed stale ({chart_feed_age:.1f}s)." if not chart_feed_fresh else reason)}
 state["timeframe_health"]=timeframe_health
 # Dedicated condition feed: same completed OHLCV bars used by settlement scoring.
 # Never label insufficient/stale data neutral; expose explicit health and warm-up.
 indicator_conditions={}
 for tf in BARS:
  health=timeframe_health[tf]
  frame=completed_frames[tf]
  advanced=frame.get("advanced") or {}
  condition_status="STALE" if not chart_feed_fresh else "LIVE" if frame.get("ready") and advanced.get("ready") else "WARMING" if completed_rows[tf] else "MISSING"
  indicator_conditions[tf]={
   "status":condition_status,
   "completed_candles":len(completed_rows[tf]),
   "updated_at":now_ts,
   "reason":None if condition_status=="LIVE" else health.get("reason") or advanced.get("reason") or "Waiting for enough completed candles.",
   "rsi":{"value":frame.get("rsi") if condition_status=="LIVE" else None,"state":"OVERBOUGHT" if condition_status=="LIVE" and frame.get("rsi") is not None and frame["rsi"]>=70 else "OVERSOLD" if condition_status=="LIVE" and frame.get("rsi") is not None and frame["rsi"]<=30 else "NEUTRAL" if condition_status=="LIVE" else condition_status},
   "stochastic_rsi":advanced.get("stochastic_rsi") if condition_status=="LIVE" else {"available":False,"state":condition_status},
   "cci":{"value":advanced.get("cci") if condition_status=="LIVE" else None,"state":"OVERBOUGHT" if condition_status=="LIVE" and advanced.get("cci") is not None and advanced["cci"]>=100 else "OVERSOLD" if condition_status=="LIVE" and advanced.get("cci") is not None and advanced["cci"]<=-100 else "NEUTRAL" if condition_status=="LIVE" else condition_status},
   "williams_r":advanced.get("williams_r") if condition_status=="LIVE" else {"value":None,"state":condition_status},
   "macd":advanced.get("macd") if condition_status=="LIVE" else {"momentum":condition_status,"cross":"NONE"},
   "bollinger":advanced.get("bollinger") if condition_status=="LIVE" else {"location":condition_status},
   "adx":{"value":frame.get("adx") if condition_status=="LIVE" else None,"plus_di":frame.get("plus_di") if condition_status=="LIVE" else None,"minus_di":frame.get("minus_di") if condition_status=="LIVE" else None,"trend_strength":frame.get("trend_strength") if condition_status=="LIVE" else condition_status},
   "exhaustion":advanced.get("exhaustion") if condition_status=="LIVE" else {"status":condition_status}
  }
 state["indicator_conditions"]=indicator_conditions
 state["kalshi_market"]=KALSHI.copy()
 now=time.time()
 if cb and 0<=now-PRICE_TS.get("coinbase",0)<15:spot=cb;spot_source="Coinbase";spot_age=now-PRICE_TS["coinbase"]
 elif bn and 0<=now-PRICE_TS.get("binance",0)<15:spot=bn;spot_source="Binance";spot_age=now-PRICE_TS["binance"]
 else:spot=None;spot_source=None;spot_age=None
 auction_intelligence=build_auction_intelligence(spot_pressure.TRADES,completed_rows,spot,now_ts,ROUND_START_TS)
 state["auction_intelligence"]=auction_intelligence
 # Completed-candle chart reading is now a shared chart-family input, not display-only.
 # Keep its influence modest because the technical indicators reuse the same OHLC data.
 price_action=build_price_action_intelligence(completed_rows if chart_feed_fresh else {tf:[] for tf in completed_rows},completed_frames,spot)
 state["price_action_intelligence"]=price_action
 if price_action.get("available"):
  pa_score=max(-1.0,min(1.0,float(price_action.get("continuation_score") or 0.0)))
  base_technical=float(state.get("technical_directional_score") or 0.0)
  state["technical_directional_score"]=round(.88*base_technical+.12*pa_score,4)
  state["technical_lean"]="UP" if state["technical_directional_score"]>.10 else "DOWN" if state["technical_directional_score"]<-.10 else "NEUTRAL"
  state["technical_strength"]=round(min(100,50+abs(state["technical_directional_score"])*43))
  state["chart_reading_integration"]={"available":True,"base_technical_score":round(base_technical,4),
   "price_action_score":round(pa_score,4),"blended_score":state["technical_directional_score"],
   "weights":{"existing_chart_indicators":.88,"completed_candle_reading":.12},
   "note":"Price action is blended into the existing chart family, not counted as an independent vote."}
  # Early signal shares the same chart family; modestly blend rather than double-count.
  momentum_base=float(momentum_intelligence.get("score") or 0.0)
  momentum_intelligence["score"]=round(.82*momentum_base+.18*float(price_action.get("fast_score",pa_score)),3)
  momentum_intelligence["direction"]="UP" if momentum_intelligence["score"]>=.12 else "DOWN" if momentum_intelligence["score"]<=-.12 else "NEUTRAL"
  momentum_intelligence["price_action_context"]=price_action.get("summary")
  momentum_intelligence["note"]=(momentum_intelligence.get("note","")+" Completed-candle structure is blended into the same chart family; not a second vote.")
  state["momentum_intelligence"]=momentum_intelligence
  if price_action.get("reversal_opposition"):
   state["flip_risk"]=max(int(state.get("flip_risk") or 0),int(price_action.get("reversal_risk") or 0))
   state["flip_risk_level"]="HIGH" if state["flip_risk"]>=70 else "ELEVATED" if state["flip_risk"]>=42 else "LOW"
   state["flip_warning"]="COMPLETED-CANDLE STRUCTURE SHOWS OPPOSING REVERSAL EVIDENCE"
 raw_prediction=build_kalshi_prediction(KALSHI,spot,completed_frames,state.get("technical_directional_score",0),state.get("confirmed","WAIT"),completed_rows,flow,price_action=price_action,swing_frames=completed_frames)
 state["raw_kalshi_prediction"]=raw_prediction
 state["kalshi_prediction"]=raw_prediction
 state["swing_levels"]=build_swing_levels(completed_frames if chart_feed_fresh else {},spot,price_action)

 # Track actual Kalshi repricing across fresh order-book snapshots. Stale quotes
 # and extremely wide spreads are excluded from rapid-repricing alerts.
 quote_momentum={"available":False,"alert":False,"reason":"Waiting for fresh Kalshi quote history."}
 quotes=KALSHI.get("contract_quotes") or {}
 quote_updated=float(quotes.get("updated") or 0)
 quote_age=time.time()-quote_updated if quote_updated else 9999.0
 if quote_age<0:quote_age=9999.0
 if quotes.get("available") and quotes.get("ticker")==ticker and not KALSHI.get("quote_stale") and quote_age<=20:
  q_up_bid=_safe_float(quotes.get("up_bid"));q_up_ask=_safe_float(quotes.get("up_ask"))
  q_down_bid=_safe_float(quotes.get("down_bid"));q_down_ask=_safe_float(quotes.get("down_ask"))
  q_up=(q_up_bid+q_up_ask)/2 if q_up_bid is not None and q_up_ask is not None else q_up_ask
  q_down=(q_down_bid+q_down_ask)/2 if q_down_bid is not None and q_down_ask is not None else q_down_ask
  q_up_spread=(q_up_ask-q_up_bid) if q_up_ask is not None and q_up_bid is not None else None
  q_down_spread=(q_down_ask-q_down_bid) if q_down_ask is not None and q_down_bid is not None else None
  paired_quotes_reliable=(q_up is not None and q_down is not None
   and 0<=q_up<=1 and 0<=q_down<=1
   and (q_up_spread is None or 0<=q_up_spread<=0.30)
   and (q_down_spread is None or 0<=q_down_spread<=0.30))
  if paired_quotes_reliable:
   quote_momentum={"available":True,"alert":False,"price_available":True,
    "price_score":max(-1.0,min(1.0,(q_up-q_down)*1.5)),
    "up_mid":round(q_up,4),"down_mid":round(q_down,4),"quote_age_seconds":round(quote_age,1),
    "reason":"Fresh paired Kalshi contract prices are included as a market-consensus input."}
 if ticker and ticker!=QUOTE_HISTORY_TICKER:
  QUOTE_HISTORY_TICKER=ticker;KALSHI_QUOTE_HISTORY.clear();LAST_QUOTE_SAMPLE=0.0
 if quotes.get("available") and quotes.get("ticker")==ticker and not KALSHI.get("quote_stale") and quote_age<=20 and quote_updated>LAST_QUOTE_SAMPLE:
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
   alert=bool(change is not None and abs(change)>=0.20 and (chosen_spread is None or 0<=chosen_spread<=0.30))
   quote_momentum={"available":True,"alert":alert,"side":side if alert else None,
    "up_change_cents":round(up_change*100,1) if up_change is not None else None,
    "down_change_cents":round(down_change*100,1) if down_change is not None else None,
    "window_seconds":round(quote_updated-prior["updated"],1),"quote_age_seconds":round(quote_age,1),
    "up_mid":round(up_mid,4) if up_mid is not None else None,"down_mid":round(down_mid,4) if down_mid is not None else None,
    "price_available":bool(up_mid is not None and down_mid is not None and 0<=up_mid<=1 and 0<=down_mid<=1 and (spread_up is None or 0<=spread_up<=0.30) and (spread_down is None or 0<=spread_down<=0.30)),
    "price_score":max(-1.0,min(1.0,(up_mid-down_mid)*1.5)) if up_mid is not None and down_mid is not None and 0<=up_mid<=1 and 0<=down_mid<=1 and (spread_up is None or 0<=spread_up<=0.30) and (spread_down is None or 0<=spread_down<=0.30) else None,
    "reason":"Fresh Kalshi midpoint moved at least 20¢ within 8–25 seconds." if alert else "Fresh quotes have not crossed the rapid-repricing threshold."}
 path_intelligence=build_path_intelligence(
  frames,completed_rows,price_action,flow,KALSHI,spot,
  KALSHI.get("seconds_remaining"),advanced_evidence,raw_prediction,book)
 state["path_intelligence"]=path_intelligence
 path_flow=dict(flow)
 if path_intelligence.get("flow_interpretation",{}).get("available"):
  path_flow["path_adjusted_score"]=path_intelligence["flow_interpretation"].get("adjusted_score")
  path_flow["path_absorption"]=path_intelligence["flow_interpretation"].get("absorption")
  path_flow["path_price_confirmed"]=path_intelligence["flow_interpretation"].get("price_confirmed")
  path_flow["path_flow_interpretation_applied"]=True
 state["market_path_forecast"]=build_market_path_forecast(
  frames,completed_frames,completed_rows.get("1m",[])[-15:],
  list(BARS["1m"])[-1] if BARS["1m"] else None,KALSHI,spot,
  raw_prediction,quote_momentum,PATH_MEMORY,path_flow)
 # Let completed structure inform path scenarios within the same chart family.
 if price_action.get("available") and state["market_path_forecast"].get("available"):
  path=state["market_path_forecast"]
  base_path=float(path.get("technical_score") or 0.0)
  pa_score=float(price_action.get("continuation_score") or 0.0)
  path["technical_score"]=round(.88*base_path+.12*pa_score,4)
  path["price_action_context"]=price_action.get("summary")
  path["price_obstacle_context"]=price_action.get("obstacle_context")
  path["price_action_score"]=round(pa_score,3)
  path["price_action_weight"]=.12
  path["direction"]="UP" if path["technical_score"]>.10 else "DOWN" if path["technical_score"]<-.10 else "SIDEWAYS"
  path["path_intelligence"]=path_intelligence
  # The path reader applies a small obstacle-aware adjustment inside the same chart family.
  friction_delta=float(path_intelligence.get("obstacle_adjusted_path_score") or 0.0)-float(path_intelligence.get("technical_path_score") or 0.0)
  path["technical_score"]=round(max(-1.0,min(1.0,float(path.get("technical_score") or 0.0)+friction_delta*.25)),4)
  path["direction"]="UP" if path["technical_score"]>.10 else "DOWN" if path["technical_score"]<-.10 else "SIDEWAYS"
  path["path_status"]=path_intelligence.get("status")
  path["next_destination"]=path_intelligence.get("next_destination")
  path["invalidation_level"]=path_intelligence.get("invalidation_level")
  path["strike_reachability"]=path_intelligence.get("strike_reachability")
 PATH_MEMORY=state["market_path_forecast"].get("path_memory",PATH_MEMORY)
 state["market_scenarios"]=build_market_scenarios(frames,state["market_path_forecast"],state["swing_levels"],spot,KALSHI,flow)
 # Compute the independent strike lens before finalizing settlement direction.
 state["strike_technical_lean"]=build_strike_technical_lean(KALSHI,spot,raw_prediction,flow,book)
 state["strike_technical_lean"]["price_action_context"]={
  "summary":price_action.get("summary"),"nearest_fvg":price_action.get("nearest_fvg"),
  "resistance":price_action.get("resistance"),"support":price_action.get("support"),
  "note":"Location context only; already blended into the shared chart family, not another strike vote."}
 micro_timeframes=build_micro_timeframe_intelligence(now_ts)
 state["micro_timeframe_intelligence"]=micro_timeframes
 state["micro_candles"]={tf:list(bars)[-120:] for tf,bars in MICRO_BARS.items()}
 state["early_directional_signal"]=build_early_directional_signal(
  frames,completed_frames,flow,book,KALSHI,spot,
  state["strike_technical_lean"],quote_momentum,momentum_intelligence)
 state["early_directional_signal"]["micro_timeframe_context"]=micro_timeframes
 state["entry_timing_intelligence"]=build_entry_timing_intelligence(
  state["early_directional_signal"],micro_timeframes,path_intelligence,quote_momentum)
 if state["early_directional_signal"].get("available") and state["early_directional_signal"].get("preliminary") and ROUND_TRANSITIONS.get("preliminary_signal_at") is None:ROUND_TRANSITIONS["preliminary_signal_at"]=time.time()
 if KALSHI.get("available") and ROUND_TRANSITIONS.get("settlement_prediction_at") is None:ROUND_TRANSITIONS["settlement_prediction_at"]=time.time()
 state["early_directional_signal"]["micro_timeframe_policy"]="15s is an early warning; 30s checks persistence. Micro charts do not add settlement votes or override the 1m primary chart."
 # Reassess the raw settlement view using the live path and independent participation/quote confirmation.
 state["kalshi_prediction"],PREDICTION_MEMORY=stabilize_prediction(
  raw_prediction,KALSHI.get("ticker"),PREDICTION_MEMORY,time.time(),
  state["market_path_forecast"],state["strike_technical_lean"],flow,book,
  quote_momentum,state["swing_levels"])
 # Recompute target-side reachability after the stabilizer has selected the displayed settlement side.
 path_intelligence=build_path_intelligence(
  frames,completed_rows,price_action,flow,KALSHI,spot,
  KALSHI.get("seconds_remaining"),advanced_evidence,state["kalshi_prediction"],book)
 state["path_intelligence"]=path_intelligence
 state["market_path_forecast"]["path_intelligence"]=path_intelligence
 state["market_path_forecast"]["strike_reachability"]=path_intelligence.get("strike_reachability")
 final_settlement=state["kalshi_prediction"].get("side","WAIT")
 final_path=state["market_path_forecast"].get("direction","SIDEWAYS")
 path_conflicts=[x for x in path_intelligence.get("conflicts",[]) if x!="SETTLEMENT VS IMMEDIATE CHART PATH"]
 if final_settlement in ("ABOVE","BELOW") and final_path in ("UP","DOWN") and (("UP" if final_settlement=="ABOVE" else "DOWN")!=final_path):
  path_conflicts.append("SETTLEMENT VS IMMEDIATE CHART PATH")
 path_intelligence["conflicts"]=path_conflicts
 path_intelligence["conflict_status"]="CONFLICTS PRESENT" if path_conflicts else "NO MAJOR CROSS-FAMILY CONFLICT"
 path_intelligence["decision_separation"]={
  "settlement":final_settlement,
  "immediate_path":state["market_path_forecast"].get("direction","SIDEWAYS"),
  "entry_timing":(state.get("entry_timing_intelligence") or {}).get("status",state["early_directional_signal"].get("direction","NEUTRAL")),
  "entry_direction":state["early_directional_signal"].get("direction","NEUTRAL"),
  "note":"Settlement, immediate path and entry timing are separate decisions; disagreement is surfaced, not silently merged."}
 state["early_directional_signal"]["path_context"]={
  "status":path_intelligence.get("status"),"obstacle":path_intelligence.get("obstacle"),
  "flow":path_intelligence.get("flow_interpretation"),"reachability":path_intelligence.get("strike_reachability"),
  "note":"Entry timing is a short-horizon read; it does not replace the settlement call."}
 state["kalshi_prediction"]["path_intelligence"]={
  "status":path_intelligence.get("status"),"obstacle":path_intelligence.get("obstacle"),
  "next_destination":path_intelligence.get("next_destination"),
  "invalidation_level":path_intelligence.get("invalidation_level"),
  "strike_reachability":path_intelligence.get("strike_reachability"),
  "conflicts":path_intelligence.get("conflicts")}
 state["kalshi_prediction"]["price_action_reading"]={
  "direction":price_action.get("direction"),"score":price_action.get("continuation_score"),
  "reversal_risk":price_action.get("reversal_risk"),"nearest_fvg":price_action.get("nearest_fvg"),
  "obstacle_context":price_action.get("obstacle_context"),
  "nearest_resistance":price_action.get("resistance"),"nearest_support":price_action.get("support"),
  "structure_events":price_action.get("structure_events"),
  "note":"Completed-candle structure contributes modestly through the shared chart family; this is not a calibrated probability."}
 if price_action.get("reversal_opposition") and price_action.get("available"):
  state["kalshi_prediction"]["reversal_watch"]=True
  state["kalshi_prediction"]["reversal_warning"]="COMPLETED-CANDLE PRICE ACTION SHOWS OPPOSING STRUCTURE"
 state["prediction_conviction"]=build_prediction_conviction(
  state["kalshi_prediction"],state["early_directional_signal"],state["market_path_forecast"],
  flow,frames,state["strike_technical_lean"],book,quote_momentum,momentum_intelligence)
 # Context and reversal diagnostics are descriptive only; they do not alter model weights.
 state["signal_intelligence"]=build_signal_intelligence(state,frames,flow,book,quote_momentum)
 # Cross-model review runs after all primary forecasts are finalized. It explains
 # agreement and conflict but does not overwrite a model's independent prediction.
 state["cross_intelligence"]=build_cross_intelligence(state,frames,flow,KALSHI,book)
 cross=state["cross_intelligence"]
 # Final specialist review: chart brains are grouped together, while strike,
 # spot microstructure and Kalshi pricing are reconciled as separate lenses.
 state["brain_consensus"]=coordinate_brains(state,flow,book,KALSHI,spot,advanced_evidence,auction_intelligence)
 coordination=state["brain_consensus"]
 state["kalshi_prediction"]["brain_coordination"]=coordination
 if coordination.get("available"):
  base_confidence=int(state["kalshi_prediction"].get("confidence_index",state["kalshi_prediction"].get("strength",50)) or 50)
  state["kalshi_prediction"]["coordinated_confidence_index"]=max(0,min(100,base_confidence+int(coordination.get("confidence_adjustment",0))))
  state["kalshi_prediction"]["reversal_watch"]=bool(state["kalshi_prediction"].get("reversal_watch") or coordination.get("reversal_watch"))
  if coordination.get("reversal_watch"):
   state["kalshi_prediction"]["reversal_warning"]="SPECIALIST BRAINS DISAGREE — REVERSAL WATCH"
 state["kalshi_prediction"]["cross_check"]=cross.get("checks",{}).get("settlement",{})
 state["strike_technical_lean"]["cross_check"]=cross.get("checks",{}).get("strike",{})
 state["early_directional_signal"]["cross_check"]=cross.get("checks",{}).get("entry",{})
 # Build contract-quality and target-touch views after specialist coordination
 # has updated final settlement confidence and reversal warning.
 state["entry_opportunities"]={}
 for opportunity_side in ("ABOVE","BELOW"):
  side_prediction=dict(state["kalshi_prediction"])
  if side_prediction.get("available"):
   side_prediction["side"]=opportunity_side
   state["entry_opportunities"]["UP" if opportunity_side=="ABOVE" else "DOWN"]=build_entry_opportunity(KALSHI,side_prediction,spot)
 state["entry_opportunity"]=build_entry_opportunity(KALSHI,state["kalshi_prediction"],spot)
 state["opportunity_intelligence"]={
  "available":bool(KALSHI.get("available") and KALSHI.get("contract_quotes",{}).get("available")),
  "ticker":KALSHI.get("ticker"),"seconds_remaining":KALSHI.get("seconds_remaining"),
  "sides":state["entry_opportunities"],
  "note":"UP and DOWN target-touch probabilities and time estimates are separate provisional model estimates."
 }
 state["kalshi_contract_quotes"]=KALSHI.get("contract_quotes")
 state["candles"]={k:list(v)[-180:] for k,v in BARS.items()}
 state["chart_indicators"]={}
 from .indicators import rsi as calc_rsi
 for tf,bars in BARS.items():
  closes=[float(x["close"]) for x in bars]
  e12,e26=ema(closes,12),ema(closes,26)
  macd_line=[a-b for a,b in zip(e12,e26)]
  macd_signal=ema(macd_line,9)
  rsi_start=max(0,len(closes)-48)
  rsi_values=[calc_rsi(closes[max(0,i-61):i+1]) if i>=14 else None for i in range(rsi_start,len(closes))]
  state["chart_indicators"][tf]={"ema9":ema(closes,9)[-48:],"ema21":ema(closes,21)[-48:],"ema50":ema(closes,50)[-48:],"rsi14":rsi_values,"macd":macd_line[-48:],"macd_signal":macd_signal[-48:],"macd_histogram":[a-b for a,b in zip(macd_line[-48:],macd_signal[-48:])] }
 state["round_transition_diagnostics"]={**ROUND_TRANSITIONS,"active_ticker":KALSHI.get("ticker"),"next_ticker":(KALSHI.get("next_market") or {}).get("ticker"),"next_open_ts":(KALSHI.get("next_market") or {}).get("open_ts"),"next_preloaded_at":KALSHI.get("next_market_discovered_at"),"next_discovery_duration_ms":KALSHI.get("next_market_discovery_duration_ms"),"preload_lead_seconds":ROUND_TRANSITIONS.get("preload_lead_seconds"),"market_activated_at":ROUND_TRANSITIONS.get("market_activated_at"),"discovery_state":KALSHI.get("discovery_state"),"quote_state":KALSHI.get("quote_state")}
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
  asyncio.create_task(spot_pressure.bitstamp_spot()),asyncio.create_task(spot_pressure.gemini_spot()),
  asyncio.create_task(spot_pressure.gateio_spot()),asyncio.create_task(spot_pressure.bitfinex_spot()),
  asyncio.create_task(spot_pressure.bitget_spot()),asyncio.create_task(spot_pressure.mexc_spot()),
  asyncio.create_task(spot_pressure.poloniex_spot()),asyncio.create_task(spot_pressure.bitmart_spot()),asyncio.create_task(spot_pressure.kucoin_spot()),asyncio.create_task(spot_pressure.htx_spot()),
  asyncio.create_task(derivatives_pressure.binance_futures()),asyncio.create_task(derivatives_pressure.bitmex()),
  asyncio.create_task(derivatives_pressure.deribit()),asyncio.create_task(derivatives_pressure.dydx()),
  asyncio.create_task(derivatives_pressure.hyperliquid()),asyncio.create_task(derivatives_pressure.bitunix()),
  asyncio.create_task(derivatives_pressure.whitebit()),asyncio.create_task(derivatives_pressure.binance_liquidations()),asyncio.create_task(derivatives()),asyncio.create_task(kalshi_discovery_feed()),asyncio.create_task(kalshi_orderbook_feed())]
 yield
 for t in TASKS:t.cancel()
 await asyncio.gather(*TASKS,return_exceptions=True)

app=FastAPI(title="BTC Intelligence Pro Python Engine",version="0.1.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv("CORS_ORIGINS","*").split(","),allow_methods=["*"],allow_headers=["*"])
@app.get("/health")
async def health():
 now=time.time()
 coinbase_age=now-float(PRICE_TS.get("coinbase") or 0)
 binance_age=now-float(PRICE_TS.get("binance") or 0)
 quote=KALSHI.get("contract_quotes") or {}
 quote_age=now-float(quote.get("updated") or 0) if quote.get("updated") else None
 active=bool(KALSHI.get("available") and float(KALSHI.get("close_ts") or 0)>now)
 return {"ok":True,"service":"btc-intelligence-python",
  "readiness":"READY" if 0<=coinbase_age<=20 and active else "DEGRADED",
  "feeds":{"coinbase":{"age_seconds":round(max(0,coinbase_age),1),"status":"LIVE" if 0<=coinbase_age<=20 else "STALE"},
           "binance":{"age_seconds":round(max(0,binance_age),1),"status":"LIVE" if 0<=binance_age<=20 else "STALE"},
           "spot_venues":{name:{"status":item.get("status"),"age_seconds":round(now-float(item.get("last_trade")),1) if item.get("last_trade") else None}
                          for name,item in spot_pressure.STATUS.items()},
  "perpetual_venues":{name:{"status":item.get("status"),"age_seconds":round(now-float(item.get("last_trade")),1) if item.get("last_trade") else None}
                          for name,item in derivatives_pressure.STATUS.items()},
  "liquidations":dict(derivatives_pressure.LIQUIDATION_STATUS)},
  "market":{"ticker":KALSHI.get("ticker"),"active":active,"quote_ticker":quote.get("ticker"),
            "quote_age_seconds":round(max(0,quote_age),1) if quote_age is not None else None,
            "quote_status":"LIVE" if active and quote.get("available") and quote.get("ticker")==KALSHI.get("ticker") and quote_age is not None and 0<=quote_age<=20 else "STALE / UNAVAILABLE"},
  "coinbase_trade_gap_recent":bool(COINBASE_TRADE_GAP and COINBASE_GAP_AT and now-COINBASE_GAP_AT<=900)}
@app.get("/api/state")
async def get_cached_snapshot():
 global SNAPSHOT_CACHE,SNAPSHOT_CACHE_AT
 now=time.monotonic()
 if SNAPSHOT_CACHE is not None and now-SNAPSHOT_CACHE_AT<0.85:
  return SNAPSHOT_CACHE
 async with SNAPSHOT_LOCK:
  now=time.monotonic()
  if SNAPSHOT_CACHE is not None and now-SNAPSHOT_CACHE_AT<0.85:
   return SNAPSHOT_CACHE
  SNAPSHOT_CACHE=await asyncio.to_thread(snapshot)
  SNAPSHOT_CACHE_AT=time.monotonic()
  return SNAPSHOT_CACHE

async def get_state():
 global PREVIOUS
 s=await get_cached_snapshot();PREVIOUS={"lean":s["lean"],"strength":s["strength"]};return s
@app.websocket("/ws")
async def stream(ws:WebSocket):
 global PREVIOUS
 await ws.accept()
 try:
  while True:
   s=await get_cached_snapshot();PREVIOUS={"lean":s["lean"],"strength":s["strength"]}
   await ws.send_json(s);await asyncio.sleep(1)
 except (WebSocketDisconnect,RuntimeError):pass
