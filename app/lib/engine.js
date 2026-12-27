// Deterministic indicator and multi-timeframe signal engine.
// Confidence is deliberately not presented as a probability; calibration requires settled outcomes.
export const TIMEFRAMES = [
  { key: "1m", seconds: 60, weight: 0.15 },
  { key: "5m", seconds: 300, weight: 0.25 },
  { key: "15m", seconds: 900, weight: 0.35 },
  { key: "1h", seconds: 3600, weight: 0.25 },
];

export function ema(values, period) {
  if (!values.length) return [];
  const alpha = 2 / (period + 1);
  const out = [values[0]];
  for (let i = 1; i < values.length; i++) out.push(values[i] * alpha + out[i - 1] * (1 - alpha));
  return out;
}

export function calculateRsi(values, period = 14) {
  if (values.length <= period) return 50;
  let gains = 0, losses = 0;
  for (let i = 1; i <= period; i++) {
    const change = values[i] - values[i - 1];
    gains += Math.max(0, change);
    losses += Math.max(0, -change);
  }
  let avgGain = gains / period, avgLoss = losses / period;
  for (let i = period + 1; i < values.length; i++) {
    const change = values[i] - values[i - 1];
    avgGain = (avgGain * (period - 1) + Math.max(0, change)) / period;
    avgLoss = (avgLoss * (period - 1) + Math.max(0, -change)) / period;
  }
  if (avgLoss === 0) return avgGain === 0 ? 50 : 100;
  return 100 - 100 / (1 + avgGain / avgLoss);
}

function marketStructure(rows) {
  const bars = rows.slice(-24);
  if (bars.length < 8) return { structure: "Building", trend: 0, swingHigh: null, swingLow: null };
  const highs = [], lows = [];
  for (let i = 2; i < bars.length - 2; i++) {
    if (bars[i].high > bars[i - 1].high && bars[i].high > bars[i - 2].high &&
        bars[i].high >= bars[i + 1].high && bars[i].high >= bars[i + 2].high) highs.push(bars[i].high);
    if (bars[i].low < bars[i - 1].low && bars[i].low < bars[i - 2].low &&
        bars[i].low <= bars[i + 1].low && bars[i].low <= bars[i + 2].low) lows.push(bars[i].low);
  }
  const h1 = highs.at(-1), h0 = highs.at(-2), l1 = lows.at(-1), l0 = lows.at(-2);
  if (h1 == null || h0 == null || l1 == null || l0 == null) {
    return { structure: "Range / forming", trend: 0, swingHigh: h1 ?? null, swingLow: l1 ?? null };
  }
  const up = h1 > h0 && l1 > l0, down = h1 < h0 && l1 < l0;
  return { structure: up ? "HH + HL" : down ? "LH + LL" : "Mixed swings",
    trend: up ? 1 : down ? -1 : 0, swingHigh: h1, swingLow: l1 };
}

export function analyze(rows) {
  const clean = (rows || []).filter(x => Number.isFinite(x.close) && Number.isFinite(x.high) && Number.isFinite(x.low));
  const values = clean.map(x => x.close);
  if (values.length < 55) return { ready: false, bias: "WARMING", rsi: 50, structure: "Building", score: 0, roc: 0, macd: 0, volume: 0 };
  const e9 = ema(values, 9), e21 = ema(values, 21), e50 = ema(values, 50);
  const fast = ema(values, 12), slow = ema(values, 26);
  const macdLine = values.map((_, i) => fast[i] - slow[i]);
  const signalLine = ema(macdLine, 9);
  const macd = macdLine.at(-1) - signalLine.at(-1);
  const rsi = calculateRsi(values);
  const roc = (values.at(-1) / values.at(-6) - 1) * 100;
  const structure = marketStructure(clean);
  const last = clean.at(-1);
  const prior = clean.at(-2);
  const emaTrend = e9.at(-1) > e21.at(-1) && e21.at(-1) > e50.at(-1) ? 1 :
    e9.at(-1) < e21.at(-1) && e21.at(-1) < e50.at(-1) ? -1 : 0;
  const momentum = (macd > 0 ? 1 : macd < 0 ? -1 : 0) +
    (rsi >= 55 ? 1 : rsi <= 45 ? -1 : 0) +
    (roc > 0.035 ? 1 : roc < -0.035 ? -1 : 0);
  const score = emaTrend * 2 + structure.trend * 1.5 + momentum;
  const bias = score >= 2.5 ? "UP" : score <= -2.5 ? "DOWN" : "FLAT";
  const atrRange = clean.slice(-14).reduce((sum, bar) => sum + (bar.high - bar.low), 0) / Math.min(14, clean.length);
  const candleChange = last.close - last.open;
  const volumeAvg = clean.slice(-20).reduce((s, x) => s + (x.volume || 0), 0) / 20;
  const volumeRatio = volumeAvg > 0 ? (last.volume || 0) / volumeAvg : null;
  const reversal = (prior.close < prior.open && last.close > last.open && last.close > prior.high) ? "Bullish impulse" :
    (prior.close > prior.open && last.close < last.open && last.close < prior.low) ? "Bearish impulse" : "No trigger";
  return { ready: true, bias, score, rsi, macd, roc, structure: structure.structure,
    swingHigh: structure.swingHigh, swingLow: structure.swingLow, emaTrend, atrRange,
    candleChange, volumeRatio, reversal, close: last.close };
}

export function buildSignal(frames) {
  const available = TIMEFRAMES.filter(tf => frames[tf.key]?.ready);
  if (available.length < 3) return { direction: "WAIT", strength: 0, score: 0, agreement: 0, conflict: false, reason: "Waiting for at least three complete timeframes." };
  const score = available.reduce((sum, tf) => sum + frames[tf.key].score * tf.weight, 0) /
    available.reduce((sum, tf) => sum + tf.weight, 0);
  const direction = score >= 1.15 ? "UP" : score <= -1.15 ? "DOWN" : "WAIT";
  const directional = direction === "WAIT" ? 0 : available.filter(tf => frames[tf.key].bias === direction).length;
  const conflict = (frames["1m"]?.ready && frames["5m"]?.ready &&
    frames["1m"].bias !== "FLAT" && frames["5m"].bias !== "FLAT" && frames["1m"].bias !== frames["5m"].bias) ||
    (frames["5m"]?.ready && frames["15m"]?.ready &&
    frames["5m"].bias !== "FLAT" && frames["15m"].bias !== "FLAT" && frames["5m"].bias !== frames["15m"].bias);
  const strength = direction === "WAIT" ? Math.min(49, Math.round(Math.abs(score) * 25)) :
    Math.min(95, Math.round(50 + Math.abs(score) * 9 + (directional / available.length) * 15 - (conflict ? 12 : 0)));
  return { direction, strength, score, agreement: directional, conflict,
    reason: conflict ? "Short-term and higher-timeframe direction disagree." :
      direction === "WAIT" ? "Directional evidence is mixed; no clear edge." :
      directional >= 3 ? "Multiple timeframes support the same direction." : "Directional bias is developing; confirmation is limited." };
}
