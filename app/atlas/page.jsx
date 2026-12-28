"use client";
import {useCallback,useEffect,useRef,useState} from "react";
const ENGINE_URL=process.env.NEXT_PUBLIC_ENGINE_URL||"";
const money=n=>Number.isFinite(Number(n))&&Number(n)!==0?(Number(n)<0?"−":"")+"$"+Math.abs(Number(n)).toLocaleString("en-US",{maximumFractionDigits:2}):"—";
const pct=n=>Number.isFinite(Number(n))?Number(n).toFixed(1)+"%":"—";
const val=(n,d=1)=>n==null||!Number.isFinite(Number(n))?"—":Number(n).toFixed(d);
function Candles({bars=[],indicators={},strike=null,support=null,resistance=null,supportZone=null,resistanceZone=null}){
 const data=bars.slice(-48).map((b,i)=>({b,i,o:Number(b.open),c:Number(b.close),h:Number(b.high),l:Number(b.low)})).filter(x=>[x.o,x.c,x.h,x.l].every(Number.isFinite));
 if(!data.length)return <div className="chart-empty">Waiting for OHLC candle data from the engine…</div>;
 const levels=[strike,support,resistance,supportZone?.low,supportZone?.high,resistanceZone?.low,resistanceZone?.high].filter(v=>v!=null&&Number.isFinite(Number(v))).map(Number);
 const lo=Math.min(...data.map(x=>x.l),...levels),hi=Math.max(...data.map(x=>x.h),...levels),span=hi-lo||1,y=v=>184-((v-lo)/span)*158,step=760/data.length,w=Math.max(3,Math.min(11,step*.64));
 const line=values=>Array.isArray(values)&&values.length?values.slice(-data.length).map((v,i)=>v==null?null:(20+i*step+step/2)+","+(y(Number(v)))).filter(Boolean).join(" "):"";
 const level=(value,label,cls)=>value!=null&&Number.isFinite(Number(value))?<g className={cls}><line x1="10" x2="790" y1={y(Number(value))} y2={y(Number(value))}/><text x="786" y={y(Number(value))-4} textAnchor="end">{label} {Number(value).toLocaleString("en-US",{maximumFractionDigits:0})}</text></g>:null; const zone=(z,cls)=>z?.low!=null&&z?.high!=null?<rect className={cls} fill={cls.includes("resistance")?"rgba(255,105,105,.12)":"rgba(90,210,170,.12)"} x="10" y={y(Number(z.high))} width="780" height={Math.max(2,y(Number(z.low))-y(Number(z.high)))} rx="2"/>:null;
 return <svg className="atlas-chart" viewBox="0 0 800 200" role="img" aria-label="BTC OHLC candlestick chart with EMA, strike and key levels">
  {[30,70,110,150,190].map(n=><line key={n} x1="10" x2="790" y1={n} y2={n} className="chart-grid"/>)}
  {zone(resistanceZone,"chart-resistance-zone")}{zone(supportZone,"chart-support-zone")}{level(strike,"STRIKE","chart-strike")}{level(support,"SUPPORT","chart-support")}{level(resistance,"RESISTANCE","chart-resistance")}
  {line(indicators.ema50)&&<polyline points={line(indicators.ema50)} className="chart-ema50"/>}{line(indicators.ema21)&&<polyline points={line(indicators.ema21)} className="chart-ema21"/>}{line(indicators.ema9)&&<polyline points={line(indicators.ema9)} className="chart-ema9"/>}
  {data.map(({b,i,o,c,h,l})=>{const x=20+i*step+step/2,up=c>=o,top=Math.min(y(o),y(c)),height=Math.max(2,Math.abs(y(o)-y(c)));return <g key={b.timestamp??b.time??i} className={up?"candle-up":"candle-down"}><line x1={x} x2={x} y1={y(h)} y2={y(l)} stroke="currentColor" strokeWidth="1.5"/><rect x={x-w/2} y={top} width={w} height={height} rx=".8" fill="currentColor"/></g>})}
 </svg>;
}
function Risk({title,score,status,warning,kind="risk"}){const n=score==null?null:Math.max(0,Math.min(100,Number(score)));return <div className="risk-card"><div className="risk-head"><span>{title}</span><b className={n==null?"muted":n>=65?"negative":n>=35?"gold":"positive"}>{n==null?"NOT AVAILABLE":n+"/100"}</b></div><div className="risk-track"><i className={n==null?"":n>=65?"hot":n>=35?"warm":""} style={{width:(n??0)+"%"}}/></div><div className="risk-foot"><b>{status||"WAITING"}</b><span>{warning||"No separate risk reading supplied by engine."}</span></div></div>}
function EvidenceAudit({title,items=[],side="WAIT",empty="No evidence has been supplied yet."}){
 const target=side==="ABOVE"?1:side==="BELOW"?-1:0;
 const rows=(items||[]).filter(Boolean).map((item,i)=>({...item,_key:item.name||item.source||i,_score:item.score==null||!Number.isFinite(Number(item.score))?null:Number(item.score)}));
 const bucket=row=>row._score==null?"unavailable":target===0||Math.abs(row._score)<.08?"neutral":row._score*target>0?"support":"conflict";
 const groups=[["SUPPORTING EVIDENCE","support","positive"],["CONFLICTING EVIDENCE","conflict","negative"],["NEUTRAL / CONTEXT","neutral","gold"],["UNAVAILABLE / WARMING","unavailable","muted"]];
 return <div className="evidence-audit"><div className="evidence-title">{title} · {rows.length} FACTORS REVIEWED</div><div className="evidence-audit-grid">{groups.map(([label,key,cls])=>{const matches=rows.filter(row=>bucket(row)===key);return <section className="evidence-audit-group" key={key}><div className={"evidence-audit-heading "+cls}>{label}<b>{matches.length}</b></div>{matches.length?matches.map((row,i)=><div className="decision-evidence" key={row._key+"-"+i}><b>{row.name||row.source||"Evidence factor"}</b><span>{row.detail||row.reason||row.note||"No additional detail supplied."}</span><em>{row._score==null?(row.status||"Not available"):"Score "+(row._score>0?"+":"")+row._score.toFixed(3)+(row.weight!=null?" · "+Math.round(Number(row.weight)*100)+"% weight":"")+(row.source&&row.source!=="MULTI-TF INDICATORS"?" · "+row.source:"")}</em></div>):<div className="evidence-audit-empty">No {key==="support"?"supporting":key==="conflict"?"conflicting":key==="neutral"?"neutral":"unavailable"} factors in this group right now.</div>}</section>})}</div></div>;
}
export default function AtlasPage(){
 const [state,setState]=useState(null),[status,setStatus]=useState("CONNECTING"),[tf,setTf]=useState("1m"),[error,setError]=useState("");
 const socket=useRef(null),retry=useRef(null),delay=useRef(1000),disposed=useRef(false);
 const apply=useCallback(data=>{if(data&&typeof data==="object"&&data.frames)setState(data)},[]);
 const connect=useCallback(()=>{if(!ENGINE_URL){setStatus("ENGINE URL MISSING");return;}const base=ENGINE_URL.replace(/\/+$/,"");fetch(base+"/api/state",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("Engine state "+r.status);return r.json()}).then(apply).catch(e=>setError(String(e.message||e)));fetch(base+"/health",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("Engine health "+r.status);const ws=new WebSocket(base.replace(/^https:/,"wss:").replace(/^http:/,"ws:")+"/ws");socket.current=ws;ws.onopen=()=>{delay.current=1000;setStatus("LIVE");setError("")};ws.onmessage=e=>{try{apply(JSON.parse(e.data))}catch{setError("Unreadable engine update")}};ws.onerror=()=>setStatus("RECONNECTING");ws.onclose=()=>{if(disposed.current)return;setStatus("RECONNECTING");retry.current=setTimeout(connect,delay.current);delay.current=Math.min(30000,delay.current*2)}}).catch(e=>{setStatus("OFFLINE");setError(String(e.message||e));retry.current=setTimeout(connect,delay.current);delay.current=Math.min(30000,delay.current*2)})},[apply]);
 useEffect(()=>{disposed.current=false;connect();return()=>{disposed.current=true;clearTimeout(retry.current);socket.current?.close()}},[connect]);
 const frames=state?.frames||{},frame=frames[tf]||{},bars=state?.candles?.[tf]||[],micro=state?.micro_timeframe_intelligence||{},microCandles=state?.micro_candles||{},market=state?.kalshi_market||{},pred=state?.kalshi_prediction||{},strikeLean=state?.strike_technical_lean||{},flow=state?.spot_pressure||state?.flow||{},groups=flow.groups||{};
 const transition=state?.round_transition_diagnostics||{},timeframeHealth=state?.timeframe_health||{};
 const rawPrice=Number(state?.price),price=Number.isFinite(rawPrice)&&rawPrice>0?rawPrice:null,strike=Number(market.floor_strike)||0,dist=price!=null&&strike>0?price-strike:null,secs=Math.max(0,Number(market.seconds_remaining)||0);
 const side=pred.available?pred.side:"WAIT",confirmed=pred.confirmed_side||"WAIT",confidence=pred.coordinated_confidence_index??pred.confidence_index??pred.strength??null,settlementRisk=pred.opposing_pressure==null?null:Math.round(Number(pred.opposing_pressure)*100),settlementStatus=pred.stability_status||"WAITING";
 const overallRisk=state?.flip_risk==null?null:Math.round(Number(state.flip_risk)),overallRiskStatus=state?.flip_risk_level||"WAITING";
 const strikeRisk=state?.strike_flip_risk??state?.strike_reversal_risk??strikeLean.reversal_risk??strikeLean.opposing_pressure??null;
 const strikeRiskStatus=state?.strike_flip_risk_level||strikeLean.reversal_status||"WAITING";
 const perp=state?.derivatives_pressure||{},perpOne=perp.windows?.["1m"]||{},liqs=perp.liquidations||{},spotOne=state?.spot_only_pressure?.windows?.["1m"]||{},combinedBuy=Number(flow.windows?.["1m"]?.buy_usd||0),combinedSell=Number(flow.windows?.["1m"]?.sell_usd||0),combinedTotal=combinedBuy+combinedSell,combinedTrades=[...(flow.recent_trades||[]).map(t=>({...t,market_type:"SPOT"})),...(perp.recent_trades||[])].sort((a,b)=>Number(b.timestamp)-Number(a.timestamp)).slice(0,60);
 const buy=Number(flow.buy_percent),sell=Number(flow.sell_percent),liveGroups=[{key:"immediate",name:"IMMEDIATE",range:"15s · 30s · 1m",windows:["15s","30s","1m"]},{key:"short_term",name:"SHORT TERM",range:"3m · 5m",windows:["3m","5m"]},{key:"round",name:"LONGER-TERM",range:"10m · 15m",windows:["10m","15m"]}];
 const large=flow.large_trades||{},ind=frame;
 const path=state?.market_path_forecast||{},priceAction=state?.price_action_intelligence||{},scenarios=state?.market_scenarios||{};
 const pathIntel=state?.path_intelligence||{},reach=pathIntel.strike_reachability||{},flowRead=pathIntel.flow_interpretation||{};
 const timing=state?.entry_timing_intelligence||{};
 const momentum=state?.momentum_intelligence||{},early=state?.early_directional_signal||{},opportunity=state?.entry_opportunity||{},conviction=state?.prediction_conviction||{},cross=state?.cross_intelligence||{},consensus=state?.brain_consensus||{},strikeContext=consensus.strike_settlement_context||{};
 const settlementEvidence=Array.isArray(pred.evidence)?pred.evidence:Array.isArray(pred.confidence_breakdown)?pred.confidence_breakdown:[];
 const strikeEvidence=Array.isArray(strikeLean.evidence)?strikeLean.evidence:Array.isArray(strikeLean.components)?strikeLean.components:[];
 const tech=frames["15m"]||{},techReady=Boolean(tech.ready),structure=typeof tech.structure==="object"?tech.structure.label:tech.structure,techAdvanced=tech.advanced||{};
 const vwapGap=tech.close!=null&&tech.vwap!=null?Number(tech.close)-Number(tech.vwap):null;
 const evidence=Array.isArray(state?.supporting_evidence)?state.supporting_evidence.slice().sort((a,b)=>Math.abs(Number(b.score)||0)-Math.abs(Number(a.score)||0)):[];
 const signalIntel=state?.signal_intelligence||{},reversalIntel=signalIntel.reversal_pressure||{},calibration=signalIntel.calibration||{};
 const indicatorConditions=state?.indicator_conditions||{};
 return <main className="atlas-shell">
  <header className="atlas-header"><a className="atlas-brand" href="#top"><span className="atlas-mark">A</span><span>ATLAS<small>BTC INTELLIGENCE TERMINAL</small></span></a><div className="atlas-live"><i className={status==="LIVE"?"is-live":""}/>{status}<span>·</span>KXBTC15M</div></header>
  <nav className="atlas-nav"><a href="#price-map">PRICE MAP</a><a href="#settlement">SETTLEMENT</a><a href="#cross-intel">CROSS INTEL</a><a href="#entry">ENTRY INTEL</a><a href="#tug">BTC TUG OF WAR</a><a href="#technical">TECHNICAL LEAN</a><a href="#scenarios">SCENARIOS</a><a href="#evidence">EVIDENCE</a><a href="#timeframes">TIMEFRAMES</a></nav>
  <div className="atlas-content" id="top">{error&&<div className="atlas-error">{error}</div>}
   <section className="snapshot" id="price-map">
    <div className="snapshot-price"><div className="eyebrow">BITCOIN / USD · LIVE SPOT</div><strong>{money(price)}</strong><small>LIVE ENGINE PRICE</small></div>
    <div className="snapshot-stat"><small>ACTIVE KALSHI STRIKE</small><b>{money(strike)}</b><em className={dist==null?"muted":dist>=0?"positive":"negative"}>{dist==null?"Awaiting live spot / strike":(dist>=0?"+":"")+money(dist)}</em></div>
    <div className="snapshot-stat"><small>ROUND CLOCK</small><b>{String(Math.floor(secs/60)).padStart(2,"0")}:{String(secs%60).padStart(2,"0")}</b><em>{market.ticker||"KXBTC15M"}</em></div>
    <div className="snapshot-stat"><small>OVERALL MARKET LEAN</small><b className={(state?.lean==="UP"||state?.lean==="BULLISH")?"positive":(state?.lean==="DOWN"||state?.lean==="BEARISH")?"negative":""}>{state?.lean||"NEUTRAL"}</b><em>Blended strength {state?.strength??"—"}/100</em></div>
   </section>
   <section className="panel atlas-intel-panel" id="auction-map">
    <div className="panel-head"><div><div className="eyebrow">ROUND AUCTION · LIVE VOLUME PROFILE</div><h2>15-minute BTC auction map</h2><p className="section-hint">Where BTC is trading this round, where value is building, and whether price is being accepted beyond it.</p></div><span className="intel-tag">{state?.auction_intelligence?.data_quality||"WARMING"} · {state?.auction_intelligence?.status||"PROFILE WARMING"}</span></div>
    <div className="atlas-metric-grid">
     <div><small>ACTIVE ROUND AUCTION</small><b>{state?.auction_intelligence?.status||"PROFILE WARMING"}</b><span>{state?.auction_intelligence?.round?.location||"Waiting for enough fresh spot executions"} · {state?.auction_intelligence?.round_trade_count??0} prints across {state?.auction_intelligence?.round_venue_count??0} venues</span></div>
     <div><small>ROUND VALUE AREA · VAL / VAH</small><b>{state?.auction_intelligence?.round?.available?money(state.auction_intelligence.round.val)+" – "+money(state.auction_intelligence.round.vah):"BUILDING PROFILE"}</b><span>POC {state?.auction_intelligence?.round?.poc?money(state.auction_intelligence.round.poc):"—"} · developing 70% value area</span></div>
     <div><small>60-MINUTE REFERENCE · VAL / VAH</small><b>{state?.auction_intelligence?.hour?.available?money(state.auction_intelligence.hour.val)+" – "+money(state.auction_intelligence.hour.vah):"WARMING"}</b><span>POC {state?.auction_intelligence?.hour?.poc?money(state.auction_intelligence.hour.poc):"—"}</span></div>
     <div><small>VALUE MIGRATION</small><b>{state?.auction_intelligence?.value_migration||"UNAVAILABLE"}</b><span>Active-round value compared with the rolling 60-minute auction.</span></div>
     <div><small>SETTLEMENT ARBITER CONTEXT</small><b>{state?.brain_consensus?.auction_context?.status||"WAITING"}</b><span>Confidence adjustment {state?.brain_consensus?.auction_context?.confidence_adjustment??0} points · auction context cannot flip the settlement side.</span></div>
     <div><small>ROUND CONTRACT</small><b>{market.ticker||"WAITING FOR KALSHI"}</b><span>Strike {market.floor_strike?money(market.floor_strike):"pending"} · {String(Math.floor(secs/60)).padStart(2,"0")}:{String(secs%60).padStart(2,"0")} remaining</span></div>
    </div>
    <p className="reason">{state?.auction_intelligence?.note||"Auction profile is warming from fresh live spot executions. Thin data is excluded from settlement confidence adjustments."}</p>
   </section>
   <section className="atlas-readfirst" aria-label="Quick market read">
    <div className="readfirst-top"><div><span className="eyebrow">ATLAS QUICK READ · START HERE</span><h2>Current market picture</h2></div><span className={status==="LIVE"?"readfirst-live":"readfirst-wait"}>{status}</span></div>
    <div className="readfirst-grid">
     <div className="readfirst-call"><small>SETTLEMENT LEAN</small><b className={side==="ABOVE"?"positive":side==="BELOW"?"negative":""}>{side}</b><span>{pred.available?"Strength "+(pred.strength??"—")+"/100":"Waiting for settlement model"}</span></div>
     <div><small>SPOT VS STRIKE</small><b className={dist==null?"muted":dist>=0?"positive":"negative"}>{dist==null?"—":(dist>=0?"+":"")+money(dist)}</b><span>{dist==null?"Waiting for live spot and strike":dist>=0?"BTC is above the strike":"BTC is below the strike"}</span></div>
     <div><small>TECHNICAL TREND</small><b className={state?.technical_lean==="UP"?"positive":state?.technical_lean==="DOWN"?"negative":""}>{state?.technical_lean||"NEUTRAL"}</b><span>{state?.technical_strength!=null?"Chart-only strength "+state.technical_strength+"/100":"Technical strength unavailable"}</span></div>
    </div>
    <div className="readfirst-note"><b>How to read this:</b> {side==="WAIT"?"The settlement model has not produced a directional call.":dist==null?"Live spot / strike comparison is unavailable.":(side==="ABOVE"&&dist>=0)||(side==="BELOW"&&dist<0)?"The settlement lean currently matches BTC's position relative to the strike.":"The settlement lean and BTC's current position relative to the strike do not match."} This is a live snapshot, not a guaranteed outcome or calibrated win probability.</div>
   </section>
   <section className="panel chart-panel"><div className="panel-head"><div><div className="eyebrow">01 / PRICE STRUCTURE</div><h2>BTC candlestick chart</h2></div><div className="atlas-tabs">{["1m","3m","5m","15m","1h"].map(t=><button key={t} onClick={()=>setTf(t)} className={tf===t?"selected":""}>{t}</button>)}</div></div><div className="chart-wrap"><Candles bars={bars} indicators={state?.chart_indicators?.[tf]||{}} strike={strike||null} support={priceAction.timeframes?.[tf]?.support?.price??priceAction.support?.price} resistance={priceAction.timeframes?.[tf]?.resistance?.price??priceAction.resistance?.price} supportZone={priceAction.timeframes?.[tf]?.support} resistanceZone={priceAction.timeframes?.[tf]?.resistance}/></div><div className="chart-foot"><span>{bars.length} OHLC bars · {tf} · {timeframeHealth[tf]?.status||"WARMING"}{timeframeHealth[tf]?.feed_age_seconds==null?"":" · feed "+timeframeHealth[tf].feed_age_seconds+"s"}</span><span>RSI {val(ind.rsi,1)} · MACD {val(ind.macd,3)} · ATR {val(ind.atr,2)}</span></div></section>
   <section className="decision-stack" id="settlement">
    <div className="decision-heading"><div><div className="eyebrow">02 / THE TWO DECISIONS THAT MATTER</div><h2>Settlement prediction & strike-relative lean</h2></div><span>Read each signal with its own evidence and risk</span></div>
    <div className="decision-row">
     <article className="panel decision-main">
      <div className="decision-kicker"><span>01 · PRIMARY SETTLEMENT PREDICTION</span><span className="decision-pill">15-MINUTE OUTCOME</span></div>
      <div className="decision-verdict"><strong className={side==="ABOVE"?"positive":side==="BELOW"?"negative":""}>{side}</strong><div><b>{pred.available?"Strength "+(pred.strength??"—")+"/100":"MODEL WAITING"}</b><small>Expected finish relative to the active Kalshi strike</small></div></div>
      <p className="decision-reason">{pred.reason||"The settlement model has not supplied a reason yet."}</p>
      {pred.benchmark_note&&<p className="risk-definition">SETTLEMENT REFERENCE LIMITATION: {pred.benchmark_note}</p>}
      <div className="decision-stats"><div><small>CONFIRMED SIDE</small><b>{confirmed}</b></div><div><small>STABILITY INDEX</small><b>{confidence==null?"—":confidence+"/100"}</b></div><div><small>OPPOSING CANDIDATE</small><b>{pred.candidate_side||"NONE"}</b></div></div>
      <div className="conviction-strip">
       <div className="conviction-summary"><small>INDEPENDENT EVIDENCE CONVICTION</small><b>{conviction.available?conviction.score+"/100 · "+conviction.label:"WAITING FOR INDEPENDENT EVIDENCE"}</b><span>{conviction.available?(conviction.supporting_inputs??0)+" supporting · "+(conviction.opposing_inputs??0)+" opposing · "+(conviction.evidence_coverage_pct??0)+"% family coverage":"No independent evidence families are ready."}</span><em>Evidence alignment, not settlement probability.</em></div>
       <div className="conviction-families">{(conviction.evidence||[]).map(item=><div key={item.name}><span>{item.name}</span><b className={item.aligned?"positive":item.opposing?"negative":""}>{val(item.score,2)} · {item.aligned?"SUPPORT":item.opposing?"OPPOSES":"NEUTRAL"}</b></div>)}</div>
      </div>
      <EvidenceAudit title="SETTLEMENT CALL · LIVE MODEL FACTORS" items={[...settlementEvidence,...(consensus.families||[]).map(x=>({...x,name:"Cross-check · "+x.name,detail:x.detail+" Sources: "+(x.sources||[]).join(", ")}))]} side={side} empty="Settlement evidence is warming up."/>
      <EvidenceAudit title="FULL TECHNICAL FACTOR READOUT · ALL READY TIMEFRAMES" items={evidence} side={side} empty="No technical factor rows are currently available."/>
     </article>
     <article className="panel decision-risk">
      <div className="decision-kicker"><span>SETTLEMENT REVERSAL RISK</span><span className="decision-pill">SAME MODEL</span></div>
      <Risk title="Opposing pressure against settlement call" score={settlementRisk} status={settlementStatus} warning={pred.reversal_warning}/>
      <div className="risk-detail-list"><div><span>Confidence decay</span><b>{pred.confidence_decay==null?"—":val(pred.confidence_decay,1)+" pts"}</b></div><div><span>Expected remaining move</span><b>{money(pred.expected_remaining_move)}</b></div><div><span>Adaptive move factor</span><b>{pred.adaptive_move_multiplier==null?"—":val(pred.adaptive_move_multiplier,2)+"×"}</b></div></div>
      <p className="risk-definition">This is an opposing-pressure score, <b>not a percentage chance of reversal</b>. Read the warning and the distance to strike together.</p>
     </article>
    </div>
    <div className="decision-row">
     <article className="panel decision-main">
      <div className="decision-kicker"><span>02 · KALSHI STRIKE TECHNICAL LEAN</span><span className="decision-pill">STRIKE-RELATIVE</span></div>
      <div className="decision-verdict"><strong className={strikeLean.side==="ABOVE"?"positive":strikeLean.side==="BELOW"?"negative":""}>{strikeLean.available?strikeLean.side||"WAIT":"WAIT"}</strong><div><b>{strikeLean.available?"Strength "+(strikeLean.strength??"—")+"/100":"MODEL WAITING"}</b><small>Short-term technical direction relative to this round's strike</small></div></div>
      <p className="decision-reason">{strikeLean.reason||"Waiting for a fresh active strike-relative reading."}</p>
      <EvidenceAudit title="STRIKE-RELATIVE LEAN · ALL MODEL FACTORS" items={strikeEvidence} side={strikeLean.side||"WAIT"} empty="Strike-relative evidence is warming up."/>
     </article>
     <article className="panel decision-risk">
      <div className="decision-kicker"><span>STRIKE-LEAN REVERSAL RISK</span><span className="decision-pill">STRIKE MODEL</span></div>
      <Risk title="Opposing pressure against strike lean" score={strikeRisk==null?null:Math.round(Number(strikeRisk))} status={strikeRiskStatus} warning={strikeLean.reversal_warning||state?.strike_reversal_warning||"A separate strike-specific reversal score is not currently exposed by the engine."}/>
      <div className="risk-detail-list"><div><span>Current BTC vs strike</span><b className={dist==null?"muted":dist>=0?"positive":"negative"}>{dist==null?"Waiting for live spot":(dist>=0?"Above by ":"Below by ")+money(Math.abs(dist))}</b></div><div><span>Strike price</span><b>{money(strike)}</b></div><div><span>Time remaining</span><b>{String(Math.floor(secs/60)).padStart(2,"0")}:{String(secs%60).padStart(2,"0")}</b></div></div>
      <p className="risk-definition">Strike-lean risk is separate from settlement reversal risk. If the engine has no strike-specific score, ATLAS will say unavailable rather than reuse another score.</p>
     </article>
    </div>
    <div className="decision-row decision-overall">
     <article className="panel decision-main">
      <div className="decision-kicker"><span>03 · OVERALL BTC MARKET LEAN</span><span className="decision-pill">MARKET-WIDE</span></div>
      <div className="decision-verdict"><strong className={(state?.lean==="UP"||state?.lean==="BULLISH")?"positive":(state?.lean==="DOWN"||state?.lean==="BEARISH")?"negative":""}>{state?.lean||"NEUTRAL"}</strong><div><b>Directional strength {state?.strength??"—"}/100</b><small>Blended chart, spot participation, order-book and Kalshi pricing read; not a settlement forecast</small></div></div>
      <p className="decision-reason">{state?.reason||"Overall technical explanation is not currently supplied by the engine."}</p>
      <div className="decision-stats"><div><small>DIRECTIONAL SCORE</small><b>{state?.directional_score??"—"}</b></div><div><small>SIGNAL CONFLICT</small><b>{state?.conflict?"YES":"NO"}</b></div><div><small>15M STRUCTURE</small><b>{structure||"BUILDING"}</b></div></div>
     </article>
     <article className="panel decision-risk">
      <div className="decision-kicker"><span>OVERALL BTC REVERSAL RISK</span><span className="decision-pill">TECHNICAL MODEL</span></div>
      <Risk title="Technical reversal pressure" score={overallRisk} status={overallRiskStatus} warning={state?.flip_warning}/>
      <p className="risk-definition">This measures risk to the broader technical direction. It does not replace either of the two decision-specific reversal readings above.</p>
     </article>
    </div>
   </section>
   <section className="panel cross-intel-panel" id="cross-intel">
    <div className="panel-head"><div><div className="eyebrow">04 / CROSS-INTELLIGENCE · MODEL COORDINATION</div><h2>Where the predictions agree — and disagree</h2><p className="section-hint">Independent evidence groups are compared without double-counting shared inputs or forcing every model to vote the same way.</p></div><span className="cross-status">{cross.status||"COLLECTING SIGNALS"}</span></div>
    <div className="cross-summary-grid">
     <div className="cross-main-read"><small>SETTLEMENT DIRECTION</small><strong className={cross.target_side==="ABOVE"?"positive":cross.target_side==="BELOW"?"negative":""}>{cross.target_side||"WAIT"}</strong><p>{cross.summary||"Waiting for synchronized model outputs."}</p></div>
     <div className="cross-agreement"><small>GROUP AGREEMENT INDEX</small><strong>{cross.agreement_index==null?"—":cross.agreement_index+"%"}</strong><div className="cross-track"><i style={{width:(cross.agreement_index??0)+"%"}}/></div><span>{cross.groups_considered??0} decisive groups · {(cross.mixed_groups||[]).length} internally mixed · not a win probability</span></div>
    </div>
    <div className="cross-columns">
     <div className="cross-column"><div className="cross-column-title positive">SUPPORTING THE CALL</div>{(cross.supporting_signals||[]).length?(cross.supporting_signals||[]).map((name,i)=><div className="cross-signal" key={"s"+i}><i className="cross-dot positive-bg"/><span>{name}</span><b>ALIGNED</b></div>):<div className="cross-empty">{cross.status==="NO SUPPORT — OPPOSING EVIDENCE"?"No evidence group supports the current settlement call.":"No independent supporting signal currently confirmed."}</div>}</div>
     <div className="cross-column"><div className="cross-column-title negative">PUSHING AGAINST THE CALL</div>{(cross.opposing_signals||[]).length?(cross.opposing_signals||[]).map((name,i)=><div className="cross-signal" key={"o"+i}><i className="cross-dot negative-bg"/><span>{name}</span><b>CONFLICT</b></div>):<div className="cross-empty">No opposing signal currently confirmed.</div>}</div>
    </div>
    {(cross.mixed_groups||[]).length>0&&<div className="cross-method">INTERNALLY MIXED GROUPS: {(cross.mixed_groups||[]).join(", ")}. These tied groups are excluded from the agreement percentage.</div>}
    <div className="cross-model-grid">
     <div><small>STRIKE LENS</small><b>{cross.checks?.strike?.direction||"WAIT"}</b><span>{cross.checks?.strike?.aligned_with_settlement==null?"No comparable strike reading":cross.checks.strike.aligned_with_settlement?"Aligned with settlement":"Disagrees with settlement"}</span></div>
     <div><small>ENTRY TIMING SIGNAL</small><b>{cross.checks?.entry?.direction||"WAIT"}</b><span>{cross.checks?.entry?.aligned_with_settlement==null?"No comparable entry reading":cross.checks.entry.aligned_with_settlement?"Aligned with settlement":"Short-term conflict — timing caution"}</span></div>
     <div><small>MODEL SEPARATION</small><b>ENFORCED</b><span>Settlement, strike and entry retain separate jobs. Disagreement is surfaced, not hidden.</span></div>
    </div>
    <div className="cross-model-grid">
     <div><small>LIVE STRIKE POSITION</small><b>{strikeContext.available?strikeContext.spot_position:"WAIT"}</b><span>{strikeContext.available?"BTC "+money(strikeContext.spot)+" vs strike "+money(strikeContext.strike):"Waiting for live spot, strike and 1m volatility."}</span></div>
     <div><small>1M-BASED REMAINING MOVE</small><b>{strikeContext.estimated_remaining_move==null?"—":money(strikeContext.estimated_remaining_move)}</b><span>{strikeContext.distance_in_atr==null?"1m ATR warming":"Strike gap "+val(strikeContext.distance_in_atr,2)+" × 1m ATR"}</span></div>
     <div><small>STRIKE / CLOCK CHECK</small><b>{strikeContext.status||"WAITING"}</b><span>{strikeContext.note||"Uses time remaining and current 1m volatility; not a settlement probability."}</span></div>
    </div>
    <div className="cross-method">Consensus: {consensus.status||"WAITING"} · {consensus.summary||"Specialist coordination is warming."}</div>
    <div className="signal-intel-grid">
     <div><small>LIVE MARKET REGIME</small><b>{signalIntel.market_regime||"COLLECTING"}</b><span>{signalIntel.regime_detail||"Waiting for 15m regime context."}</span></div>
     <div><small>15M STRUCTURE EVENT</small><b>{signalIntel.structure?.event||"NONE"}</b><span>{signalIntel.structure?.detail||"Waiting for confirmed swing structure."}</span></div>
     <div><small>REVERSAL PRESSURE INDEX</small><b>{reversalIntel.score==null?"—":reversalIntel.score+"/100 · "+(reversalIntel.level||"")}</b><span>{reversalIntel.opposing_count??0} opposing evidence families · diagnostic index, not a reversal probability.</span>{(reversalIntel.signals||[]).length>0?<div className="reversal-evidence-list">{reversalIntel.signals.map((item,i)=><div className="cross-signal" key={"reversal-"+i}><i className="cross-dot negative-bg"/><span><strong>{item.name}</strong> — {item.detail}{item.subsignals?.length?" ("+item.subsignals.join(" + ")+")":""}</span></div>)}</div>:<span>No opposing reversal-warning family currently confirmed.</span>}<span>These are warning diagnostics; they are not automatically counted as opposing Cross Intelligence votes.</span></div>
     <div><small>SIGNAL RELIABILITY</small><b>{calibration.status||"NOT CALIBRATED"}</b><span>{calibration.note||"Historical outcomes are not yet available for calibration."}</span></div>
    </div>
    {(cross.warnings||[]).length>0&&<div className="cross-warnings"><b>DATA QUALITY / COVERAGE</b>{cross.warnings.map((w,i)=><span key={i}>{w}</span>)}</div>}
    <div className="cross-method">{cross.method_note||"Waiting for model coordination metadata."}</div>
   </section>
   <section className="panel atlas-intel-panel entry-intel" id="entry">
    <div className="panel-head"><div><div className="eyebrow">05 / EXECUTION TIMING · INDEPENDENT OF SETTLEMENT</div><h2>Entry intelligence</h2><p className="section-hint">A timing check for short-term trades. This section does not issue a second settlement or strike prediction.</p></div><span className="intel-tag">{early.available?(early.preliminary?"PRELIMINARY · STRIKE PENDING":early.status||"SIGNAL ACTIVE"):"AWAITING SIGNAL"}</span></div>
    <div className="entry-intel-grid">
     <article className="entry-card entry-momentum">
      <div className="entry-card-head"><span>01 · SHORT-TERM MOMENTUM</span><span className="entry-index">LIVE</span></div>
      <div className="entry-direction"><strong className={early.direction==="UP"?"positive":early.direction==="DOWN"?"negative":""}>{early.available?early.direction:"WAIT"}</strong><span>{early.available&&early.strength!=null?"Signal strength "+early.strength+"/100":"Strength unavailable"}</span></div>
      <p>{early.reason||"Waiting for the engine's fast-momentum assessment."}</p>
      <div className="entry-timeframes">{["1m","3m","5m"].map(t=>{const f=frames[t]||{};return <div key={t}><small>{t} TREND</small><b className={f.bias==="UP"?"positive":f.bias==="DOWN"?"negative":""}>{f.bias||"WARMING"}</b><span>RSI {val(f.rsi,1)} · MACD {val(f.macd,3)}</span></div>})}</div>
      <div className="entry-flow-meta"><span>1m MACD <b>{momentum.timeframes?.["1m"]?.macd_state||"—"}</b></span><span>1m histogram <b>{momentum.timeframes?.["1m"]?.histogram_state||"—"}</b></span><span>1m setup <b>{momentum.one_minute_setup||"—"}</b></span><span>EMA compression <b>{momentum.one_minute_ema_compressed==null?"—":momentum.one_minute_ema_compressed?"YES · WATCH":"NO"}</b></span></div>
     </article>
     <article className="entry-card">
      <div className="entry-card-head"><span>02 · SPOT-FLOW CONFIRMATION</span><span className="entry-index">BTC SPOT</span></div>
      <div className="entry-flow-pair"><div><small>AGGRESSIVE BUYERS</small><b className="positive">{flow.available?pct(buy):"—"}</b></div><div><small>AGGRESSIVE SELLERS</small><b className="negative">{flow.available?pct(sell):"—"}</b></div></div>
      <div className="entry-flow-track"><i style={{width:(flow.available&&Number.isFinite(buy)?Math.max(0,Math.min(100,buy)):50)+"%"}}/></div>
      <p>{flow.available?(buy>sell?"Buyers currently lead executed spot flow.":sell>buy?"Sellers currently lead executed spot flow.":"Spot buying and selling are balanced."):"Spot-flow confirmation is unavailable until classified exchange trades arrive."}</p>
      <div className="entry-flow-meta"><span>1m buy notional <b>{money(flow.windows?.["1m"]?.buy_usd)}</b></span><span>1m sell notional <b>{money(flow.windows?.["1m"]?.sell_usd)}</b></span></div>
     </article>
     <article className="entry-card">
      <div className="entry-card-head"><span>03 · CONTRACT PRICE / QUALITY</span><span className="entry-index">KALSHI QUOTE</span></div>
      <strong className={"entry-action "+(opportunity.status?.startsWith("MODEL-IMPLIED FAVORABLE")&&!opportunity.status.includes("REVERSAL WATCH")?"positive":"")}>{opportunity.status||"NO OPPORTUNITY DATA"}</strong>
      <div className="entry-quote"><small>AVAILABLE ENTRY ASK</small><b>{opportunity.available&&opportunity.entry_ask!=null?Math.round(Number(opportunity.entry_ask)*100)+"¢":"—"}</b></div>
      <p>{opportunity.reason||"No executable entry assessment is currently supplied by the engine."}</p>
      <div className="entry-caution">Advisory only: contract-price quality never blocks your directional signal or places trades.</div>
     </article>
     <article className="entry-card entry-exit">
      <div className="entry-card-head"><span>04 · EXIT & INVALIDATION WATCH</span><span className="entry-index">RISK CONTROL</span></div>
      <div className="entry-exit-status"><small>ENTRY MODEL STABILITY</small><b>{opportunity.stability_status||"NOT PROVIDED"}</b></div>
      <p>{opportunity.reversal_warning||"The engine has not supplied a dedicated entry-level reversal warning."}</p>
      <div className="entry-exit-note"><b>What to monitor</b><span>Momentum fading, spot-flow leadership changing, or the entry thesis no longer holding. Reassess rather than treating the original signal as permanent.</span></div>
     </article>
    </div>
    <div className="entry-target-panel">
     <div className="entry-target-head"><b>CONTRACT TARGET TOUCH LADDER</b><span>MODEL-IMPLIED · UNCALIBRATED</span></div>
     {opportunity.available&&(opportunity.targets||[]).length>0?<div className="entry-target-grid">{opportunity.targets.map(t=><div className="entry-target-item" key={t.target}><b>{Math.round(Number(t.target)*100)}¢</b><strong>{val(t.probability,1)}%</strong><small>{t.time_to_target_label||"—"}</small></div>)}</div>:<div className="entry-target-empty">Waiting for a directional side, fresh contract quote and volatility estimate.</div>}
     <p>Estimated chance of touching each contract price before expiry—not settlement probability, a guaranteed fill, or a calibrated forecast.</p>
    </div>
    <div className="entry-separation-note"><b>Keep the signals separate:</b> momentum describes the near-term move; spot flow shows who is crossing the spread; contract-price quality is advisory only and never gates the directional signal. None of these replaces the 15-minute settlement prediction above.</div>
   </section>
   <section className="panel tug-panel" id="tug"><div className="panel-head"><div><div className="eyebrow">06 / UNIFIED BTC EXECUTION FLOW · SPOT + PERPS</div><h2>Buyers vs sellers — tug of war</h2></div><span className="flow-live"><i/> {flow.venues_live??0}/{flow.venues_total??7} FEEDS LIVE</span></div>
    <div className="tug-overall"><div><small>1M EXECUTED BUY SHARE</small><b className="positive">{flow.available?pct(buy):"—"}</b></div><div className="tug-bar"><i style={{width:(flow.available?Math.max(0,Math.min(100,buy)):50)+"%"}}/></div><div><small>1M EXECUTED SELL SHARE</small><b className="negative">{flow.available?pct(sell):"—"}</b></div></div>
    <div className="tug-groups">{liveGroups.map(g=>{const d=groups[g.key]||{},b=d.available?Number(d.buy_percent):null,s=d.available?Number(d.sell_percent):null;return <div className="tug-group" key={g.key}><div className="group-head"><b>{g.name}</b><small>{g.range}</small></div><div className="group-pcts"><b className="positive">BUY {b==null?"—":pct(b)}</b><b className="negative">SELL {s==null?"—":pct(s)}</b></div><div className="group-bar"><i style={{width:(b==null?50:Math.max(0,Math.min(100,b)))+"%"}}/></div><div className="group-notionals" style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(125px,1fr))",gap:"8px",marginTop:"10px"}}>{g.windows.map(w=>{const x=flow.windows?.[w];return <div key={w} style={{padding:"8px 10px",border:"1px solid rgba(145,160,210,.16)",borderRadius:"9px",background:"rgba(8,15,34,.42)"}}><small style={{display:"block",marginBottom:"5px",opacity:.72}}>{w} UNIFIED EXECUTED NOTIONAL</small><div style={{display:"flex",justifyContent:"space-between",gap:"8px",fontSize:"12px"}}><b className="positive">BUY {x?.available?money(x.buy_usd):"—"} · {x?.available?(x.buy_count??0):"—"} prints</b><b className="negative">SELL {x?.available?money(x.sell_usd):"—"} · {x?.available?(x.sell_count??0):"—"} prints</b></div></div>})}</div><small className="group-meta">{d.available?"Weighted unified pressure blend across overlapping windows. Spot and perpetual executions both contribute to the same totals.":"Waiting for classified spot prints"}</small></div>})}</div>
    <div className="flow-details"><div><small>1M BUY / SELL PRINTS</small><b>{flow.buy_count??0} BUY · {flow.sell_count??0} SELL</b><span>Executed taker-side prints, not unique trader identities.</span></div><div><small>ROUND CVD · COINBASE</small><b>{flow.round_cvd_available?val(flow.round_cvd,4)+" BTC":"—"}</b></div><div><small>VWAP</small><b>{money(flow.anchored_vwap)}</b></div><div><small>1M PRICE RESPONSE</small><b>{flow.windows?.["1m"]?.price_change_bps==null?"—":val(flow.windows["1m"].price_change_bps,2)+" bps"}</b></div><div><small>LARGE SPOT BUY PRINTS ≥$100K</small><b>{large.buy_usd==null?"—":money(large.buy_usd)+" · "+(large.buy_count??0)+" trades"}</b></div><div><small>LARGE SPOT SELL PRINTS ≥$100K</small><b>{large.sell_usd==null?"—":money(large.sell_usd)+" · "+(large.sell_count??0)+" trades"}</b></div><div><small>LARGEST RECENT PRINT</small><b>{large.largest?large.largest.side.toUpperCase()+" · "+money(large.largest.notional_usd):"—"}</b></div></div>
    <div className="flow-details" style={{marginTop:"10px"}}><div><small>NET 1M NOTIONAL</small><b className={Number(flow.net_usd)>0?"positive":Number(flow.net_usd)<0?"negative":""}>{money(flow.net_usd)}</b></div><div><small>FLOW ACCELERATION</small><b>{flow.acceleration||"WAITING"}</b></div><div><small>PRICE RESPONSE</small><b>{flow.flow_price_read||"WAITING"}</b></div><div><small>SPOT VENUE AGREEMENT</small><b>{flow.venue_consensus?.label||"WAITING"}</b><span>{flow.venue_consensus?flow.venue_consensus.bullish+" buy · "+flow.venue_consensus.bearish+" sell · "+flow.venue_consensus.neutral+" neutral":"No venue breakdown"}</span></div></div>
    <div style={{marginTop:"12px",padding:"11px 12px",border:"1px solid rgba(145,160,210,.16)",borderRadius:"10px",background:"rgba(8,15,34,.42)"}}>
     <div className="group-head"><b>UNIFIED LIVE TRADE TAPE</b><small>SPOT + PERPS · LAST 60 EXECUTIONS · 90S</small></div>
     {combinedTrades.length?<div style={{display:"grid",gap:"6px",marginTop:"8px"}}>{combinedTrades.map((t,i)=><div key={String(t.timestamp)+t.venue+i} style={{display:"grid",gridTemplateColumns:"48px minmax(84px,1fr) minmax(72px,1fr) minmax(82px,1fr) 38px",alignItems:"center",gap:"7px",fontSize:"11px",padding:"5px 0",borderBottom:"1px solid rgba(145,160,210,.08)"}}><b className={t.side==="buy"?"positive":"negative"}>{t.side.toUpperCase()}</b><span>{t.venue==="binance"?"BINANCE.US":t.venue==="binance_futures"?"BINANCE FUT":String(t.venue).toUpperCase()} · {t.market_type||"PERP"}</span><b>{money(t.notional_usd)}</b><span>{money(t.price)}</span><small className="muted" style={{textAlign:"right"}}>{t.age_seconds}s</small></div>)}</div>:<div className="reason" style={{marginTop:"8px"}}>Waiting for fresh spot and derivatives executions.</div>}
     <small className="group-meta" style={{display:"block",marginTop:"7px"}}>Every displayed execution is already included once in the unified buy/sell totals above. The same unified flow is passed into the prediction model.</small>
    </div>
    <div style={{marginTop:"12px",padding:"11px 12px",border:"1px solid rgba(145,160,210,.16)",borderRadius:"10px",background:"rgba(8,15,34,.42)"}}>
     <div className="group-head"><b>PERPETUALS / FUTURES PRESSURE</b><small>{perp.venues_live??0}/{perp.venues_total??7} FEEDS LIVE</small></div>
     <div className="flow-details" style={{marginTop:"9px"}}><div><small>1M AGGRESSIVE BUYS</small><b className="positive">{money(perpOne.buy_usd)}</b><span>{perpOne.buy_count??0} prints</span></div><div><small>1M AGGRESSIVE SELLS</small><b className="negative">{money(perpOne.sell_usd)}</b><span>{perpOne.sell_count??0} prints</span></div><div><small>1M PERP NOTIONAL</small><b>{money(perpOne.total_usd)}</b><span>{perpOne.trades??0} executions</span></div><div><small>COMBINED SPOT + PERP BUY</small><b className="positive">{money(combinedBuy)}</b><span>{combinedTotal?((combinedBuy/combinedTotal)*100).toFixed(1)+"% of combined notional":"Waiting for prints"}</span></div><div><small>COMBINED SPOT + PERP SELL</small><b className="negative">{money(combinedSell)}</b><span>{combinedTotal?((combinedSell/combinedTotal)*100).toFixed(1)+"% of combined notional":"Waiting for prints"}</span></div></div>
     <div className="group-head" style={{marginTop:"10px"}}><b>ONE UNIFIED TUG-OF-WAR · PREDICTION INPUT</b><small>{combinedTotal?((combinedBuy/combinedTotal)*100).toFixed(1)+"% BUY · "+((combinedSell/combinedTotal)*100).toFixed(1)+"% SELL":"WAITING"}</small></div><div className="tug-bar"><i style={{width:(combinedTotal?Math.max(0,Math.min(100,combinedBuy/combinedTotal*100)):50)+"%"}}/></div>
     <div className="flow-details" style={{marginTop:"10px"}}><div><small>1M LIQUIDATION EVENTS</small><b>{liqs.events_1m??0} · {liqs.feed?.status||"WAITING"}</b><span>Binance Futures forced orders; separate from ordinary executions.</span></div><div><small>FORCED BUY ORDERS</small><b className="positive">{money(liqs.buy_usd_1m)}</b></div><div><small>FORCED SELL ORDERS</small><b className="negative">{money(liqs.sell_usd_1m)}</b></div></div>
     <div className="feed-list" style={{marginTop:"9px"}}>{Object.entries(perp.feeds||{}).map(([name,f])=><span key={name} className={f.status==="LIVE"?"positive":"muted"}>{name.toUpperCase()} · {f.status}{f.age_seconds==null?"":" "+f.age_seconds+"s"} · {f.trades??0} lifetime prints{f.error?" · "+f.error:""}</span>)}</div>
     <p className="reason">{perp.method||"Waiting for isolated futures/perpetual execution feeds."} The separate spot/perpetual figures are breakdowns only. The unified totals above are the main tug-of-war and prediction input.</p>
    </div>
    <div className="feed-list">{Object.entries(flow.feeds||{}).map(([name,f])=>{const v=flow.windows?.["1m"]?.venues?.[name]||{};return <span key={name} className={f.status==="LIVE"?"positive":"muted"}>{name.toUpperCase()} · {f.status}{f.age_seconds==null?"":" "+f.age_seconds+"s"} · B {v.buy_count??0} / S {v.sell_count??0} prints · {money(v.buy_usd)} / {money(v.sell_usd)}</span>})}</div>
    <div className="flow-details" style={{marginTop:"10px"}}><div><small>FLOW WINDOW COVERAGE</small><b>{flow.coverage_ratio==null?"—":Math.round(Number(flow.coverage_ratio)*100)+"% · "+(flow.coverage_status||"PARTIAL")}</b><span>Partial windows are discounted toward neutral until enough live history is collected.</span></div></div>
    {flow.data_quality_warning&&<p className="reason">{flow.data_quality_warning}</p>}
    <p className="reason">{flow.method||"Aggressor-side classification from live spot and perpetual/futures executions."} · Flow measures executed taker volume; it is not a guaranteed price signal.</p>
   </section>
   <section className="panel atlas-intel-panel" id="micro-timeframes">
    <div className="panel-head"><div><div className="eyebrow">06A / LIVE MICRO-CHARTS · ENTRY TIMING CONTEXT</div><h2>15-second &amp; 30-second BTC reads</h2><p className="section-hint">Extra eyes for fast pressure. These readings do not add settlement votes or override the 1-minute chart.</p></div><span className="intel-tag">{micro.alignment||"WARMING"}</span></div>
    <div className="atlas-advanced-grid">
     {["15s","30s"].map(t=>{const m=micro.timeframes?.[t]||{};return <div key={t}><small>{t.toUpperCase()} MICRO READ</small><b className={m.direction==="UP"?"positive":m.direction==="DOWN"?"negative":""}>{m.direction||"WARMING"}</b><span>{m.available?"Score "+val(m.score,2)+" · "+m.completed_candles+" completed candles":"Collecting fresh completed candles"} · age {m.last_candle_age_seconds==null?"—":m.last_candle_age_seconds+"s"}</span></div>})}
    </div>
    <div className="chart-grid" style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(260px,1fr))",gap:"14px",marginTop:"14px"}}>
     <div><div className="group-head"><b>15-SECOND CANDLES</b><small>EARLY WARNING</small></div><Candles bars={microCandles["15s"]||[]}/></div>
     <div><div className="group-head"><b>30-SECOND CANDLES</b><small>PERSISTENCE CHECK</small></div><Candles bars={microCandles["30s"]||[]}/></div>
    </div>
    <p className="reason">{micro.warning||"Waiting for live micro-candles."} 15s warns; 30s checks persistence; 1m remains the primary decision timeframe.</p>
   </section>
   <section className="panel detail-panel" id="timeframes"><div className="eyebrow">07 / TECHNICAL SNAPSHOT</div><h2>Multi-timeframe confirmation</h2><div className="tf-grid">{["1m","3m","5m","15m","1h"].map(t=>{const f=frames[t]||{};return <div key={t}><b>{t}</b><span className={f.bias==="UP"?"positive":f.bias==="DOWN"?"negative":""}>{f.bias||"WARMING"}</span><small>RSI {val(f.rsi,1)}</small><small>MACD {val(f.macd,3)}</small><small>EMA {f.ema_trend==null?"—":f.ema_trend>0?"BULLISH":f.ema_trend<0?"BEARISH":"MIXED"}</small><small>ATR {val(f.atr,2)}</small></div>})}</div><details><summary>More diagnostics and model metadata</summary><div className="diagnostic-grid"><div>Settlement side <b>{side}</b></div><div>Prediction status <b>{settlementStatus}</b></div><div>Confidence decay <b>{val(pred.confidence_decay,1)}</b></div><div>Expected move <b>{money(pred.expected_remaining_move)}</b></div><div>Strike strength <b>{strikeLean.strength??"—"}</b></div><div>Overall flip risk <b>{overallRisk??"—"}</b></div></div></details></section>
   <section className="panel atlas-intel-panel" id="technical">
    <div className="panel-head"><div><div className="eyebrow">08 / TECHNICAL LEAN · MARKET STRUCTURE RADAR</div><h2>What is pushing BTC right now</h2></div><span className="intel-tag">{state?.technical_lean||"NEUTRAL"} · {state?.technical_strength??"—"}/100</span></div>
    <div className="indicator-condition-section">
     <div className="group-head"><b>LIVE INDICATOR CONDITIONS</b><small>COMPLETED CANDLES · ALL TIMEFRAMES</small></div>
     <p className="reason">Overbought / oversold readings describe stretched momentum, not automatic reversal signals. Look for a momentum turn, divergence, candle confirmation and price reaction at support or resistance.</p>
     <div className="indicator-condition-grid">
      {["1m","3m","5m","15m","1h"].map(t=>{const x=indicatorConditions[t]||{},ready=x.status==="LIVE",r=x.rsi||{},st=x.stochastic_rsi||{},cci=x.cci||{},wr=x.williams_r||{},macd=x.macd||{},bb=x.bollinger||{},adx=x.adx||{};return <div className="indicator-timeframe-card" key={t}>
       <div className="indicator-timeframe-head"><b>{t.toUpperCase()}</b><span className={ready?"indicator-live":"indicator-muted"}>{x.status||"WARMING"}</span></div>
       <div className="indicator-reading"><span>RSI 14</span><b>{r.value==null?"—":val(r.value,1)+" · "+r.state}</b></div>
       <div className="indicator-reading"><span>STOCH RSI</span><b>{st.available?val(st.k,1)+" / "+val(st.d,1)+" · "+st.state:st.state||"WARMING"}</b></div>
       <div className="indicator-reading"><span>CCI 20</span><b>{cci.value==null?"—":val(cci.value,1)+" · "+cci.state}</b></div>
       <div className="indicator-reading"><span>WILLIAMS %R</span><b>{wr.value==null?"—":val(wr.value,1)+" · "+wr.state}</b></div>
       <div className="indicator-reading"><span>MACD</span><b>{macd.momentum||"WARMING"}</b><small>{macd.cross&&macd.cross!=="NONE"?macd.cross+" CROSS": "No fresh crossover"}</small></div>
       <div className="indicator-reading"><span>BOLLINGER</span><b>{bb.location||"WARMING"}</b></div>
       <div className="indicator-reading"><span>ADX / DMI</span><b>{adx.value==null?"—":val(adx.value,1)+" · "+(adx.trend_strength||"—")}</b><small>{adx.plus_di==null?"DMI warming":"+DI "+val(adx.plus_di,1)+" · −DI "+val(adx.minus_di,1)}</small></div>
       {x.reason&&<p className="indicator-reason">{x.reason}</p>}
      </div>})}
     </div>
    </div>
    <div className="atlas-metric-grid">
     <div><small>EMA 9 / 21 / 50</small><b>{techReady&&tech.ema9!=null&&tech.ema21!=null&&tech.ema50!=null?(tech.ema9>tech.ema21&&tech.ema21>tech.ema50?"BULLISH STACK":tech.ema9<tech.ema21&&tech.ema21<tech.ema50?"BEARISH STACK":"MIXED STACK"):"—"}</b><span>{techReady?"9 "+money(tech.ema9)+" · 21 "+money(tech.ema21)+" · 50 "+money(tech.ema50):"Waiting for indicator values"}</span></div>
     <div><small>VWAP POSITION</small><b className={vwapGap>0?"positive":vwapGap<0?"negative":""}>{vwapGap==null?"—":vwapGap>0?"ABOVE VWAP":vwapGap<0?"BELOW VWAP":"AT VWAP"}</b><span>{vwapGap==null?"Unavailable":"Gap "+money(vwapGap)+" · VWAP "+money(tech.vwap)}</span></div>
     <div><small>MARKET STRUCTURE · 15M</small><b>{structure||"BUILDING"}</b><span>{tech.swing_high?"High "+money(tech.swing_high)+" · Low "+money(tech.swing_low):"Swing levels not supplied"}</span></div>
     <div><small>ADX / TREND PRESSURE</small><b>{tech.adx==null?"—":val(tech.adx,1)+" ADX"}</b><span>{tech.plus_di==null?"Directional movement unavailable":"+DI "+val(tech.plus_di)+" · −DI "+val(tech.minus_di)}</span></div>
     <div><small>BOLLINGER LOCATION</small><b>{tech.bb_upper==null?"—":tech.close>tech.bb_upper?"ABOVE UPPER BAND":tech.close<tech.bb_lower?"BELOW LOWER BAND":"INSIDE BANDS"}</b><span>{tech.bb_lower==null?"Band data unavailable":"Lower "+money(tech.bb_lower)+" · Upper "+money(tech.bb_upper)}</span></div>
     <div><small>PRICE ACTION QUALITY</small><b>{priceAction.available?(priceAction.direction||"MIXED")+" · "+(priceAction.continuation_quality||"—"):"WAITING"}</b><span>{priceAction.summary||"Waiting for completed candle structure."}</span></div>
    </div>
    <div className="atlas-advanced-grid">
     <div><small>ZERO-LAG EMA</small><b>{techAdvanced.zlema?.direction||"—"}</b><span>{techAdvanced.zlema?.value!=null?money(techAdvanced.zlema.value):"Waiting for advanced indicators"}</span></div>
     <div><small>SUPERTREND</small><b>{techAdvanced.supertrend?.direction||"—"}</b><span>{techAdvanced.supertrend?.value!=null?money(techAdvanced.supertrend.value):"Unavailable"}</span></div>
     <div><small>CCI</small><b>{val(techAdvanced.cci,1)}</b><span>{techAdvanced.cci==null?"Unavailable":Number(techAdvanced.cci)>100?"Elevated positive momentum":Number(techAdvanced.cci)<-100?"Elevated negative momentum":"Within ±100 range"}</span></div>
     <div><small>STOCH RSI</small><b>{techAdvanced.stochastic_rsi?.state||"—"}</b><span>{techAdvanced.stochastic_rsi?.available?"K "+val(techAdvanced.stochastic_rsi.k)+" · D "+val(techAdvanced.stochastic_rsi.d):"Warming / unavailable"}</span></div>
     <div><small>OBV PRESSURE</small><b>{techAdvanced.obv?.direction||"—"}</b><span>{techAdvanced.obv?.slope==null?"Unavailable":"Slope "+val(techAdvanced.obv.slope,3)}</span></div>
     <div><small>EXHAUSTION WATCH</small><b>{techAdvanced.exhaustion?.status||"—"}</b><span>{techAdvanced.exhaustion?"Upside "+techAdvanced.exhaustion.upside_risk+" · Downside "+techAdvanced.exhaustion.downside_risk:"Waiting for advanced candle history"}</span></div>
    </div>
    <div className="atlas-level-strip"><span>NEAREST SUPPORT <b>{priceAction.support?.price!=null?money(priceAction.support.price):"—"}</b></span><span>NEAREST RESISTANCE <b>{priceAction.resistance?.price!=null?money(priceAction.resistance.price):"—"}</b></span><span>UPSIDE ROOM <b>{priceAction.upside_room!=null?money(priceAction.upside_room):"—"}</b></span><span>DOWNSIDE ROOM <b>{priceAction.downside_room!=null?money(priceAction.downside_room):"—"}</b></span></div>
    <div className="atlas-advanced-grid">
     <div><small>1M SWING RESISTANCE</small><b>{priceAction.timeframes?.["1m"]?.resistance?.quality||"NOT IDENTIFIED"} · {priceAction.timeframes?.["1m"]?.resistance?.strength!=null?val(priceAction.timeframes["1m"].resistance.strength*100,0)+"/100":"—"}</b><span>{priceAction.timeframes?.["1m"]?.resistance?money(priceAction.timeframes["1m"].resistance.low)+" – "+money(priceAction.timeframes["1m"].resistance.high)+" · "+priceAction.timeframes["1m"].resistance.touches+" touches · "+priceAction.timeframes["1m"].resistance.rejections+" rejections · "+(priceAction.timeframes["1m"].resistance.failed_breakouts??0)+" failed breaks · "+(priceAction.timeframes["1m"].resistance.volume_confirmed_rejections??0)+" volume-confirmed · "+(priceAction.timeframes["1m"].resistance.status||"ACTIVE ZONE"):"Waiting for a nearby confirmed or provisional high."}</span></div>
     <div><small>1M SWING SUPPORT</small><b>{priceAction.timeframes?.["1m"]?.support?.quality||"NOT IDENTIFIED"} · {priceAction.timeframes?.["1m"]?.support?.strength!=null?val(priceAction.timeframes["1m"].support.strength*100,0)+"/100":"—"}</b><span>{priceAction.timeframes?.["1m"]?.support?money(priceAction.timeframes["1m"].support.low)+" – "+money(priceAction.timeframes["1m"].support.high)+" · "+priceAction.timeframes["1m"].support.touches+" touches · "+priceAction.timeframes["1m"].support.rejections+" rejections · "+(priceAction.timeframes["1m"].support.failed_breakouts??0)+" failed breaks · "+(priceAction.timeframes["1m"].support.volume_confirmed_rejections??0)+" volume-confirmed · "+(priceAction.timeframes["1m"].support.status||"ACTIVE ZONE"):"Waiting for a nearby confirmed or provisional low."}</span></div>
     <div><small>ACTIVE PRICE OBSTACLE</small><b>{priceAction.obstacle_context?.status||"CLEAR / WAITING"}</b><span>{priceAction.obstacle_context?.zone?priceAction.obstacle_context.timeframe+" · strength "+val((priceAction.obstacle_context.strength||0)*100,0)+"/100 · "+money(priceAction.obstacle_context.distance)+" away":"No nearby active obstacle identified."}</span></div>
    </div>
    <div className="atlas-advanced-grid">
     <div><small>1M PRIMARY CHART READ</small><b>{priceAction.timeframes?.["1m"]?.status||"WARMING"}</b><span>{priceAction.timeframes?.["1m"]?.detail||"Waiting for completed 1m candles"}</span></div>
     <div><small>3M / 5M CONFIRMATION</small><b>{[priceAction.timeframes?.["3m"]?.status,priceAction.timeframes?.["5m"]?.status].filter(Boolean).join(" · ")||"WARMING"}</b><span>{[priceAction.timeframes?.["3m"]?.structure,priceAction.timeframes?.["5m"]?.structure].filter(Boolean).join(" / ")||"Confirmation structure unavailable"}</span></div>
     <div><small>FAIR VALUE GAP / IMBALANCE</small><b>{priceAction.nearest_fvg?.nearest_active?priceAction.nearest_fvg.nearest_active.side+" · "+priceAction.nearest_fvg.nearest_active.state:"NO ACTIVE FVG"}</b><span>{priceAction.nearest_fvg?.nearest_active?"Zone "+money(priceAction.nearest_fvg.nearest_active.low)+" – "+money(priceAction.nearest_fvg.nearest_active.high)+" · "+priceAction.nearest_fvg.timeframe:"No nearby un-inverted imbalance identified"}</span></div>
     <div><small>BOS / CHOCH / LIQUIDITY SWEEPS</small><b>{priceAction.structure_events?.length?priceAction.structure_events.slice(0,3).map(x=>x.timeframe+" "+x.event).join(" · "):"NO CONFIRMED EVENT"}</b><span>Events require completed-candle confirmation; wick-through alone is not treated as a confirmed break.</span></div>
     <div><small>CHART REVERSAL RISK</small><b>{priceAction.reversal_risk==null?"—":val(priceAction.reversal_risk)+" / 100"}</b><span>{priceAction.reversal_opposition?"Opposing structure is present against the current chart direction":"No strong opposing completed-candle structure detected"}</span></div>
    </div>
   </section>
   <section className="panel atlas-intel-panel" id="market-context">
    <div className="panel-head"><div><div className="eyebrow">09 / MARKET CONDITIONS · STATISTICS · VENUE CONFIRMATION</div><h2>Market context intelligence</h2><p className="section-hint">Context that helps interpret the chart; correlated readings are grouped rather than counted as extra votes.</p></div><span className="intel-tag">{state?.advanced_evidence?.volatility_regime?.regime||"COLLECTING DATA"}</span></div>
    <div className="atlas-advanced-grid">
     <div><small>VOLATILITY STATE</small><b>{state?.advanced_evidence?.volatility_regime?.volatility||"WARMING"}</b><span>1m ATR {val(state?.advanced_evidence?.volatility_regime?.atr_pct_1m,4)}% · realized-vol ratio {val(state?.advanced_evidence?.volatility_regime?.realized_vol_ratio,2)}x</span></div>
     <div><small>MARKET REGIME</small><b>{state?.advanced_evidence?.volatility_regime?.regime||"WARMING"}</b><span>ADX {val(state?.advanced_evidence?.volatility_regime?.adx_1m,1)} · efficiency {val(state?.advanced_evidence?.volatility_regime?.directional_efficiency,2)} · squeeze {state?.advanced_evidence?.volatility_regime?.squeeze_on==null?"—":state.advanced_evidence.volatility_regime.squeeze_on?"ON":"OFF"}</span></div>
     <div><small>STATISTICAL PRICE CONTEXT</small><b>{state?.advanced_evidence?.statistical_context?.label||"WARMING"}</b><span>1m return z-score {val(state?.advanced_evidence?.statistical_context?.return_zscore,2)} · VWAP distance {val(state?.advanced_evidence?.statistical_context?.distance_from_vwap_atr,2)} ATR</span></div>
     <div><small>CROSS-EXCHANGE PRICE AGREEMENT</small><b>{state?.advanced_evidence?.cross_exchange_price?.status||"WAITING"}</b><span>{state?.advanced_evidence?.cross_exchange_price?.active_venues??0} venues · median move {val(state?.advanced_evidence?.cross_exchange_price?.median_return_bps,2)} bps · dispersion {val(state?.advanced_evidence?.cross_exchange_price?.dispersion_bps,2)} bps</span></div>
    </div>
    <p className="reason">{state?.auction_intelligence?.note||state?.advanced_evidence?.family_policy?.double_counting||"Auction profile is warming from live spot executions."}</p>
    <p className="reason">{state?.advanced_evidence?.family_policy?.double_counting||"No independent vote is created by these context diagnostics."}</p>
   </section>
   <section className="panel atlas-intel-panel" id="scenarios">
    <div className="panel-head"><div><div className="eyebrow">09 / MARKET PATH · SCENARIO MAP</div><h2>{scenarios.dominant_scenario||"Live market scenarios"}</h2></div><span className="intel-tag">{scenarios.available?scenarios.status||"ACTIVE":"COLLECTING DATA"}</span></div>
    <p className="reason">{scenarios.summary||"The engine is waiting for synchronized chart evidence before ranking possible paths."}</p>
    <div className="atlas-metric-grid">
     <div><small>LIVE PATH SIDE</small><b className={path.side==="UP"?"positive":path.side==="DOWN"?"negative":""}>{path.available?path.side:"—"}</b><span>Strength {path.strength_index??"—"}/100</span></div>
     <div><small>ACTIVE 1M MOVE</small><b className={Number(path.active_1m_move)>0?"positive":Number(path.active_1m_move)<0?"negative":""}>{path.active_1m_move==null?"—":money(path.active_1m_move)}</b><span>Current short-term impulse</span></div>
     <div><small>MOVE NEEDED</small><b>{path.estimated_remaining_move==null?"—":money(path.estimated_remaining_move)}</b><span>Estimated remaining move to strike</span></div>
     <div><small>THESIS CHECK</small><b>{path.thesis_status||"WAITING"}</b><span>{path.explosive_move?"Explosive "+path.explosive_move+" move detected":"No explosive 1m candle flagged"}</span></div>
     <div><small>SUPPORT / RESISTANCE</small><b>{scenarios.levels?.support!=null?money(scenarios.levels.support):"—"} / {scenarios.levels?.resistance!=null?money(scenarios.levels.resistance):"—"}</b><span>Scenario reference levels</span></div>
     <div><small>STRIKE RECOVERY</small><b>{path.strike_recovery_status||"—"}</b><span>Strike distance {path.distance_to_strike==null?"—":money(path.distance_to_strike)}</span></div>
    </div>
    <div className="group-head" style={{marginTop:"18px"}}><b>PATH INTELLIGENCE</b><small>{pathIntel.status||"WAITING FOR LIVE CONTEXT"}</small></div>
    <div className="atlas-advanced-grid">
     <div><small>ACTIVE PRICE OBSTACLE</small><b>{pathIntel.breakout_acceptance||pathIntel.obstacle||"WAITING"}</b><span>{pathIntel.obstacle_level?pathIntel.obstacle_level.timeframe+" · "+money(pathIntel.obstacle_level.price)+" · "+pathIntel.obstacle_level.freshness+" · "+pathIntel.obstacle_level.confluence_count+" timeframe confluence":"No confirmed near-term obstacle supplied."}</span></div>
     <div><small>NEXT PRICE DESTINATION</small><b>{pathIntel.next_destination?money(pathIntel.next_destination.price):"—"}</b><span>{pathIntel.next_destination?pathIntel.next_destination.side+" · "+money(pathIntel.next_destination.distance)+" away · "+pathIntel.next_destination.timeframe:"Waiting for a directional destination."}</span></div>
     <div><small>THESIS INVALIDATION</small><b>{pathIntel.invalidation_level?money(pathIntel.invalidation_level.price):"—"}</b><span>{pathIntel.invalidation_level?pathIntel.invalidation_level.side+" · "+pathIntel.invalidation_level.timeframe:"No directional invalidation level identified."}</span></div>
     <div><small>STRIKE REACHABILITY</small><b>{reach.status||"WAITING"}</b><span>{reach.available?reach.spot_position+" · "+money(reach.distance_to_target)+" to target side · "+money(reach.estimated_remaining_move)+" estimated remaining move · "+reach.distance_to_move_ratio+"x":"Waiting for live strike, time and volatility."}</span></div>
     <div><small>SPOT FLOW RESPONSE</small><b>{flowRead.status||"WARMING"}</b><span>{flowRead.detail||"Waiting for fresh multi-window spot flow."} {flowRead.persistence==null?"":"Persistence "+Math.round(flowRead.persistence*100)+"%."}</span></div>
     <div><small>COINBASE L2 DEPTH RESPONSE</small><b>{pathIntel.book_depth_context?.status||"WARMING"}</b><span>{pathIntel.book_depth_context?.available?"Bid "+val(pathIntel.book_depth_context.bid_replenishment_pct,1)+"% · Ask "+val(pathIntel.book_depth_context.ask_replenishment_pct,1)+"% · "+pathIntel.book_depth_context.samples+" snapshots":pathIntel.book_depth_context?.note||"Waiting for repeated fresh L2 snapshots."}</span></div>
     <div><small>CROSS-FAMILY CONFLICTS</small><b>{pathIntel.conflict_status||"WAITING"}</b><span>{pathIntel.conflicts?.length?pathIntel.conflicts.join(" · "):"No major conflict detected, or independent feeds are not yet ready."}</span></div>
    </div>
    <div className="group-head" style={{marginTop:"12px"}}><b>THREE SEPARATE DECISIONS</b><small>THEY CAN DISAGREE</small></div>
    <div className="atlas-advanced-grid">
     <div><small>SETTLEMENT · AT EXPIRY</small><b>{pathIntel.decision_separation?.settlement||side}</b><span>Where BTC is expected to finish relative to the published strike.</span></div>
     <div><small>IMMEDIATE PRICE PATH</small><b>{pathIntel.decision_separation?.immediate_path||path.direction||"WAIT"}</b><span>What BTC is doing over the current short-term path.</span></div>
     <div><small>ENTRY TIMING</small><b>{timing.status||pathIntel.decision_separation?.entry_timing||"WAIT"}</b><span>{timing.direction||early.direction||"NEUTRAL"} · timing quality index {timing.quality_index??"—"}/100 · diagnostic only, not a trade gate.</span></div>
    </div>
    <p className="reason">{pathIntel.method_note||"Path and reachability readings reuse existing live feeds; they are not calibrated probabilities."}</p>
    <p className="reason">{scenarios.note||"Scenario rankings are evidence scores, not calibrated probabilities or guaranteed outcomes."}</p>
   </section>
   <section className="panel atlas-intel-panel" id="evidence">
    <div className="panel-head"><div><div className="eyebrow">10 / PREDICTION REASONING ENGINE</div><h2>Evidence behind the current lean</h2></div><span className="intel-tag">{evidence.length} TOP SIGNALS</span></div>
    <div className="atlas-evidence-grid">{evidence.length?evidence.map((item,i)=><div key={item.name||item.source||i}><div><small>{String(item.source||"ENGINE").replaceAll("_"," ").toUpperCase()}</small><b className={Number(item.score)>0.12?"positive":Number(item.score)<-0.12?"negative":"gold"}>{Number(item.score)>0?"+":""}{val(item.score,2)}</b></div><strong>{item.name||"Market evidence"}</strong><p>{item.detail||"No detail supplied."}</p></div>):<div className="atlas-evidence-empty">Waiting for the engine's ranked supporting_evidence feed. No signals are fabricated when the feed is unavailable.</div>}</div>
   </section>
   <footer className="atlas-footer"><span>ATLAS · LIVE MARKET INTELLIGENCE</span><span>Model metrics are evidence scores, not guaranteed outcomes.</span></footer>
  </div>
 </main>
}
