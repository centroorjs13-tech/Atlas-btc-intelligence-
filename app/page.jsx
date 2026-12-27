"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, Clock3, RefreshCw, ShieldCheck, Wifi, Target, TrendingUp, TrendingDown } from "lucide-react";
// All market analysis and directional decisions are supplied by the Python engine.

const ENGINE_URL = process.env.NEXT_PUBLIC_ENGINE_URL || "";
const money = n => Number.isFinite(n) ? (n < 0 ? "−" : "") + "$" + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";
const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));

function svgPoints(values, min, max) {
  const span = max - min || 1;
  return values.map((v, i) => `${(i / Math.max(values.length - 1, 1)) * 900},${150 - ((v - min) / span) * 140}`).join(" ");
}

function App() {
  const [rows, setRows] = useState([]);
  const [history, setHistory] = useState({});
  const [price, setPrice] = useState(0);
  const [strike, setStrike] = useState("");
  const [connection, setConnection] = useState("connecting");
  const [lastTick, setLastTick] = useState(0);
  const [chartTf, setChartTf] = useState("1m");
  const [stamp, setStamp] = useState(Date.now());
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [engineState, setEngineState] = useState(null);
  const [engineStatus, setEngineStatus] = useState("connecting");
  const [engineError, setEngineError] = useState("");
  const socketRef = useRef(null);
  const retryRef = useRef(null);
  const retryDelay = useRef(1000);

  const applyEngineState = useCallback(data => {
    if (!data || typeof data !== "object" || !data.frames) return;
    setEngineState(data);
    setPrice(Number(data.price) || 0);
    const candles = data.candles || {};
    setRows(candles["1m"] || []);
    setHistory({ "60": candles["1m"] || [], "180": candles["3m"] || [], "300": candles["5m"] || [], "900": candles["15m"] || [], "3600": candles["1h"] || [] });
    const age = Number(data.feed_age_seconds);
    setLastTick(Number.isFinite(age) ? Date.now() - age * 1000 : 0);
    setLoading(false);
    setError("");
  }, []);

  const loadHistory = useCallback(async () => {
    if (!ENGINE_URL) { setError("Python engine URL is not configured."); return; }
    try {
      const response = await fetch(ENGINE_URL.replace(/\/+$/, "") + "/api/state", { cache: "no-store" });
      if (!response.ok) throw new Error("Python engine returned " + response.status);
      applyEngineState(await response.json());
    } catch (err) { setError(String(err?.message || "Could not refresh Python engine state.")); }
  }, [applyEngineState]);

  useEffect(() => {
    const clock = setInterval(() => setStamp(Date.now()), 1000);
    return () => clearInterval(clock);
  }, []);

  useEffect(() => {
    if (!ENGINE_URL) { setEngineStatus("URL not configured"); setEngineError("NEXT_PUBLIC_ENGINE_URL is missing from the frontend build."); setLoading(false); return; }
    let disposed = false;
    const connect = async () => {
      try {
        const base = ENGINE_URL.replace(/\/+$/, "");
        const health = await fetch(base + "/health", { cache: "no-store" });
        if (!health.ok) throw new Error("Python engine health check returned " + health.status);
        if (disposed) return;
        const socketUrl = base.replace(/^https:/, "wss:").replace(/^http:/, "ws:") + "/ws";
        const socket = new WebSocket(socketUrl);
        socketRef.current = socket;
        socket.onopen = () => { retryDelay.current = 1000; setConnection("live"); setEngineStatus("connected"); setEngineError(""); };
        socket.onmessage = event => {
          try { applyEngineState(JSON.parse(event.data)); }
          catch { setEngineError("Received an unreadable engine update."); }
        };
        socket.onerror = () => { setConnection("reconnecting"); };
        socket.onclose = () => {
          if (disposed) return;
          setConnection("reconnecting"); setEngineStatus("reconnecting");
          retryRef.current = setTimeout(connect, retryDelay.current);
          retryDelay.current = Math.min(30000, retryDelay.current * 2);
        };
      } catch (err) {
        if (disposed) return;
        setEngineStatus("offline"); setEngineError(String(err?.message || "Engine connection failed"));
        retryRef.current = setTimeout(connect, retryDelay.current);
        retryDelay.current = Math.min(30000, retryDelay.current * 2);
      }
    };
    connect();
    return () => { disposed = true; clearTimeout(retryRef.current); socketRef.current?.close(); };
  }, [applyEngineState]);

  const emptyFrame = { ready: false, bias: "WARMING", rsi: 50, macd: 0, macd_histogram: 0, roc: 0, atr: 0, atrRange: 0, ema_trend: 0, structure: { label: "BUILDING" }, candle_pattern: { pattern: "WARMING" } };
  const frames = engineState?.frames || {};
  const signal = { direction: engineState?.confirmed || "WAIT", strength: engineState?.strength || 0, score: engineState?.directional_score || 0, conflict: Boolean(engineState?.conflict), reason: engineState?.reason || "Waiting for Python engine." };
  const lean = engineState?.lean || "NEUTRAL";
  const leanStrength = engineState?.strength ?? 0;
  const leanReason = engineState?.reason || "Waiting for Python engine connection";
  const strikeLean = engineState?.strike_technical_lean || null;
  const confirmedDirection = engineState?.confirmed || "WAIT";
  const current = frames["15m"] || emptyFrame;
  const oneMinute = frames["1m"] || emptyFrame;
  const spotPressure = engineState?.spot_pressure || engineState?.flow || null;
  const pressure = spotPressure?.available ? { buy: Number(spotPressure.buy_percent), sell: Number(spotPressure.sell_percent), available: true } : { buy: 0, sell: 0, available: false };
  const kalshiMarket = engineState?.kalshi_market || null;
  const kalshiPrediction = engineState?.kalshi_prediction || null;
  const marketPath = engineState?.market_path_forecast || null;
  const priceAction = engineState?.price_action_intelligence || null;
  const earlySignal = engineState?.early_directional_signal || null;
  const scenarios = engineState?.market_scenarios || null;
  const sideOpportunities = engineState?.entry_opportunities || {};
  const opportunity = engineState?.entry_opportunity || null;
  const contractQuotes = kalshiMarket?.contract_quotes || engineState?.kalshi_contract_quotes || null;
  const cents = value => value != null && Number.isFinite(Number(value)) ? Math.round(Number(value) * 100) + "¢" : "—";
  const roundTimeline = engineState?.round_timeline?.samples || [];
  const timelinePoints = roundTimeline.slice(-45);
  const evolutionPath = timelinePoints.map((point, i) => `${(i / Math.max(timelinePoints.length - 1, 1)) * 900},${150 - (Number(point.strength || 50) / 100) * 140}`).join(" ");
  const timelineTicker = engineState?.round_timeline?.ticker || kalshiMarket?.ticker || "Waiting for active round";
  const liveStrike = Number(kalshiMarket?.floor_strike);
  const manualStrike = Number(strike);
  const hasLiveStrike = Boolean(kalshiMarket?.available && Number.isFinite(liveStrike) && liveStrike > 0);
  const hasStrike = hasLiveStrike || (Number.isFinite(manualStrike) && manualStrike > 0);
  const strikePrice = hasLiveStrike ? liveStrike : (hasStrike ? manualStrike : 0);
  const distance = hasStrike ? price - strikePrice : 0;
  const secondsLeft = Number.isFinite(Number(kalshiMarket?.seconds_remaining)) ? Number(kalshiMarket.seconds_remaining) : 0;
  const kalshiSide = kalshiPrediction?.available ? kalshiPrediction.side : "WAIT";
  const kalshiConfirmed = kalshiPrediction?.available ? kalshiPrediction.confirmed_side : "WAIT";
  const flipRisk = Number(engineState?.flip_risk ?? 0);
  const flipLevel = engineState?.flip_risk_level || "ENGINE OFFLINE";
  const flipWarning = engineState?.flip_warning || "Waiting for Python engine connection";
  const settlementPressure = kalshiPrediction?.available && Number.isFinite(Number(kalshiPrediction.opposing_pressure)) ? Math.round(Number(kalshiPrediction.opposing_pressure) * 100) : null;
  const settlementConfidence = kalshiPrediction?.available && Number.isFinite(Number(kalshiPrediction.confidence_index)) ? Number(kalshiPrediction.confidence_index) : null;
  const predictionConviction = engineState?.prediction_conviction || null;
  const settlementDecay = kalshiPrediction?.available && Number.isFinite(Number(kalshiPrediction.confidence_decay)) ? Number(kalshiPrediction.confidence_decay) : null;
  const settlementWarning = kalshiPrediction?.reversal_warning || "Waiting for settlement prediction";
  const settlementStatus = kalshiPrediction?.stability_status || "WAITING";
  const settlementCandidate = kalshiPrediction?.candidate_side || null;
  const settlementSamples = Number(kalshiPrediction?.candidate_samples || 0);
  const currentPrice = price || Number(kalshiPrediction?.spot_price || 0);
  const minutesLeft = Math.floor(secondsLeft / 60);
  const secondsRemainder = secondsLeft % 60;
  const atr = current.ready ? Number(current.atr || 0) : 0;
  const estimatedMove = kalshiPrediction?.available ? Number(kalshiPrediction.expected_remaining_move || 0) : 0;
  const cushionRatio = estimatedMove ? Math.abs(distance) / estimatedMove : 0;
  const sealChecks = [
    { label: "Live Kalshi strike", passed: hasLiveStrike, detail: hasLiveStrike ? "Active contract target synced" : "Waiting for active published target" },
    { label: "Strike-aware confirmation", passed: kalshiConfirmed !== "WAIT", detail: kalshiConfirmed !== "WAIT" ? kalshiConfirmed + " confirmed by prediction engine" : "Prediction confirmation is WAIT" },
    { label: "Prediction agreement", passed: kalshiConfirmed !== "WAIT" && kalshiConfirmed === kalshiSide, detail: kalshiConfirmed !== "WAIT" && kalshiConfirmed === kalshiSide ? "Primary and confirmed sides agree" : "Primary and confirmed sides disagree" },
    { label: "No technical conflict", passed: !signal.conflict, detail: !signal.conflict ? "No active conflict flag" : "Conflicting evidence is withholding the seal" },
    { label: "Strike cushion ≥ 0.5× move", passed: cushionRatio >= 0.5, detail: estimatedMove ? (cushionRatio * 100).toFixed(0) + "% of estimated remaining move" : "Expected movement estimate unavailable" }
  ];
  const seal = sealChecks.every(check => check.passed);
  const chartRows = history[chartTf === "1m" ? "60" : chartTf === "3m" ? "180" : chartTf === "5m" ? "300" : chartTf === "15m" ? "900" : "3600"] || [];
  const chartBars = chartRows.slice(-48);
  const chartPriceAction = priceAction?.timeframes?.[chartTf] || {};
  const chartSwingSupport = chartPriceAction.support?.price != null ? Number(chartPriceAction.support.price) : null;
  const chartSwingResistance = chartPriceAction.resistance?.price != null ? Number(chartPriceAction.resistance.price) : null;
  const chartVwap = Number(spotPressure?.anchored_vwap || 0);
  const chartIndicators = engineState?.chart_indicators?.[chartTf] || {};
  const chartEma9 = chartIndicators.ema9 || [];
  const chartEma21 = chartIndicators.ema21 || [];
  const chartEma50 = chartIndicators.ema50 || [];
  const chartRsi = chartIndicators.rsi14 || [];
  const chartMacd = chartIndicators.macd || [];
  const chartMacdSignal = chartIndicators.macd_signal || [];
  const chartMacdHistogram = chartIndicators.macd_histogram || [];
  const volumeMax = Math.max(1,...chartBars.map(bar=>Number(bar.volume||0)));
  const chartX = index => 34 + (index / Math.max(chartBars.length - 1, 1)) * 726;
  const rsiPoints = chartRsi.map((v,i)=>v==null?null:chartX(i)+","+(150-Number(v)*1.4)).filter(Boolean).join(" ");
  const macdAbs = Math.max(1e-9,...chartMacd.map(v=>Math.abs(Number(v||0))),...chartMacdSignal.map(v=>Math.abs(Number(v||0))),...chartMacdHistogram.map(v=>Math.abs(Number(v||0))));
  const macdY = v=>75-(Number(v||0)/macdAbs)*62;
  const macdPoints = values=>values.map((v,i)=>chartX(i)+","+macdY(v)).join(" ");
  const swingMarkers = chartBars.map((bar,i,a)=>{if(i<2||i>a.length-3)return null;const h=a.slice(i-2,i+3).map(x=>Number(x.high)),l=a.slice(i-2,i+3).map(x=>Number(x.low));return {i,high:Number(bar.high)===Math.max(...h)&&h.filter(x=>x===Number(bar.high)).length===1,low:Number(bar.low)===Math.min(...l)&&l.filter(x=>x===Number(bar.low)).length===1};}).filter(Boolean);
  const forecastSide = marketPath?.available && ["UP", "DOWN"].includes(marketPath.side) ? marketPath.side : "WAIT";
  const forecastDirection = forecastSide === "UP" ? 1 : forecastSide === "DOWN" ? -1 : 0;
  const forecastFrame = frames[chartTf] || oneMinute;
  const forecastAtr = Number(forecastFrame?.atr || oneMinute?.atr || 0);
  const zoneAtr = Math.max(forecastAtr*0.22,currentPrice*0.00008);
  const forecastDistance = forecastDirection && currentPrice ? Math.max(forecastAtr * 1.65, currentPrice * 0.00018) : 0;
  const forecastXs = [760, 855, 950, 1055, 1160];
  const forecastPrimary = forecastDirection ? forecastXs.map((x, i) => ({ x, price: currentPrice + forecastDirection * forecastDistance * [0, 0.22, 0.52, 0.88, 1.12][i] })) : [];
  const forecastAlternative = forecastDirection ? forecastXs.map((x, i) => ({ x, price: currentPrice - forecastDirection * forecastDistance * [0, 0.16, 0.34, 0.52, 0.68][i] })) : [];
  const invalidationPrice = forecastDirection > 0
    ? (chartSwingSupport ?? (chartBars.length ? Math.min(...chartBars.slice(-8).map(bar => Number(bar.low))) - forecastAtr * 0.35 : null))
    : forecastDirection < 0
      ? (chartSwingResistance ?? (chartBars.length ? Math.max(...chartBars.slice(-8).map(bar => Number(bar.high))) + forecastAtr * 0.35 : null))
      : null;
  const chartValues = [
    ...chartBars.flatMap(x => [Number(x.low), Number(x.high), Number(x.open), Number(x.close)]),
    ...(hasLiveStrike ? [strikePrice] : []),
    ...(chartSwingSupport != null && Number.isFinite(chartSwingSupport) ? [chartSwingSupport] : []),
    ...(chartSwingResistance != null && Number.isFinite(chartSwingResistance) ? [chartSwingResistance] : []),
    ...(chartVwap > 0 ? [chartVwap] : []),
    ...forecastPrimary.map(point => point.price),
    ...forecastAlternative.map(point => point.price),
    ...(invalidationPrice != null && Number.isFinite(invalidationPrice) ? [invalidationPrice] : [])
  ];
  const chartMin = chartValues.length ? Math.min(...chartValues) : 0;
  const chartMax = chartValues.length ? Math.max(...chartValues) : 1;
  const chartY = value => 316 - ((value - chartMin) / (chartMax - chartMin || 1)) * 280;

  const chartLinePoints = values => values.slice(-chartBars.length).map((value, index) => `${chartX(index)},${chartY(value)}`).join(" ");
  const forecastPoints = points => points.map(point => `${point.x},${chartY(point.price)}`).join(" ");
  const candleWidth = Math.max(5, Math.min(17, 726 / Math.max(chartBars.length, 1) * 0.66));
  const freshness = lastTick ? Math.max(0,Math.floor((stamp - lastTick) / 1000)) : null;
  const entry = price || 0;
  const stop = atr && confirmedDirection !== "WAIT" ? entry + (confirmedDirection === "UP" ? -1 : 1) * atr * 1.25 : 0;
  const target = atr && confirmedDirection !== "WAIT" ? entry + (confirmedDirection === "UP" ? 1 : -1) * atr * 1.8 : 0;
  const technical = engineState?.frames?.["15m"] || current;
  const technicalReady = Boolean(technical?.ready);
  const technicalStructure = typeof technical?.structure === "object" ? technical.structure.label : technical?.structure;
  const liveFlow = engineState?.flow;
  const liveBook = engineState?.order_book;
  const liveExchanges = engineState?.exchanges;
  const liveDerivatives = engineState?.derivatives;
  const emaStack = technicalReady && technical.ema9 != null && technical.ema21 != null && technical.ema50 != null
    ? (technical.ema9 > technical.ema21 && technical.ema21 > technical.ema50 ? "BULLISH STACK" : technical.ema9 < technical.ema21 && technical.ema21 < technical.ema50 ? "BEARISH STACK" : "MIXED STACK")
    : technicalReady ? (technical.ema_trend > 0 ? "BULLISH STACK" : technical.ema_trend < 0 ? "BEARISH STACK" : "MIXED STACK") : "WARMING UP";
  const vwapDistance = technicalReady && technical.vwap != null && technical.close != null ? technical.close - technical.vwap : null;
  const bbPosition = technicalReady && technical.bb_upper != null && technical.bb_lower != null
    ? technical.close > technical.bb_upper ? "ABOVE UPPER BAND" : technical.close < technical.bb_lower ? "BELOW LOWER BAND" : "INSIDE BANDS"
    : "UNAVAILABLE";
  const reasoningDirection = kalshiSide === "ABOVE" ? 1 : kalshiSide === "BELOW" ? -1 : lean === "UP" ? 1 : lean === "DOWN" ? -1 : 0;
  const reasoningFactors = Array.isArray(engineState?.supporting_evidence) ? engineState.supporting_evidence : [];
  const reasoningSupporting = reasoningFactors.filter(item => Number(item.score) * reasoningDirection > 0.08)
    .sort((a,b) => Math.abs(Number(b.score)) - Math.abs(Number(a.score))).slice(0,3);
  const reasoningOpposing = reasoningFactors.filter(item => Number(item.score) * reasoningDirection < -0.08)
    .sort((a,b) => Math.abs(Number(b.score)) - Math.abs(Number(a.score))).slice(0,2);

  return (
    <main className="shell">
      <header>
        <div className="brand"><i /><span>BTC INTELLIGENCE<small>PRO · LIVE MARKET INTELLIGENCE</small></span></div>
        <div className="connection"><b className={connection === "live" ? "on" : "off"}>{connection === "live" ? "● LIVE FEED" : "● " + connection.toUpperCase()}</b><small>{freshness == null ? "Awaiting tick" : freshness + "s ago"}</small><button onClick={() => loadHistory()} aria-label="Refresh market data"><RefreshCw size={16} /></button></div>
      </header>
      <nav className="department-nav" aria-label="Intelligence departments">
        <a href="#command-center">MARKET</a><a href="#live-candle-chart">CHART</a><a href="#prediction-deck">DECISIONS</a><a href="#tug-of-war">SPOT FLOW</a><a href="#chart-diagnostics">DIAGNOSTICS</a><a href="#contracts">EXECUTION</a><a href="#performance">ROUND LOG</a>
      </nav>

      <div className="hero" id="command-center" style={{ gridTemplateColumns: "1fr" }}>
        <section className="panel price">
          <label>BTC / USD · {engineState?.price_source || "WAITING FOR SPOT FEED"}</label>
          <h1>{price ? money(price) : loading ? "Connecting…" : "Feed unavailable"}</h1>
          <div className="stats">
            <div><small>{hasLiveStrike ? "LIVE KALSHI TARGET" : "KALSHI TARGET · FALLBACK"}</small><b>{hasStrike ? money(strikePrice) : "Waiting for Kalshi…"}</b>{!hasLiveStrike && <input value={strike} onChange={e => setStrike(e.target.value)} placeholder="Manual fallback strike" inputMode="decimal" />}</div>
            <div><small>DISTANCE TO STRIKE</small><b className={distance >= 0 ? "green" : "red"}>{hasStrike ? money(distance) : "—"}</b></div>
            <div><small>ROUND TIME LEFT</small><b>{String(minutesLeft).padStart(2, "0")}:{String(secondsRemainder).padStart(2, "0")}</b></div>
          </div>
          <nav>{["1m", "3m", "5m", "15m", "1h"].map(tf => <button key={tf} className={chartTf === tf ? "selected" : ""} onClick={() => setChartTf(tf)}>{tf}</button>)}</nav>
          <p className="feed"><Wifi size={13} /> {engineState?.price_source || "Exchange"} BTC spot · Kalshi target {hasLiveStrike ? "AUTO-SYNCED" : "NOT YET AVAILABLE"} · {rows.length} one-minute candles</p>
        </section>

      </div>

      

        


<section className="panel candle-workspace" id="live-candle-chart">
        <div className="heading chart-workspace-head">
          <div><label>LIVE BTC CANDLE MAP · {chartTf.toUpperCase()}</label><small>PRICE ACTION + INDICATORS + FORWARD SCENARIO</small></div>
          <div className="forecast-state"><b className={forecastSide === "UP" ? "green" : forecastSide === "DOWN" ? "red" : "gold"}>{forecastSide === "WAIT" ? "FORECAST WAITING" : forecastSide + " PATH"}</b><small>{marketPath?.available ? "PATH STRENGTH " + marketPath.strength_index + "/100" : "AWAITING LIVE PATH ENGINE"}</small></div>
        </div>
        <div className="chart">
          <div className="charthead"><label>BTC CANDLESTICKS · {chartTf.toUpperCase()}</label><span>{chartBars.length} bars · forecast extends from latest candle</span></div>
          <svg className="indicator-chart" viewBox="0 0 1200 360" role="img" aria-label="Expanded BTC candlestick chart with EMA overlays and forecast paths from the latest candle" preserveAspectRatio="none">
            {[80,160,240].map(y => <line key={y} x1="0" x2="1200" y1={y} y2={y} stroke="#3a3022" strokeDasharray="5 8" />)}
            <rect x="775" y="18" width="410" height="326" fill="#d6a64b" opacity=".035" />
            <line x1="775" x2="775" y1="18" y2="344" stroke="#80602d" strokeDasharray="4 6" />
            <text x="790" y="31" fill="#c6a66c" fontSize="11" fontWeight="700">PROJECTED PATH · NOT ACTUAL CANDLES</text>
            {chartBars.map((bar, i) => {
              const x = chartX(i);
              const rising = Number(bar.close) >= Number(bar.open);
              const top = chartY(Math.max(Number(bar.open), Number(bar.close)));
              const bottom = chartY(Math.min(Number(bar.open), Number(bar.close)));
              const color = rising ? "#45e6bd" : "#ff527c";
              return <g key={bar.time + "-" + i}><line x1={x} x2={x} y1={chartY(Number(bar.high))} y2={chartY(Number(bar.low))} stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" /><rect x={x - candleWidth / 2} y={top} width={candleWidth} height={Math.max(3, bottom - top)} fill={color} stroke={color} strokeWidth="1" vectorEffect="non-scaling-stroke" /></g>;
            })}
            {swingMarkers.map(m=>m.high?<g key={"sh"+m.i}><circle cx={chartX(m.i)} cy={chartY(Number(chartBars[m.i].high))-7} r="3.5" fill="#ff9a7a"/><text x={chartX(m.i)} y={chartY(Number(chartBars[m.i].high))-13} fill="#ff9a7a" fontSize="9">SH</text></g>:m.low?<g key={"sl"+m.i}><circle cx={chartX(m.i)} cy={chartY(Number(chartBars[m.i].low))+7} r="3.5" fill="#57c7a5"/><text x={chartX(m.i)} y={chartY(Number(chartBars[m.i].low))+19} fill="#57c7a5" fontSize="9">SL</text></g>:null)}
            {chartBars.length > 1 && <>
              <polyline points={chartLinePoints(chartEma9)} fill="none" stroke="#45e6bd" strokeWidth="2" vectorEffect="non-scaling-stroke" />
              <polyline points={chartLinePoints(chartEma21)} fill="none" stroke="#f3c66b" strokeWidth="2" vectorEffect="non-scaling-stroke" />
              <polyline points={chartLinePoints(chartEma50)} fill="none" stroke="#a78bfa" strokeWidth="2" vectorEffect="non-scaling-stroke" />
            </>}
            {hasLiveStrike && <><line x1="0" x2="1185" y1={chartY(strikePrice)} y2={chartY(strikePrice)} stroke="#ffc857" strokeWidth="2" strokeDasharray="9 6" vectorEffect="non-scaling-stroke" /><text x="12" y={Math.max(14, chartY(strikePrice)-7)} fill="#ffc857" fontSize="12" fontWeight="700">KALSHI STRIKE · {money(strikePrice)}</text></>}
            {chartSwingResistance != null && Number.isFinite(chartSwingResistance) && <><rect x="0" y={chartY(chartSwingResistance+zoneAtr)} width="1185" height={Math.max(12,chartY(chartSwingResistance-zoneAtr)-chartY(chartSwingResistance+zoneAtr))} fill="#ff9a7a" opacity=".16"/><line x1="0" x2="1185" y1={chartY(chartSwingResistance)} y2={chartY(chartSwingResistance)} stroke="#ff9a7a" strokeWidth="1.8" strokeDasharray="5 6"/><text x="12" y={Math.max(14,chartY(chartSwingResistance)-6)} fill="#ff9a7a" fontSize="11">RESISTANCE ZONE · {money(chartSwingResistance)}</text></>}
            {chartSwingSupport != null && Number.isFinite(chartSwingSupport) && <><rect x="0" y={chartY(chartSwingSupport+zoneAtr)} width="1185" height={Math.max(12,chartY(chartSwingSupport-zoneAtr)-chartY(chartSwingSupport+zoneAtr))} fill="#57c7a5" opacity=".16"/><line x1="0" x2="1185" y1={chartY(chartSwingSupport)} y2={chartY(chartSwingSupport)} stroke="#57c7a5" strokeWidth="1.8" strokeDasharray="5 6"/><text x="12" y={Math.min(340,chartY(chartSwingSupport)+14)} fill="#57c7a5" fontSize="11">SUPPORT ZONE · {money(chartSwingSupport)}</text></>}
            {chartVwap > 0 && chartVwap >= chartMin && chartVwap <= chartMax && <><line x1="0" x2="1185" y1={chartY(chartVwap)} y2={chartY(chartVwap)} stroke="#d28cff" strokeWidth="1.8" strokeDasharray="3 5" vectorEffect="non-scaling-stroke" /><text x="12" y={Math.max(14,chartY(chartVwap)-6)} fill="#d28cff" fontSize="11">ROUND VWAP · {money(chartVwap)}</text></>}
            {forecastSide !== "WAIT" && <>
              <polyline points={forecastPoints(forecastAlternative)} fill="none" stroke="#e0b85d" strokeWidth="2.5" strokeDasharray="7 7" vectorEffect="non-scaling-stroke" />
              <polyline points={forecastPoints(forecastPrimary)} fill="none" stroke={forecastDirection > 0 ? "#45e6bd" : "#ff6685"} strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
              {forecastPrimary.slice(1).map((point,i)=><circle key={"forecast-dot-"+i} cx={point.x} cy={chartY(point.price)} r={i===3?5:3.5} fill={forecastDirection>0?"#45e6bd":"#ff6685"} stroke="#090806" strokeWidth="1.5" />)}
              <text x="1165" y={Math.max(48,Math.min(330,chartY(forecastPrimary[4].price)-10))} textAnchor="end" fill={forecastDirection>0?"#45e6bd":"#ff6685"} fontSize="13" fontWeight="800">PRIMARY {forecastSide}</text>
              <text x="1165" y={Math.max(62,Math.min(344,chartY(forecastAlternative[4].price)+16))} textAnchor="end" fill="#e0b85d" fontSize="10" fontWeight="700">ALTERNATE</text>
            </>}
            {invalidationPrice != null && Number.isFinite(invalidationPrice) && forecastSide !== "WAIT" && <><line x1="760" x2="1185" y1={chartY(invalidationPrice)} y2={chartY(invalidationPrice)} stroke="#ff9a7a" strokeWidth="2" strokeDasharray="3 6" vectorEffect="non-scaling-stroke" /><text x="1165" y={Math.max(14,Math.min(340,chartY(invalidationPrice)-7))} textAnchor="end" fill="#ff9a7a" fontSize="11" fontWeight="700">INVALIDATION · {money(invalidationPrice)}</text></>}
            <text x="34" y="352" fill="#a89a7d" fontSize="10">HISTORICAL PRICE</text>
            <text x="790" y="352" fill="#a89a7d" fontSize="10">FUTURE SCENARIO SPACE →</text>
          </svg>
          <div className="indicator-legend"><span className="price-line">OHLC CANDLES</span><span className="ema9-line">EMA 9</span><span className="ema21-line">EMA 21</span><span className="ema50-line">EMA 50</span><span style={{color:"#ffc857"}}>KALSHI STRIKE</span><span style={{color:"#ff9a7a"}}>INVALIDATION / RESISTANCE</span><span style={{color:"#57c7a5"}}>SUPPORT ZONE</span><span style={{color:"#d28cff"}}>ROUND VWAP</span><span style={{color:"#e0b85d"}}>ALTERNATE PATH</span></div>
          <div style={{marginTop:14,display:"grid",gridTemplateColumns:"1fr",gap:10}}>
            <div style={{background:"#100e0b",border:"1px solid #3a3022",borderRadius:10,padding:"8px 10px"}}><div className="charthead"><label>VOLUME · PER CANDLE</label><span>Green = up · red = down</span></div><svg viewBox="0 0 900 76" aria-label="Volume histogram" style={{width:"100%",height:76,display:"block"}}>{chartBars.map((bar,i)=>{const h=Number(bar.volume||0)/volumeMax*58;return <rect key={"v"+i} x={chartX(i)-Math.max(2,candleWidth/2)} y={68-h} width={Math.max(3,candleWidth)} height={h} fill={Number(bar.close)>=Number(bar.open)?"#45e6bd":"#ff527c"} opacity=".78"/>;})}</svg></div>
            <div style={{background:"#100e0b",border:"1px solid #3a3022",borderRadius:10,padding:"8px 10px"}}><div className="charthead"><label>RSI · 14</label><span>{chartRsi.length&&chartRsi[chartRsi.length-1]!=null?"Latest "+Number(chartRsi[chartRsi.length-1]).toFixed(1):"Warming up"}</span></div><svg viewBox="0 0 900 160" aria-label="RSI 14" style={{width:"100%",height:110,display:"block"}}>{[30,50,70].map(v=><g key={"r"+v}><line x1="0" x2="900" y1={150-v*1.4} y2={150-v*1.4} stroke="#80602d" strokeDasharray="4 6"/><text x="4" y={146-v*1.4} fill="#a89a7d" fontSize="10">{v}</text></g>)}<polyline points={rsiPoints} fill="none" stroke="#d6a64b" strokeWidth="2.5"/></svg></div>
            <div style={{background:"#100e0b",border:"1px solid #3a3022",borderRadius:10,padding:"8px 10px"}}><div className="charthead"><label>MACD · 12 / 26 / 9</label><span>Histogram + MACD / signal lines</span></div><svg viewBox="0 0 900 150" aria-label="MACD" style={{width:"100%",height:110,display:"block"}}><line x1="0" x2="900" y1="75" y2="75" stroke="#514735" strokeDasharray="4 6"/>{chartMacdHistogram.map((v,i)=>{const h=Number(v||0)/macdAbs*60;return <rect key={"mh"+i} x={chartX(i)-Math.max(2,candleWidth/2)} y={75-Math.max(0,h)} width={Math.max(3,candleWidth)} height={Math.max(1,Math.abs(h))} fill={Number(v)>=0?"#45e6bd":"#ff527c"} opacity=".72"/>;})}<polyline points={macdPoints(chartMacd)} fill="none" stroke="#d6a64b" strokeWidth="2"/><polyline points={macdPoints(chartMacdSignal)} fill="none" stroke="#a78bfa" strokeWidth="2"/></svg></div>
          </div>
          <div className="chartstats"><span>LAST CANDLE <b>{chartBars.length ? money(chartBars[chartBars.length-1].close) : "—"}</b></span><span>FORECAST TARGET <b>{forecastSide !== "WAIT" ? money(forecastPrimary[4].price) : "WAITING FOR ALIGNMENT"}</b></span><span>PATH STRENGTH <b>{forecastSide !== "WAIT" ? marketPath.strength_index + "/100 · EVIDENCE INDEX" : "—"}</b></span><span>INVALIDATION <b>{invalidationPrice != null && forecastSide !== "WAIT" ? money(invalidationPrice) : "—"}</b></span></div>
          <p className="chart-forecast-note">{forecastSide === "WAIT" ? "The engine is not forcing a direction. Forecast paths appear when the live 1m-led path engine has a directional read." : "Forecast begins at the latest actual candle. Solid path = leading scenario; dashed path = alternate opposing scenario. The invalidation line is a structural warning level, not a guaranteed stop or price prediction."}</p>
        </div>
      </section>

      <section className="panel tug-panel" id="tug-of-war">
          <div className="heading"><div><label>BTC SPOT BUYERS VS SELLERS · TUG OF WAR</label><small>REAL AGGRESSOR TRADES · SPOT ONLY · NO KALSHI CONTRACTS OR PERPETUALS</small></div><small>{spotPressure?.venues_live ?? 0}/{spotPressure?.venues_total ?? 5} FEEDS LIVE</small></div>
          <div className="tug-grid">
            {[
              {key:"immediate",title:"IMMEDIATE PRESSURE",range:"15s · 30s · 1m",d:spotPressure?.groups?.immediate},
              {key:"short_term",title:"SHORT-TERM PRESSURE",range:"3m · 5m",d:spotPressure?.groups?.short_term},
              {key:"round",title:"ROUND PRESSURE",range:"10m · 15m",d:spotPressure?.groups?.round}
            ].map(group => {
              const d=group.d || {};
              const buy=d.available && d.buy_percent != null ? Number(d.buy_percent) : null;
              const sell=d.available && d.sell_percent != null ? Number(d.sell_percent) : null;
              return <div className="tug-card" key={group.key}>
                <div className="tug-card-head"><b>{group.title}</b><strong className={buy == null ? "gold" : buy > 55 ? "green" : buy < 45 ? "red" : "gold"}>{buy == null ? "WAITING" : buy.toFixed(1)+"% BUY"}</strong></div>
                <small className="tug-range">{group.range}</small>
                <div className="tug-bar"><i style={{width:(buy == null ? 50 : buy)+"%"}} /></div>
                <div className="tug-sides"><span className="green">BUY {buy == null ? "—" : buy.toFixed(1)+"%"}</span><span className="red">SELL {sell == null ? "—" : sell.toFixed(1)+"%"}</span></div>
                <div className="tug-amounts"><div><small>BUY NOTIONAL</small><b>{d.available ? money(Number(d.buy_usd || 0)) : "—"}</b></div><div><small>SELL NOTIONAL</small><b>{d.available ? money(Number(d.sell_usd || 0)) : "—"}</b></div></div>
                <small className="tug-foot">{d.available ? (d.trades || 0)+" trades · "+(d.venues_live || 0)+" venues contributing" : "Waiting for classified spot trades"}</small>
              </div>;
            })}
          </div>
          <div className="tug-status">
            <span className={spotPressure?.seller_takeover ? "red" : spotPressure?.buyer_takeover ? "green" : "gold"}>{spotPressure?.seller_takeover ? "SELLERS TAKING CONTROL" : spotPressure?.buyer_takeover ? "BUYERS TAKING CONTROL" : spotPressure?.side || "WAITING FOR FLOW"}</span>
            <b>{spotPressure?.seller_takeover ? "Immediate selling is now confirmed by the short-term pressure group." : spotPressure?.buyer_takeover ? "Immediate buying is now confirmed by the short-term pressure group." : spotPressure?.acceleration || "Waiting for aligned pressure readings."}</b>
            <small className="tug-foot">IMMEDIATE BTC PRICE RESPONSE: {spotPressure?.price_reaction_immediate_bps == null ? "WAITING" : (spotPressure.price_reaction_immediate_bps > 0 ? "+" : "")+Number(spotPressure.price_reaction_immediate_bps).toFixed(2)+" bps"} · {spotPressure?.price_reaction_immediate_bps == null ? "Not enough fresh price prints" : spotPressure.price_reaction_immediate_bps < -2 ? "Selling is pushing price lower" : spotPressure.price_reaction_immediate_bps > 2 ? "Price is rising despite flow; possible absorption" : "Price is holding relatively steady; watch for absorption"}</small>
            <small className="tug-foot">ROUND CVD · COINBASE: {spotPressure?.round_cvd_available ? (Number(spotPressure.round_cvd) > 0 ? "+" : "") + Number(spotPressure.round_cvd).toFixed(4) + " BTC" : "WARMING"} · Resets with each new Kalshi round</small>
            <small className="tug-foot">LARGE SPOT PRINTS · LAST 5M · ≥$100K: {spotPressure?.large_trades ? "BUY " + money(spotPressure.large_trades.buy_usd) + " (" + spotPressure.large_trades.buy_count + ") · SELL " + money(spotPressure.large_trades.sell_usd) + " (" + spotPressure.large_trades.sell_count + ")" : "WAITING"}{spotPressure?.large_trades?.largest ? " · LARGEST " + spotPressure.large_trades.largest.side.toUpperCase() + " " + money(spotPressure.large_trades.largest.notional_usd) + " ON " + spotPressure.large_trades.largest.venue.toUpperCase() : ""}</small>
            <small className="tug-foot">FLOW / PRICE ABSORPTION: {kalshiPrediction?.spot_flow_evidence?.absorption ? "POSSIBLE ABSORPTION DETECTED · FLOW IS NOT MOVING PRICE IN ITS DIRECTION" : kalshiPrediction?.spot_flow_evidence?.price_confirmed ? "PRICE CONFIRMS AGGRESSOR FLOW" : "NO CONFIRMED ABSORPTION PATTERN"}</small>
          </div>
          <div className="tug-feeds">{Object.entries(spotPressure?.feeds || {}).map(([name,feed]) => <span key={name} className={feed.status === "LIVE" ? "green" : "muted"}>{name.toUpperCase()} · {feed.status}{feed.age_seconds != null ? " "+feed.age_seconds+"s" : ""}</span>)}</div>
          <small className="tug-disclaimer">{spotPressure?.method || "Waiting for live multi-exchange spot trade data."} This measures executed taker flow, not a guaranteed prediction.</small>
        </section>


      <section className="prediction-deck" id="prediction-deck">
        <div className="prediction-deck-heading">
          <div><span className="deck-eyebrow">DECISION ENGINE / LIVE ROUND</span><h2>Two independent reads. One market.</h2><p>Broad BTC direction and strike-specific settlement are evaluated separately. Each call carries its own challenge signals.</p></div>
          <div className="deck-round"><small>ROUND CLOCK</small><b>{String(minutesLeft).padStart(2, "0")}:{String(secondsRemainder).padStart(2, "0")}</b><span>{hasLiveStrike ? "ACTIVE KALSHI ROUND" : "WAITING FOR ACTIVE STRIKE"}</span></div>
        </div>
        <div className="prediction-columns">
          <article className="prediction-module technical-module">
            <div className="module-heading"><span>01 / MARKET DIRECTION</span><b>BTC TECHNICAL</b></div>
            <section className={"livelean " + (lean === "UP" ? "leanup" : lean === "DOWN" ? "leandown" : "leanneutral")}>
          <div className="leanmain"><div className="leanicon">{lean === "UP" ? <TrendingUp /> : lean === "DOWN" ? <TrendingDown /> : <Activity />}</div><div><label>OVERALL TECHNICAL MARKET LEAN</label><h2>{lean} <span>LEAN</span></h2><p>{leanReason}</p></div></div>
          <div className="leanmeter"><div className="leanvalue">{leanStrength}<small>/ 100 STRENGTH</small></div><div className="confidence"><i style={{ width: leanStrength + "%" }} /></div><small>{engineState ? "Broad multi-source market direction · evidence index, not probability" : "Waiting for Python multi-source engine"}</small></div>
        </section>
            <section className="panel flip-panel" id="risk-center">
        <div className="heading"><label>OVERALL TECHNICAL REVERSAL RISK · MARKET RADAR</label><small className={flipLevel === "HIGH" ? "red" : flipLevel === "ELEVATED" ? "gold" : "green"}>{flipLevel}</small></div>
        <div className="flip-grid">
          <div><strong className={flipRisk >= 70 ? "red" : flipRisk >= 42 ? "gold" : "green"}>{flipRisk}<small>/100</small></strong><span>OPPOSING PRESSURE SCORE</span><div className="flipbar"><i style={{width: flipRisk + "%"}} /></div></div>
          <div className="flip-copy"><b>{flipWarning}</b><p>{engineState ? "Measures opposing evidence against the broader technical market lean using momentum, VWAP, volume, structure, trade flow and synchronized order-book evidence. This is not the settlement-specific reversal score." : "Python engine not connected: " + (engineError || "waiting for backend response") + ". No independent local prediction is generated."}</p></div>
        </div>
        <div className="sourcechips">{(engineState?.sources_used || ["Waiting for Python engine indicators"]).map(source => <span key={source}>{source.replaceAll("_"," ")}</span>)}</div>
      </section>
          </article>
          <article className="prediction-module settlement-module">
            <div className="module-heading"><span>02 / ROUND OUTCOME</span><b>KALSHI SETTLEMENT</b></div>
            <section className="panel kalshi-outcome" id="settlement">
        <div className="heading"><label>PRIMARY PREDICTION · KALSHI BTC 15-MINUTE SETTLEMENT</label><small>{kalshiPrediction?.stability_status || (kalshiMarket?.available ? "LIVE MARKET" : "WAITING FOR MARKET")}</small></div>
        <div className="ko-grid settlement-dual-grid">
          <div className="ko-main">
            <span className="muted">PREDICTED SETTLEMENT SIDE</span>
            <strong className={kalshiSide === "ABOVE" ? "green" : kalshiSide === "BELOW" ? "red" : "gold"}>{kalshiSide}</strong>
            <small>{kalshiPrediction?.reason || kalshiMarket?.reason || "Waiting for Kalshi's active contract and published target."}</small>
          </div>
          <div className={"early-signal-card " + (earlySignal?.direction === "UP" ? "early-up" : earlySignal?.direction === "DOWN" ? "early-down" : "early-neutral")}>
            <div className="early-signal-head"><span>EARLY DIRECTIONAL SIGNAL</span><b>{earlySignal?.status || "WAITING"}</b></div>
            <strong>{earlySignal?.available ? earlySignal.direction : "—"}</strong>
            <small>{earlySignal?.available ? earlySignal.status + " · " + earlySignal.strength + "/100 evidence" : earlySignal?.reason || "Waiting for live directional evidence."}</small>
            <p>{earlySignal?.reason || "This independent signal detects emerging pressure without changing the settlement forecast."}</p>
            <div className="early-signal-foot"><span>ALIGNED GROUPS <b>{earlySignal?.aligned_groups?.length ?? "—"}</b></span><span>STRIKE LEAN <b>{earlySignal?.strike_lean_direction || "—"}</b></span></div>
          </div>
          <div className="ko-metrics">
            <div><small>OFFICIAL TARGET</small><b>{hasLiveStrike ? money(strikePrice) : "—"}</b></div>
            <div><small>LIVE SPOT</small><b>{price ? money(price) : "—"}</b></div>
            <div><small>DISTANCE</small><b className={distance >= 0 ? "green" : "red"}>{hasStrike ? money(distance) : "—"}</b></div>
            <div><small>TIME LEFT</small><b>{String(Math.floor(secondsLeft / 60)).padStart(2,"0")}:{String(secondsLeft % 60).padStart(2,"0")}</b></div>
            <div><small>EVIDENCE STRENGTH</small><b>{kalshiPrediction?.available ? kalshiPrediction.strength + "/100" : "—"}</b></div>
            <div><small>CONFIRMED SIDE</small><b>{kalshiConfirmed}</b></div>
          </div>
        </div>
        <div className="ko-foot"><span>{kalshiMarket?.ticker || "Kalshi KXBTC15M"}</span><span>{kalshiMarket?.available ? "Target refreshes automatically as each round changes" : "No strike guessed or carried over from an expired round"}</span><span>RAW SIGNAL · {kalshiPrediction?.raw_side || "—"}</span></div>
        <div className="settlement-zone-meta">
          <span>PREDICTION CONVICTION <b>{predictionConviction?.available ? predictionConviction.score + "/100 · " + predictionConviction.label : "WAITING"}</b></span>
          <span>SUPPORTING INPUTS <b>{predictionConviction?.available ? predictionConviction.supporting_inputs : "—"}</b></span>
          <span>CONFLICTING INPUTS <b>{predictionConviction?.available ? predictionConviction.opposing_inputs : "—"}</b></span>
          <span>EVIDENCE COVERAGE <b>{predictionConviction?.available ? predictionConviction.evidence_coverage_pct + "%" : "—"}</b></span>
        </div>
        <p className="muted">{predictionConviction?.meaning || "Prediction conviction is an independent evidence score, not a settlement probability."}</p>
        <div className="settlement-intelligence">
          <div className="settlement-intel-head"><b>SETTLEMENT CONFIDENCE BREAKDOWN</b><small>WEIGHTED EVIDENCE · NOT WIN PROBABILITY</small></div>
          <div className="settlement-evidence-grid">{(kalshiPrediction?.confidence_breakdown || []).map((item) => <div className="settlement-evidence" key={item.name}>
            <div><b>{item.name}</b><strong className={item.score > .08 ? "green" : item.score < -.08 ? "red" : "gold"}>{item.score > 0 ? "+" : ""}{Number(item.score).toFixed(2)}</strong></div>
            <span>{item.detail}</span><small>{Math.round(Number(item.weight || 0) * 100)}% model weight</small>
          </div>)}</div>
          <div className="settlement-zone-meta">
            <span>ADAPTIVE MOVE FACTOR <b>{kalshiPrediction?.adaptive_move_multiplier ? Number(kalshiPrediction.adaptive_move_multiplier).toFixed(2) + "×" : "—"}</b></span>
            <span>LIVE ROUND VOL WEIGHT <b>{kalshiPrediction?.realized_volatility_weight != null ? Math.round(kalshiPrediction.realized_volatility_weight * 100) + "%" : "WARMING"}</b></span>
            <span>TIMEFRAME COVERAGE <b>{kalshiPrediction?.data_coverage ? kalshiPrediction.data_coverage.ready_timeframes + "/" + (kalshiPrediction.data_coverage.total_timeframes || 5) : "—"}</b></span>
          </div>
          <p className="muted">{kalshiPrediction?.expected_move_method || "Adaptive expected-move estimate waiting for data."} · {kalshiPrediction?.benchmark_note || "Waiting for benchmark context."}</p>
        </div>
        <p className="muted">{kalshiMarket?.reason || "Spot is a live exchange proxy. Kalshi settlement uses CF Benchmarks BRTI 60-second averages; evidence strength is not a win probability."}</p>
      </section>
            <section className={"livelean strikelean " + (strikeLean?.side === "ABOVE" ? "leanup" : strikeLean?.side === "BELOW" ? "leandown" : "leanneutral")}>
          <div className="leanmain"><div className="leanicon">{strikeLean?.side === "ABOVE" ? <TrendingUp /> : strikeLean?.side === "BELOW" ? <TrendingDown /> : <Target />}</div><div><label>KALSHI STRIKE TECHNICAL LEAN{strikeLean?.stale_feed ? " · REFRESH DELAYED" : ""}</label><h2>{strikeLean?.side || "WAIT"} <span>{strikeLean?.side === "ABOVE" || strikeLean?.side === "BELOW" ? "LEAN" : ""}</span></h2><p>{strikeLean?.reason || "Waiting for a fresh active Kalshi strike and live technical data."}</p></div></div>
          <div className="leanmeter"><div className="leanvalue">{strikeLean?.available ? strikeLean.strength : "—"}<small>/ 100 STRENGTH</small></div><div className="confidence"><i style={{ width: (strikeLean?.available ? strikeLean.strength : 0) + "%" }} /></div><small>{strikeLean?.available ? "Strike-relative evidence index · not a probability" : "No fresh strike-relative reading"}</small></div>
        </section>
            <section className="panel flip-panel settlement-reversal-panel">
        <div className="heading"><label>SETTLEMENT PREDICTION REVERSAL RISK</label><small className={settlementStatus === "REVERSAL WATCH" || settlementStatus === "BIAS WEAKENING" ? "gold" : settlementStatus === "REVERSAL CONFIRMED" ? "red" : "green"}>{settlementStatus}</small></div>
        <div className="flip-grid">
          <div>
            <strong className={settlementPressure == null ? "gold" : settlementPressure >= 30 ? "red" : settlementPressure >= 16 ? "gold" : "green"}>{settlementPressure == null ? "—" : settlementPressure}<small>/100</small></strong>
            <span>OPPOSING PRESSURE AGAINST {kalshiSide === "ABOVE" ? "ABOVE" : kalshiSide === "BELOW" ? "BELOW" : "CURRENT SETTLEMENT BIAS"}</span>
            <div className="flipbar"><i style={{width: (settlementPressure == null ? 0 : settlementPressure) + "%"}} /></div>
          </div>
          <div className="flip-copy">
            <b>{settlementWarning}</b>
            <p>{kalshiPrediction?.available ? "This score is calculated specifically against the held Kalshi settlement prediction using strike position, fast momentum and broader technical evidence. It is an opposing-pressure index, not the probability that the prediction will flip." : "Waiting for an active Kalshi settlement prediction. No settlement-specific reversal score is available yet."}</p>
          </div>
        </div>
        <div className="settlement-zone-meta">
          <span>SETTLEMENT SIDE <b>{kalshiSide}</b></span>
          <span>STABILITY INDEX <b>{settlementConfidence == null ? "—" : settlementConfidence + "/100"}</b></span>
          <span>CONFIDENCE DECAY <b>{settlementDecay == null ? "—" : settlementDecay.toFixed(1) + " pts"}</b></span>
          <span>OPPOSING CANDIDATE <b>{settlementCandidate || "NONE"}</b></span>
          <span>FLIP SAMPLES <b>{settlementSamples}</b></span>
        </div>
        <p className="muted">A warning means the current settlement call is weakening; it does not change the predicted side by itself. The engine requires its reversal confirmation rules before switching the held settlement prediction. Stability index and pressure are evidence measures, not win probabilities.</p>
      </section>
          </article>
        </div>
        <div className="forecast-deck">
          <div className="forecast-deck-heading"><span>03 / WHAT HAPPENS NEXT</span><h3>Path forecast & scenario map</h3></div>
          <div className="forecast-deck-grid"><section className="panel market-path" id="market-path">
        <div className="heading"><div><label>LIVE MARKET PATH FORECAST</label><small>1m LEADS · 3m CONFIRMS · 5m CONTEXT</small></div><small>{marketPath?.available ? "LIVE CHART READ" : "WARMING UP"}</small></div>
        <div className="ko-grid">
          <div className="ko-main">
            <span className="muted">LIKELY NEXT-MOVE PRESSURE</span>
            <strong className={marketPath?.side === "UP" ? "green" : marketPath?.side === "DOWN" ? "red" : "gold"}>{marketPath?.status || "WAITING FOR CHART DATA"}</strong>
            <small>{marketPath?.reason || "Waiting for live 1m, 3m and 5m chart evidence."}</small>
          </div>
          <div className="ko-metrics">
            <div><small>PATH SIDE</small><b>{marketPath?.side || "—"}</b></div>
            <div><small>PATH STRENGTH</small><b>{marketPath?.available ? marketPath.strength_index + "/100" : "—"}</b></div>
            <div><small>ACTIVE 1m MOVE</small><b className={Number(marketPath?.active_1m_move) > 0 ? "green" : Number(marketPath?.active_1m_move) < 0 ? "red" : "gold"}>{marketPath?.active_1m_move != null ? money(marketPath.active_1m_move) : "—"}</b></div>
            <div><small>STRIKE DISTANCE</small><b>{marketPath?.distance_to_strike != null ? money(marketPath.distance_to_strike) : "—"}</b></div>
            <div><small>MOVE NEEDED</small><b>{marketPath?.estimated_remaining_move != null ? money(marketPath.estimated_remaining_move) : "—"}</b></div>
            <div><small>STRIKE RECOVERY</small><b>{marketPath?.strike_recovery_status || "—"}</b></div>
          </div>
        </div>
        <div className="evidence-grid">
          {["1m","3m","5m"].map(tf => {
            const score = marketPath?.timeframe_scores?.[tf];
            return <div className="evidence-item" key={tf}>
              <small>{tf} LIVE CHART SCORE</small>
              <b className={score > 0.10 ? "green" : score < -0.10 ? "red" : "gold"}>{score == null ? "WARMING UP" : (score > 0 ? "+" : "") + Number(score).toFixed(2)}</b>
              <span>Closed candle score: {marketPath?.completed_timeframe_scores?.[tf] == null ? "not ready" : Number(marketPath.completed_timeframe_scores[tf]).toFixed(2)}</span>
            </div>;
          })}
          <div className="evidence-item"><small>REVERSAL / THESIS CHECK</small><b className={marketPath?.thesis_status === "INVALIDATION PRESSURE" || marketPath?.thesis_status === "KALSHI / SETTLEMENT DISAGREEMENT" ? "red" : marketPath?.opposes_settlement_prediction ? "gold" : "green"}>{marketPath?.thesis_status || "WAITING"}</b><span>{marketPath?.explosive_move ? "Explosive " + marketPath.explosive_move + " move detected" : "No explosive 1m candle detected"}</span></div>
          <div className="evidence-item"><small>KALSHI RAPID REPRICING</small><b className={marketPath?.kalshi_repricing?.alert ? "gold" : "green"}>{marketPath?.kalshi_repricing?.alert ? marketPath.kalshi_repricing.side + " REPRICING ALERT" : "NO RAPID REPRICING ALERT"}</b><span>{marketPath?.kalshi_repricing?.reason || "Waiting for fresh quote history"}</span></div>
        </div>
        <div className="evidence-grid">
          {["UP","DOWN"].map(side => {
            const item = sideOpportunities?.[side];
            return <div className="evidence-item" key={side + "-opportunity"}>
              <small>{side} CONTRACT OPPORTUNITY · INDEPENDENT CHECK</small>
              <b className={item?.entry_allowed ? "green" : item?.status === "WAIT" ? "gold" : "red"}>{item?.status || "WAITING FOR FRESH QUOTES"}</b>
              <span>{item?.available ? "Ask " + cents(item.entry_ask) + " · model settlement estimate " + item.settlement_probability + "% · " + item.entry_action : item?.reason || "Quote data unavailable"}</span>
            </div>;
          })}
        </div>
        <p className="muted">Live path scores are evidence indices, not calibrated probabilities. Rapid Kalshi repricing is an alarm to re-check the chart, not proof of settlement direction. Both contract sides are evaluated separately.</p>
      </section><section className="panel scenario-panel" id="scenarios">
        <div className="heading"><div><label>MARKET PATH SCENARIOS</label><small>TRIGGERS · INVALIDATION · NEARBY LEVELS</small></div><small>{scenarios?.available ? scenarios.status : "WAITING FOR CHART DATA"}</small></div>
        <div className="scenario-summary">
          <b className={scenarios?.dominant_scenario === "UPSIDE CONTINUATION" ? "green" : scenarios?.dominant_scenario === "DOWNSIDE CONTINUATION" ? "red" : "gold"}>{scenarios?.dominant_scenario || "WAIT"}</b>
          <p>{scenarios?.summary || "The engine is waiting for synchronized chart evidence before ranking possible paths."}</p>
        </div>
        <div className="scenario-grid">
          {(scenarios?.scenarios || []).map(item => <article className={"scenario-card " + (item.state === "LEADING" ? "scenario-leading" : "")} key={item.id}>
            <div className="scenario-card-head"><b>{item.label}</b><strong>{item.index}<small>/100</small></strong></div>
            <span className={item.state === "LEADING" ? "scenario-state leading" : "scenario-state"}>{item.state}</span>
            <div className="scenario-track"><i style={{width: clamp(Number(item.index) || 0, 0, 100) + "%"}} /></div>
            <p><b>TRIGGER</b>{item.trigger}</p>
            <p><b>INVALIDATION</b>{item.invalidation}</p>
            <small>{item.evidence}</small>
          </article>)}
        </div>
        <div className="scenario-levels">
          <span>SUPPORT <b>{scenarios?.levels?.support != null ? money(scenarios.levels.support) : "—"}</b></span>
          <span>RESISTANCE <b>{scenarios?.levels?.resistance != null ? money(scenarios.levels.resistance) : "—"}</b></span>
          <span>STRIKE <b>{scenarios?.levels?.strike != null ? money(scenarios.levels.strike) : "—"}</b></span>
          <span>TIME LEFT <b>{scenarios?.time_remaining || "—"}</b></span>
        </div>
        <p className="muted">{scenarios?.note || "Scenario indices are evidence rankings, not probabilities or guarantees."}</p>
      </section></div>
        </div>
      </section>

      <section className="panel momentum-intelligence" id="momentum-intelligence">
        <div className="heading"><div><label>RSI + MACD MOMENTUM INTELLIGENCE</label><small>1m LEADS · 3m CONFIRMS · 5m CONTEXT</small></div><strong className={(engineState?.momentum_intelligence?.direction === "UP" ? "green" : engineState?.momentum_intelligence?.direction === "DOWN" ? "red" : "gold")}>{engineState?.momentum_intelligence?.available ? engineState.momentum_intelligence.direction + " · " + engineState.momentum_intelligence.strength + "/100" : "WARMING"}</strong></div>
        {engineState?.momentum_intelligence?.flow_conflict && <div className="momentum-conflict"><b>FLOW / MOMENTUM CONFLICT</b><span>{engineState.momentum_intelligence.conflict_label} · High participation is not confirming the current price momentum.</span></div>}
        <div className="momentum-intel-grid">
          {["1m","3m","5m"].map(tf => {
            const item = engineState?.momentum_intelligence?.timeframes?.[tf] || {};
            const color = item.score > 0.12 ? "green" : item.score < -0.12 ? "red" : "gold";
            return <article className="momentum-intel-card" key={tf}>
              <div className="momentum-intel-head"><b>{tf.toUpperCase()}</b><strong className={color}>{item.ready ? (item.score > 0 ? "+" : "") + Number(item.score).toFixed(2) : "WARMING"}</strong></div>
              <div className="momentum-intel-metric"><span>RSI 14</span><b className={item.rsi_state === "RISING" ? "green" : item.rsi_state === "FALLING" ? "red" : "gold"}>{item.ready ? Number(item.rsi).toFixed(1) + " · " + item.rsi_state : "—"}</b></div>
              <div className="momentum-intel-metric"><span>ORANGE · MACD</span><b>{item.ready ? Number(item.macd).toFixed(2) : "—"}</b></div>
              <div className="momentum-intel-metric"><span>PURPLE · SIGNAL</span><b>{item.ready ? Number(item.signal).toFixed(2) : "—"}</b></div>
              <div className="momentum-intel-metric"><span>LINE POSITION</span><b className={item.macd_state?.includes("BULLISH") || item.macd_state === "ABOVE SIGNAL" ? "green" : item.macd_state?.includes("BEARISH") || item.macd_state === "BELOW SIGNAL" ? "red" : "gold"}>{item.macd_state || "—"}</b></div>
              <div className="momentum-intel-metric"><span>HISTOGRAM</span><b className={item.histogram_state?.includes("IMPROVING") ? "green" : item.histogram_state?.includes("FADING") ? "red" : "gold"}>{item.histogram_state || "—"}</b></div>
            </article>;
          })}
        </div>
        <p className="muted">{engineState?.momentum_intelligence?.note || "Waiting for 1m / 3m / 5m RSI and MACD readings."} A crossover is an early clue, not a guaranteed reversal.</p>
      </section>




        <section className="panel price-action-panel" id="price-action-intelligence">
        <div className="heading"><div><label>ADVANCED PRICE ACTION INTELLIGENCE</label><small>SUPPORT / RESISTANCE · REJECTIONS · BREAKOUTS · STRUCTURE</small></div><small className={priceAction?.obstacle_nearby ? "gold" : "green"}>{priceAction?.status || "WARMING UP"}</small></div>
        <div className="reasoning-summary">
          <b className={priceAction?.direction === "UP" ? "green" : priceAction?.direction === "DOWN" ? "red" : "gold"}>{priceAction?.available ? priceAction.direction + " · " + priceAction.continuation_quality + " CONTINUATION" : "WAITING FOR CHART DATA"}</b>
          <p>{priceAction?.summary || "The engine is collecting completed candles for resistance-aware chart reading."}</p>
        </div>
        <div className="evidence-grid">
          {["1m","3m","5m","15m"].map(tf => {
            const item = priceAction?.timeframes?.[tf] || {};
            return <div className="evidence-item" key={"price-action-"+tf}>
              <small>{tf.toUpperCase()} PRICE STRUCTURE · {item.candles_read || 0} CANDLES</small>
              <b className={item.status?.includes("RESISTANCE") || item.status?.includes("SUPPORT") ? "gold" : item.continuation_score > .1 ? "green" : item.continuation_score < -.1 ? "red" : "gold"}>{item.ready ? item.status : "WARMING UP"}</b>
              <span>{item.ready ? "Resistance " + (item.resistance?.price ? money(item.resistance.price) : "—") + " · Support " + (item.support?.price ? money(item.support.price) : "—") : item.detail || "Waiting for completed candles"}</span>
              <span>{item.ready ? item.structure + " · " + item.continuation_quality + " continuation" : ""}</span>
            </div>;
          })}
        </div>
        <div className="settlement-zone-meta">
          <span>NEAREST RESISTANCE <b>{priceAction?.resistance?.price ? money(priceAction.resistance.price) : "—"}</b></span>
          <span>NEAREST SUPPORT <b>{priceAction?.support?.price ? money(priceAction.support.price) : "—"}</b></span>
          <span>UPSIDE ROOM <b>{priceAction?.upside_room != null ? money(priceAction.upside_room) : "—"}</b></span>
          <span>DOWNSIDE ROOM <b>{priceAction?.downside_room != null ? money(priceAction.downside_room) : "—"}</b></span>
        </div>
        <p className="muted">{priceAction?.prediction_impact || "DISPLAY ONLY — this diagnostic does not change the existing settlement prediction."}</p>
      </section>

      

      


      


      
 

      


      <section className="panel chart-diagnostics" id="chart-diagnostics">
        <div className="heading"><div><label>DEEP CHART DIAGNOSTICS</label><small>STRUCTURE · VOLUME · MOMENTUM · DIVERGENCE · REGIME</small></div><small>1m / 3m LEAD · 5m / 15m CONTEXT</small></div>
        <div className="diagnostic-grid">
          {["1m","3m","5m","15m"].map(tf => {
            const frame = frames[tf] || emptyFrame;
            const health = engineState?.timeframe_health?.[tf] || {};
            const rolling = frame.rolling || {};
            const structure = typeof frame.structure === "object" ? frame.structure : {};
            const divergence = frame.divergence || {};
            const pattern = frame.candle_pattern || {};
            const advanced = frame.advanced || {};
            const stoch = advanced.stochastic_rsi || {};
            const squeeze = advanced.squeeze || {};
            const diBias = Number(frame.plus_di) > Number(frame.minus_di) ? "BUYERS" : Number(frame.minus_di) > Number(frame.plus_di) ? "SELLERS" : "BALANCED";
            return <article className="diagnostic-card" key={tf}>
              <div className="diagnostic-head"><b>{tf.toUpperCase()}</b><strong className={frame.bias === "UP" ? "green" : frame.bias === "DOWN" ? "red" : "gold"}>{frame.ready ? frame.bias : (health.status || "WARMING")}</strong></div>
              <div className="diagnostic-kpis"><span>RSI <b>{frame.ready ? Number(frame.rsi).toFixed(0) : "—"}</b></span><span>ADX <b>{frame.ready ? Number(frame.adx || 0).toFixed(0) : "—"}</b></span><span>ROC <b>{frame.ready ? Number(frame.roc).toFixed(3) + "%" : "—"}</b></span></div><div className="diagnostic-row"><span>CANDLE HISTORY</span><b>{health.completed_candles ?? "—"} / {health.required_candles ?? 55} completed · {health.status || "CHECKING"}</b></div>
              <div className="diagnostic-row"><span>ROLLING 15-CANDLE READ</span><b className={rolling.direction === "UP" ? "green" : rolling.direction === "DOWN" ? "red" : "gold"}>{rolling.ready ? rolling.direction + " · " + (Number(rolling.score) > 0 ? "+" : "") + Number(rolling.score).toFixed(2) : "WARMING"}</b></div><div className="diagnostic-row"><span>SEQUENCE / FOLLOW-THROUGH</span><b>{rolling.ready ? rolling.bullish_candles + " green / " + rolling.bearish_candles + " red · " + rolling.follow_through : (health.reason || "Waiting for completed candles")}</b></div><div className="diagnostic-row"><span>MARKET STRUCTURE</span><b>{structure.label || "BUILDING"}</b></div>
              <div className="diagnostic-row"><span>STRUCTURE EVENT</span><b>{structure.event || "NONE"}</b></div>
              <div className="diagnostic-row"><span>VOLATILITY</span><b>{frame.volatility_regime || "—"}</b></div>
              <div className="diagnostic-row"><span>VOLUME RATIO</span><b>{frame.ready ? Number(frame.volume_ratio || 0).toFixed(2) + "×" : "—"}{structure.volume_confirmation ? " · CONFIRMED" : ""}</b></div>
              <div className="diagnostic-row"><span>DMI CONTROL</span><b>{frame.ready ? diBias + " · +" + Number(frame.plus_di || 0).toFixed(0) + " / −" + Number(frame.minus_di || 0).toFixed(0) : "—"}</b></div>
              <div className="diagnostic-row"><span>STOCH RSI · K / D</span><b>{stoch.available ? Number(stoch.k).toFixed(0) + " / " + Number(stoch.d).toFixed(0) + " · " + stoch.state : "WARMING"}</b></div>
              <div className="diagnostic-row"><span>KELTNER SQUEEZE</span><b>{squeeze.available ? squeeze.state : "WARMING"}</b></div>
              <div className="diagnostic-row"><span>DIVERGENCE</span><b className={Number(divergence.score) > 0 ? "green" : Number(divergence.score) < 0 ? "red" : "gold"}>{divergence.rsi && divergence.rsi !== "NONE" ? "RSI " + divergence.rsi : "RSI NONE"} · {divergence.macd && divergence.macd !== "NONE" ? "MACD " + divergence.macd : "MACD NONE"}</b></div>
              <div className="diagnostic-row"><span>CANDLE PATTERN</span><b>{pattern.pattern || "—"}</b></div>
              <p>{structure.detail || pattern.detail || "Waiting for confirmed candle and swing data."}</p>
            </article>;
          })}
        </div>
        <div className="regime-adaptation">
          <div className="regime-adaptation-head"><b>REGIME-ADAPTIVE EVIDENCE WEIGHTING</b><small>DETERMINISTIC MULTIPLIERS · NOT TRAINED PROBABILITIES</small></div>
          <div className="regime-adaptation-grid">{["1m","3m","5m","15m"].map(tf => {
            const item = engineState?.regime_adaptation?.timeframes?.[tf];
            const weights = item?.category_weights || {};
            const pct = key => weights[key] == null ? "—" : Math.round(Number(weights[key]) * 100) + "%";
            return <div className="regime-weight-card" key={"regime-"+tf}>
              <b>{tf.toUpperCase()} · {item?.regime || "WARMING"}</b>
              <span>TREND {pct("trend")} · MOMENTUM {pct("momentum")}</span>
              <span>VOLUME {pct("volume")} · STRUCTURE {pct("structure")}</span>
            </div>;
          })}</div>
        </div>
        <p className="muted">Volume confirmation requires above-baseline activity and directional candle pressure. Divergence is a warning signal, not an automatic reversal call. ADX measures trend strength, not direction.</p>
      </section>




      <section className="panel opportunity-panel" id="contracts">
        <div className="heading"><label>LIVE KALSHI CONTRACT PRICES · ENTRY ENGINE</label><small>{contractQuotes?.available && !kalshiMarket?.quote_stale ? "LIVE · REST POLL" : "WAITING FOR FRESH QUOTES"}</small></div>
        <div className="contract-quote-grid">
          <div className="contract-quote"><span>UP / YES</span><strong className="green">{cents(contractQuotes?.up_ask)}</strong><small>ASK · BID {cents(contractQuotes?.up_bid)} · SPREAD {cents(contractQuotes?.up_spread)}</small></div>
          <div className="contract-quote"><span>DOWN / NO</span><strong className="red">{cents(contractQuotes?.down_ask)}</strong><small>ASK · BID {cents(contractQuotes?.down_bid)} · SPREAD {cents(contractQuotes?.down_spread)}</small></div>
          <div className="contract-quote"><span>LAST TRADE</span><strong>{cents(kalshiMarket?.last_price_dollars)}</strong><small>MARKET VOLUME {kalshiMarket?.volume_fp ?? "—"}</small></div>
          <div className="contract-quote"><span>CONTRACT BOOK PRESSURE</span><strong>{contractQuotes?.depth_imbalance != null ? (Number(contractQuotes.depth_imbalance) * 100).toFixed(1) + "%" : "N/A"}</strong><small>UP BID DEPTH {contractQuotes?.up_depth != null ? Number(contractQuotes.up_depth).toFixed(1) : "—"} · DOWN {contractQuotes?.down_depth != null ? Number(contractQuotes.down_depth).toFixed(1) : "—"}</small></div>
        </div>
        <div className="entry-opportunity-grid">
          <div className="entry-primary">
            <span>ENTRY OPPORTUNITY</span>
            <strong className={opportunity?.side === "UP" ? "green" : opportunity?.side === "DOWN" ? "red" : "gold"}>{opportunity?.available ? opportunity.side + " · " + (opportunity.entry_action || "WAIT") : "WAIT"}</strong>
            <b>ENTRY ASK · {cents(opportunity?.entry_ask)}</b>
            <small>{opportunity?.status || opportunity?.reason || "Waiting for a directional edge and executable contract quote."}</small>
            <div className="entry-meta"><span>SETTLEMENT ESTIMATE <b>{opportunity?.available ? opportunity.settlement_probability + "%" : "—"}</b></span><span>MODEL EDGE <b>{opportunity?.available ? (opportunity.entry_edge > 0 ? "+" : "") + opportunity.entry_edge + " pts" : "—"}</b></span><span>LIVE EXIT BID <b>{opportunity?.available ? cents(opportunity.current_exit_bid) : "—"}</b></span><span>ILLUSTRATIVE P&L / CONTRACT <b>{opportunity?.available && opportunity.gross_pnl_per_contract != null ? cents(opportunity.gross_pnl_per_contract) + " · " + opportunity.gross_return_pct + "%" : "—"}</b></span></div><p className="exit-status">{opportunity?.available ? opportunity.exit_status : "EXIT MONITOR WAITING FOR LIVE QUOTES"}</p>
          </div>
          <div className="entry-targets">
            <b>ESTIMATED CONTRACT-PRICE REACH BEFORE SETTLEMENT</b>
            {opportunity?.available && <div className="entry-meta">
              <span>MODEL REACH MARKER <b>{opportunity.projected_reach_cents != null ? opportunity.projected_reach_cents + "¢" : "NO TARGET ≥20%"}</b></span>
              <span>REACH CONFIDENCE <b>{opportunity.projected_reach_confidence != null ? opportunity.projected_reach_confidence + "%" : "—"}</b></span>
              <span>BIAS CONDITION <b>{opportunity.reversal_warning || opportunity.stability_status || "—"}</b></span>
              <span>CONFIDENCE INDEX <b>{opportunity.confidence_index != null ? opportunity.confidence_index + "/100" : "—"}</b></span>
            </div>}
            {(opportunity?.targets || []).map(target => <div className="target-prob" key={target.target}>
              <div><span>{Math.round(target.target * 100)}¢ target reach</span><strong>{target.probability}%</strong></div>
              <div className="target-track"><i style={{ width: clamp(Number(target.probability) || 0, 0, 100) + "%" }} /></div>
            </div>)}
            {!opportunity?.available && <p className="muted">{opportunity?.reason || "No entry estimate until fresh Kalshi quotes and a directional prediction are available."}</p>}
          </div>
        </div>
        <div className="dual-opportunity-intel">
          <div className="settlement-intel-head"><b>INDEPENDENT UP / DOWN OPPORTUNITY MAP</b><small>TIME LEFT · TARGET PROBABILITY · ESTIMATED TIME TO TARGET</small></div>
          <div className="evidence-grid">
            {["UP","DOWN"].map(side => {
              const item = sideOpportunities?.[side];
              const targets = [60,70,75,80].map(centsTarget => {
                const found = (item?.targets || []).find(target => Math.round(Number(target.target) * 100) === centsTarget);
                return { centsTarget, found };
              });
              return <div className="evidence-item" key={side + "-time-aware-opportunity"}>
                <small>{side} CONTRACT · INDEPENDENT ESTIMATE</small>
                <b className={side === "UP" ? "green" : "red"}>{item?.available ? "ASK " + cents(item.entry_ask) + " · BID " + cents(item.current_exit_bid) : "WAITING FOR FRESH QUOTES"}</b>
                <span>{item?.available ? "Settlement estimate " + item.settlement_probability + "% · Round time left " + Math.floor(Number(item.seconds_remaining || 0)/60) + "m " + String(Number(item.seconds_remaining || 0)%60).padStart(2,"0") + "s" : item?.reason || "No current estimate."}</span>
                {targets.map(({centsTarget,found}) => <span key={centsTarget}>{centsTarget}¢ target: {found ? found.probability + "% · " + found.time_to_target_label : "— (target is at/below ask or unavailable)"}</span>)}
              </div>;
            })}
          </div>
          <p className="muted">UP and DOWN are evaluated separately. Target probabilities are uncalibrated model estimates; time-to-target is a rough volatility-scaled estimate, not a guaranteed arrival time or executable fill. You decide whether an opportunity is worth taking.</p>
        </div>
        <p className="opportunity-disclaimer">{opportunity?.method || "Waiting for the opportunity model."} Target probabilities are uncalibrated model estimates, not observed win rates or guaranteed executable quote forecasts. Fees, slippage and queue position are not included.</p>
      </section>


      
      
      

      <section className="panel reasoning-panel">
        <div className="heading"><label>PREDICTION REASONING ENGINE</label><small>{engineState ? "LIVE EVIDENCE" : "WAITING FOR ENGINE"}</small></div>
        <div className="reasoning-summary">
          <b className={reasoningDirection > 0 ? "green" : reasoningDirection < 0 ? "red" : "gold"}>{reasoningDirection > 0 ? "ABOVE / BULLISH CASE" : reasoningDirection < 0 ? "BELOW / BEARISH CASE" : "DIRECTION NOT ESTABLISHED"}</b>
          <p>{kalshiPrediction?.reason || leanReason || "Waiting for live market evidence."}</p>
        </div>
        <div className="reasoning-columns">
          <div className="reasoning-side">
            <h3>TOP SUPPORTING EVIDENCE <span>3</span></h3>
            {engineState ? (reasoningSupporting.length ? reasoningSupporting.map((item,i) => <div className="reasoning-item" key={"support-"+item.name}><b>{i+1}. {item.name}</b><small>{item.source}</small><p>{item.detail}</p></div>) : <p className="reasoning-empty">No strong directional evidence currently supports this side.</p>) : <p className="reasoning-empty">Waiting for the Python intelligence engine.</p>}
          </div>
          <div className="reasoning-side opposing">
            <h3>BIGGEST OPPOSING FACTORS <span>2</span></h3>
            {engineState ? (reasoningOpposing.length ? reasoningOpposing.map((item,i) => <div className="reasoning-item" key={"oppose-"+item.name}><b>{i+1}. {item.name}</b><small>{item.source}</small><p>{item.detail}</p></div>) : <p className="reasoning-empty">No strong opposing factor is currently registered.</p>) : <p className="reasoning-empty">Waiting for live evidence.</p>}
          </div>
        </div>
        <p className="reasoning-note">Evidence is ranked by directional alignment. These are contributing signals, not probabilities or guarantees.</p>
      </section>

      <section className={"signal " + (confirmedDirection === "UP" ? "bull" : confirmedDirection === "DOWN" ? "bear" : "neutral")}>
        <div className="heading"><label>TECHNICAL CONFIRMATION · SUPPORTING EVIDENCE</label><div className="conf">{confirmedDirection === "WAIT" ? "WAIT" : confirmedDirection}<small>{confirmedDirection === "WAIT" ? "NO CONFIRMED DIRECTION" : "MULTI-SOURCE CONFIRMATION"}</small></div></div>
        <h2>{confirmedDirection === "WAIT" ? "Bias is developing — confirmation needed" : confirmedDirection + " · " + (engineState?.reason || signal.reason)}</h2>
        <div className="indicator-groups">
          <div className="indicator-group"><div className="group-title"><b>TREND & MARKET STRUCTURE</b><small>Direction, alignment and key levels</small></div><div className="evidence-grid">
            <div className="evidence-item"><small>EMA STRUCTURE · 9 / 21 / 50</small><b className={emaStack.includes("BULLISH") ? "green" : emaStack.includes("BEARISH") ? "red" : "gold"}>{emaStack}</b><span>{technicalReady && technical.ema9 != null ? "9: " + money(technical.ema9) + " · 21: " + money(technical.ema21) + " · 50: " + money(technical.ema50) : "Waiting for engine indicator values"}</span></div>
            <div className="evidence-item"><small>VWAP POSITION</small><b className={vwapDistance > 0 ? "green" : vwapDistance < 0 ? "red" : "gold"}>{vwapDistance == null ? "—" : vwapDistance > 0 ? "ABOVE VWAP" : "BELOW VWAP"}</b><span>{vwapDistance == null ? "VWAP unavailable" : "Distance " + money(vwapDistance) + " · VWAP " + money(technical.vwap)}</span></div>
            <div className="evidence-item"><small>MARKET STRUCTURE</small><b>{technicalReady ? technicalStructure || "MIXED / FORMING" : "—"}</b><span>{technical?.structure?.swing_high ? "Swing high " + money(technical.structure.swing_high) + " · low " + money(technical.structure.swing_low) : "Swing structure confirmation"}</span></div>
            <div className="evidence-item"><small>STRIKE MAGNET / NEARBY LEVELS</small><b>{kalshiPrediction?.strike_magnet?.level || "NO NEARBY SWING LEVEL"}</b><span>{kalshiPrediction?.strike_magnet?.support ? "Support " + money(kalshiPrediction.strike_magnet.support) : "Support forming"} · {kalshiPrediction?.strike_magnet?.resistance ? "Resistance " + money(kalshiPrediction.strike_magnet.resistance) : "Resistance forming"}</span></div>
            <div className="evidence-item"><small>ADX / DIRECTIONAL MOVEMENT</small><b>{technicalReady && technical.adx != null ? Number(technical.adx).toFixed(1) + " ADX" : "WARMING UP"}</b><span>{technicalReady ? " +DI " + Number(technical.plus_di || 0).toFixed(1) + " · -DI " + Number(technical.minus_di || 0).toFixed(1) + " · " + (technical.trend_strength || "UNKNOWN") : "Requires sufficient candle history"}</span></div>
          </div></div>
          <div className="indicator-group"><div className="group-title"><b>MOMENTUM</b><small>Speed, strength and reversal clues</small></div><div className="evidence-grid">
            <div className="evidence-item"><small>MACD HISTOGRAM</small><b className={Number(technical?.macd_histogram ?? technical?.macd) > 0 ? "green" : Number(technical?.macd_histogram ?? technical?.macd) < 0 ? "red" : "gold"}>{technicalReady ? (Number(technical.macd_histogram ?? technical.macd) > 0 ? "+" : "") + Number(technical.macd_histogram ?? technical.macd).toFixed(2) : "—"}</b><span>{technicalReady ? Number(technical.macd_histogram ?? technical.macd) > 0 ? "Bullish momentum pressure" : "Bearish momentum pressure" : "Not ready"}</span></div>
            <div className="evidence-item"><small>RSI · 14</small><b className={technical?.rsi >= 55 ? "green" : technical?.rsi <= 45 ? "red" : "gold"}>{technicalReady ? Number(technical.rsi).toFixed(1) : "—"}</b><span>{technicalReady ? technical.rsi >= 70 ? "Overbought zone" : technical.rsi <= 30 ? "Oversold zone" : technical.rsi >= 55 ? "Bullish momentum regime" : technical.rsi <= 45 ? "Bearish momentum regime" : "Neutral momentum regime" : "Not ready"}</span></div>
            <div className="evidence-item"><small>CANDLE PATTERN</small><b>{technicalReady ? technical.candle_pattern?.pattern || "NONE" : "WARMING UP"}</b><span>{technical?.candle_pattern?.detail || "Pattern is context-weighted, not a standalone trigger."}</span></div>
            <div className="evidence-item"><small>MOMENTUM DIVERGENCE</small><b>{technicalReady ? "RSI " + (technical.divergence?.rsi || "NONE") + " · MACD " + (technical.divergence?.macd || "NONE") : "WARMING UP"}</b><span>Potential momentum disagreement with recent price swings; used as reversal context.</span></div>
            <div className="evidence-item"><small>STOCHASTIC RSI · K / D</small><b>{technical?.advanced?.stochastic_rsi?.available ? Number(technical.advanced.stochastic_rsi.k).toFixed(1) + " / " + Number(technical.advanced.stochastic_rsi.d).toFixed(1) : "WARMING UP"}</b><span>{technical?.advanced?.stochastic_rsi?.state || "Momentum oscillator is waiting for sufficient history."} · secondary momentum timing, not a standalone reversal.</span></div>
            <div className="evidence-item"><small>WILLIAMS %R</small><b>{technicalReady && technical.williams_r != null ? Number(technical.williams_r).toFixed(1) : "—"}</b><span>Secondary momentum context; not counted as an independent strong trigger.</span></div>
          </div></div>
          <div className="indicator-group"><div className="group-title"><b>VOLATILITY</b><small>Range, expansion and compression</small></div><div className="evidence-grid">
            <div className="evidence-item"><small>BOLLINGER BAND LOCATION</small><b>{technicalReady ? bbPosition : "—"}</b><span>{technicalReady && technical.bb_lower != null ? "Lower " + money(technical.bb_lower) + " · Upper " + money(technical.bb_upper) : "Band data unavailable"}</span></div>
            <div className="evidence-item"><small>ATR · VOLATILITY</small><b>{technicalReady ? money(technical.atr ?? technical.atrRange) : "—"}</b><span>{technicalReady ? "15-minute average true range reference" : "Waiting for volatility history"}</span></div>
            <div className="evidence-item"><small>VOLATILITY REGIME</small><b>{engineState?.volatility_intelligence?.regime || technical?.volatility_regime || "WARMING UP"}</b><span>ATR and Bollinger width classify compression versus expansion; not a directional signal.</span></div>
            <div className="evidence-item"><small>KELTNER CHANNEL SQUEEZE</small><b>{technical?.advanced?.squeeze?.available ? technical.advanced.squeeze.state : "WARMING UP"}</b><span>{technical?.advanced?.squeeze?.note || "Compression detection; a squeeze does not predict breakout direction."}</span></div>
          </div></div>
          <div className="indicator-group"><div className="group-title"><b>VOLUME, ORDER FLOW & LIQUIDITY</b><small>Actual traded pressure and available depth</small></div><div className="evidence-grid">
            <div className="evidence-item"><small>LIVE TRADE FLOW</small><b className={liveFlow?.available ? (liveFlow.delta > 0 ? "green" : liveFlow.delta < 0 ? "red" : "gold") : "gold"}>{liveFlow?.available ? "BUY " + Number(liveFlow.buy_percent).toFixed(0) + "% / SELL " + Number(liveFlow.sell_percent).toFixed(0) + "%" : "NOT AVAILABLE"}</b><span>{liveFlow?.available ? liveFlow.trades + " recent trades · aggressor side inferred" : liveFlow?.reason || "Waiting for classified exchange trades"}</span></div>
            <div className="evidence-item"><small>ORDER BOOK IMBALANCE</small><b className={liveBook?.available ? (liveBook.imbalance > 0 ? "green" : liveBook.imbalance < 0 ? "red" : "gold") : "gold"}>{liveBook?.available ? (Number(liveBook.imbalance) > 0 ? "+" : "") + (Number(liveBook.imbalance) * 100).toFixed(1) + "% BID-SIDE" : "NOT AVAILABLE"}</b><span>{liveBook?.available ? "Coinbase top-depth snapshot · " + (liveBook.source || "live book") : liveBook?.reason || "Depth is excluded until synchronized updates are available"}</span></div>
            <div className="evidence-item"><small>ROUND CUMULATIVE DELTA</small><b>{liveFlow?.round_cvd != null ? (Number(liveFlow.round_cvd) > 0 ? "+" : "") + Number(liveFlow.round_cvd).toFixed(4) + " BTC" : "WARMING UP"}</b><span>{liveFlow?.round_cvd_note || "Bounded in-memory total resets at each detected Kalshi round."}</span></div>
            <div className="evidence-item"><small>VOLUME PROFILE · POC</small><b>{liveFlow?.volume_profile?.available ? money(liveFlow.volume_profile.point_of_control) : "NOT AVAILABLE"}</b><span>{liveFlow?.volume_profile?.note || "Waiting for enough trade prints."}</span></div>
          </div></div>
          <div className="indicator-group"><div className="group-title"><b>MARKET & DERIVATIVES CONTEXT</b><small>Cross-venue pricing and futures positioning</small></div><div className="evidence-grid">
            <div className="evidence-item"><small>CROSS-EXCHANGE BASIS</small><b className={liveExchanges?.available ? (liveExchanges.basis_bps > 0 ? "green" : liveExchanges.basis_bps < 0 ? "red" : "gold") : "gold"}>{liveExchanges?.available ? (Number(liveExchanges.basis_bps) > 0 ? "+" : "") + Number(liveExchanges.basis_bps).toFixed(2) + " bps" : "NOT AVAILABLE"}</b><span>{liveExchanges?.available ? "Binance vs Coinbase price difference · context only" : "Waiting for synchronized exchange prices"}</span></div>
            <div className="evidence-item"><small>DERIVATIVES CONTEXT</small><b>{liveDerivatives?.available ? (Number(liveDerivatives.funding_rate) > 0 ? "+" : "") + (Number(liveDerivatives.funding_rate) * 100).toFixed(4) + "% FUNDING" : "NOT AVAILABLE"}</b><span>{liveDerivatives?.available ? "OI " + Number(liveDerivatives.open_interest).toLocaleString("en-US") + " · " + (liveDerivatives.price_oi_context || "building history") + " · " + (liveDerivatives.oi_change_pct == null ? "change warming" : "OI " + Number(liveDerivatives.oi_change_pct).toFixed(3) + "%") : liveDerivatives?.reason || "Funding / open-interest feed not ready"}</span></div>
            <div className="evidence-item"><small>ROUND-ANCHORED VWAP</small><b>{liveFlow?.anchored_vwap_available ? money(liveFlow.anchored_vwap) : "NOT AVAILABLE"}</b><span>Calculated from live classified trade prints since the active round opened.</span></div>
          </div></div>
        </div>
        <div className="evidence-grid extra-evidence">{(engineState?.supporting_evidence || []).slice(0,24).map((item,index)=><div className="evidence-item" key={item.name+item.source+index}><small>{item.name.toUpperCase()} · {item.source}</small><b className={item.score>0.12?"green":item.score<-.12?"red":"gold"}>{item.score>0?"+":""}{Number(item.score).toFixed(2)} EVIDENCE</b><span>{item.detail}</span></div>)}</div>
        <p className="evidence-note">This panel shows the live indicator and market evidence behind the Python engine's lean—not another timeframe-bias table. Unavailable feeds are excluded rather than estimated. Cross-exchange basis and funding remain context until enough history exists to interpret them reliably.</p>
        <p className="warning"><AlertTriangle size={15} />{(signal.conflict || engineState?.conflict) ? "Conflicting evidence detected across the live indicators or timeframes. The lean can remain visible, but confirmation is withheld while pressure disagrees." : confirmedDirection === "WAIT" ? "No confirmed setup. The all-source lean remains visible above while the engine waits for stronger alignment." : "Signal is active, but conditions can change. This is analysis, not a guaranteed outcome."}</p>{engineState?.confirmation_details && <p className="muted">CONFIRMATION CHECK · {engineState.confirmation_details.completed_timeframes?.join(" / ") || "warming"} completed candles · 5m + 15m must agree · {engineState.confirmation_details.momentum_confirmed ? "momentum confirmed" : "momentum pending"}. {engineState.confirmation_details.reason}</p>}
      </section>

      <section className="panel mtf">
        <div className="heading"><div><label>MULTI-TIMEFRAME INTELLIGENCE</label><small>EMA ALIGNMENT · RSI · MACD · ROC · MARKET STRUCTURE</small></div><small>{Object.values(frames).filter(x => x.ready).length}/4 READY</small></div>
        <div className="tablewrap"><table><thead><tr><th>TF</th><th>STRUCTURE</th><th>RSI</th><th>MACD</th><th>ROC</th><th>EMA TREND</th><th>BIAS</th></tr></thead><tbody>{Object.entries(frames).map(([tf, frame]) => <tr key={tf}><td>{tf}</td><td>{typeof frame.structure === "object" ? frame.structure.label : frame.structure}</td><td>{frame.ready ? Number(frame.rsi).toFixed(0) : "—"}</td><td className={frame.macd >= 0 ? "green" : "red"}>{frame.ready ? (frame.macd >= 0 ? "▲ +" : "▼ ") + frame.macd.toFixed(2) : "—"}</td><td>{frame.ready ? frame.roc.toFixed(3) + "%" : "—"}</td><td className={frame.ema_trend > 0 ? "green" : frame.ema_trend < 0 ? "red" : "gold"}>{frame.ready ? frame.ema_trend > 0 ? "BULL" : frame.ema_trend < 0 ? "BEAR" : "MIXED" : "—"}</td><td className={frame.bias === "UP" ? "green" : frame.bias === "DOWN" ? "red" : "gold"}>{frame.bias}</td></tr>)}</tbody></table></div>
        <p className="tablefoot">{Object.values(frames).filter(x => x.bias === "UP").length} UP · {Object.values(frames).filter(x => x.bias === "DOWN").length} DOWN · {Object.values(frames).filter(x => x.bias === "MIXED").length} MIXED · 1m/5m/15m drive the round; 1h is a higher-timeframe context filter. Adaptive weights: {Object.entries(engineState?.timeframe_weights || {}).map(([tf,w]) => tf + " " + Math.round(w*100) + "%").join(" · ") || "warming up"}</p>
      </section>

      <div className="lower">
        <section className="panel certified">
          <div className="heading"><label><ShieldCheck size={14} /> UP / DOWN SEAL</label><small>STRICT CONFIRMATION</small></div>
          <div className="sealrow"><div className={"seal " + (seal ? (kalshiConfirmed === "ABOVE" ? "upseal" : "downseal") : "")}>{seal ? kalshiConfirmed === "ABOVE" ? <ArrowUpRight /> : <ArrowDownRight /> : <Clock3 />}<b>{seal ? (kalshiConfirmed === "ABOVE" ? "UP" : "DOWN") : "WAIT"}</b></div><div className="sealcopy"><h3>{seal ? (kalshiConfirmed === "ABOVE" ? "UP" : "DOWN") + " SEAL QUALIFIED" : "No seal — conditions not met"}</h3><p>{seal ? "Python engine confirmation and current Kalshi strike-side evidence meet the display seal checks." : "A live lean is not a seal. Confirmation, no conflict and a sufficient strike cushion are required."}</p></div><b className="count">{String(minutesLeft).padStart(2, "0")}:{String(secondsRemainder).padStart(2, "0")}<small>LEFT</small></b></div>
          <div className="stats"><div><small>STRIKE</small><b>{hasStrike ? money(strikePrice) : "—"}</b></div><div><small>LIVE PRICE</small><b>{money(price)}</b></div><div><small>CUSHION</small><b>{hasStrike ? money(Math.abs(distance)) : "—"}</b></div></div>
          <div className="sealbar"><span>DOWN</span><i /><span>UP</span></div>
          <p className="sealfoot"><b className={seal ? "green" : "gold"}>{seal ? "QUALIFIED" : "NOT QUALIFIED"}</b><span>Move estimate {estimatedMove ? money(estimatedMove) : "—"}</span><span>Coverage {estimatedMove && hasStrike ? (cushionRatio * 100).toFixed(0) + "%" : "—"}</span></p>
          <div className="seal-check-list">{sealChecks.map(check => <div className="seal-check" key={check.label}><b className={check.passed ? "green" : "gold"}>{check.passed ? "PASS" : "WAIT"}</b><span>{check.label}</span><small>{check.detail}</small></div>)}</div>
           <small className="muted">Seal thresholds are provisional and have not been validated against historical Kalshi settlements.</small>
        </section>

        <section className="panel plan">
          <div className="heading"><label><Target size={14} /> SETUP MAP</label><small>LIVE REFERENCE LEVELS</small></div>
          <div className="level"><span>Reference / entry</span><b>{price ? money(entry) : "—"}</b></div>
          <div className="level"><span>Invalidation / stop reference</span><b className="red">{stop ? money(stop) : "—"}</b></div>
          <div className="level"><span>Objective reference</span><b className="green">{target ? money(target) : "—"}</b></div>
          <p className="muted">Illustrative levels use recent 15m average candle range. They are not Kalshi contract prices or personalized trade instructions.</p>
        </section>
      </div>

      <div className="lower">
        <section className="panel">
          <div className="heading"><label><Activity size={14} /> MOMENTUM & PRESSURE</label><small>CROSS-EXCHANGE SPOT AGGRESSOR FLOW</small></div>
          <div className="pressurelabels"><span className="green">BUY PRESSURE {pressure.available ? pressure.buy.toFixed(0) + "%" : "N/A"}</span><span className="red">SELL PRESSURE {pressure.available ? pressure.sell.toFixed(0) + "%" : "N/A"}</span></div>
          <div className="pressurebar"><i style={{ width: (pressure.available ? pressure.buy : 0) + "%" }} /></div>
          <div className="kv"><span>15m momentum</span><b className={current.roc >= 0 ? "green" : "red"}>{current.ready ? Number(current.roc).toFixed(3) + "%" : "—"}</b></div>
          <div className="kv"><span>1m momentum</span><b className={oneMinute.roc >= 0 ? "green" : "red"}>{oneMinute.ready ? Number(oneMinute.roc).toFixed(3) + "%" : "—"}</b></div>
          <div className="kv"><span>Latest candle trigger</span><b>{oneMinute.ready ? oneMinute.candle_pattern?.pattern || "No pattern" : "—"}</b></div>
          <small className="muted">Percentages above come from the same cross-exchange spot USD notionals used by the prediction engine. They are buy/sell shares of the weighted live windows, not candle-based estimates.</small>
        </section>
        <section className="panel evolution" id="performance">
          <div className="heading"><label>PREDICTION EVOLUTION · CURRENT ROUND</label><small>MEMORY ONLY</small></div>
          <div className="evolution-head"><b>{timelineTicker}</b><span>{timelinePoints.length}/90 samples</span></div>
          {timelinePoints.length > 1 ? <svg className="evolution-chart" viewBox="0 0 900 160" preserveAspectRatio="none" role="img" aria-label="Current round live lean strength timeline">
            {[35,75,115].map(y => <line key={y} x1="0" x2="900" y1={y} y2={y} stroke="#263449" strokeDasharray="5 7" />)}
            <polyline points={evolutionPath} fill="none" stroke="#58e8c0" strokeWidth="3" vectorEffect="non-scaling-stroke" />
          </svg> : <p className="muted">Collecting live readings. The timeline begins once the active Kalshi contract is detected.</p>}
          <div className="evolution-legend"><span>LEAN STRENGTH</span><span>FLIP RISK</span><span>PRIMARY SIDE</span></div>
          {timelinePoints.slice(-5).reverse().map((point, index) => <div className="evolution-row" key={timelineTicker + point.elapsed_seconds + index}>
            <small>{Math.floor(point.elapsed_seconds/60)}:{String(point.elapsed_seconds%60).padStart(2,"0")}</small>
            <b className={point.lean === "UP" ? "green" : point.lean === "DOWN" ? "red" : "gold"}>{point.lean} {point.strength}</b>
            <span>Flip {point.flip_risk}</span>
            <strong className={point.primary === "ABOVE" ? "green" : point.primary === "BELOW" ? "red" : "gold"}>{point.primary}</strong>
          </div>)}
          <p className="muted evolution-note">This is a temporary view of the active 15-minute round only. It resets when Kalshi publishes a new contract and is never saved as prediction history.</p>
        </section>
      </div>
      {error && <p className="error">{error}</p>}
      <footer>BTC INTELLIGENCE PRO <span>LIVE EXCHANGE DATA · PYTHON ENGINE {engineStatus.toUpperCase()}{engineError ? " · " + engineError : ""} · ANALYTICAL ONLY</span></footer>
    </main>
  );
}

export default function Home() { return <App />; }
