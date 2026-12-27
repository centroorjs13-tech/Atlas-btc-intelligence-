# BTC Intelligence Pro — System Architecture

## Operating principle

The dashboard is organized as six cooperating intelligence departments. Each department has one job and publishes its own evidence. The final settlement prediction may consider the departments, but it must not collapse them into one direction or silently overwrite disagreements.

## 1. Market Intelligence

**Question:** What is BTC doing on the charts?

- Reads 1m, 3m, 5m, 15m and 1h OHLCV frames.
- 1m is the immediate trigger, 3m is the confirmation layer, 5m is context, 15m describes the active round and 1h is broader context.
- Calculates EMA 9/21/50/200 structure, Zero-Lag EMA, Supertrend, VWAP, RSI, Stochastic RSI, MACD, CCI, ROC, ATR, ADX/DMI, Bollinger Bands, Keltner Channels/squeeze, OBV, Parabolic SAR, Fibonacci context, candle patterns, divergence, volume ratio and swing/liquidity structure.
- Applies deterministic regime-adaptive evidence-family multipliers: trend, momentum, volume, structure and exhaustion weights respond to volatility regime and ADX. This is rule-based adaptation, not learned performance or calibrated probability.
- Tracks support/resistance, break of structure, equal-high/equal-low pools and failed breaks.

## 2. Kalshi Strike Intelligence

**Question:** What is BTC doing relative to the active contract's strike?

- Uses the currently discovered Kalshi 15-minute market and its live strike.
- Keeps the strike-relative technical lean separate from the broad technical lean.
- Reads strike distance/recovery, round timing, live contract quotes and available order-book depth.
- Missing, stale or rate-limited contract data must be displayed as unavailable, not replaced with invented quotes or a stale strike.

## 3. Market Path Intelligence

**Question:** What is the next likely short-term path?

- Uses live 1m impulse, 3m confirmation and 5m context.
- Detects continuation pressure, explosive moves, rapid quote repricing and pressure against the current settlement thesis.
- The scenario engine ranks upside continuation, downside continuation and range/reversal.
- Every scenario has a trigger and an invalidation condition so the dashboard explains what would prove it wrong.

## 4. Settlement Intelligence

**Question:** Which side is favored at the end of this Kalshi round?

- Uses the active strike, current spot proxy, time remaining, expected movement and chart evidence.
- Reassesses continuously; stability logic filters one-candle noise but permits corroborated reversals.
- Remains separate from the overall technical lean, Kalshi strike lean and next-move scenario.
- Current spot is an exchange proxy. The official CF Benchmarks BRTI 60-second opening/closing settlement reference is not yet connected.

## 5. Contract Opportunity Intelligence

**Question:** Is either UP or DOWN contract presenting a reasonable opportunity?

- Evaluates both sides independently using current Kalshi quotes.
- Displays executable ask/bid context, spread, estimated target-touch ladder and exit monitoring.
- Evaluates UP and DOWN independently and displays target-touch probabilities alongside rough time-to-target estimates for each side.
- Exposes round-reset Coinbase CVD and a five-minute large-spot-print summary. Both are descriptive context only; CVD is not injected as an extra settlement-model vote and large-print totals are not added as a second vote to notional flow.
- Surfaces the existing flow/price absorption and multi-clue candle exhaustion diagnostics.
- Does not place trades.
- Target-touch estimates are provisional model outputs, not calibrated odds of executable fills. Fees, queue position and slippage are not fully modeled.

## 6. Risk & Performance Intelligence

**Question:** How fragile is the current thesis, and does the system actually perform?

- Shows reversal pressure, prediction stability, timeframe disagreement, quote/feed freshness and missing data.
- The current-round evolution display is an in-memory live trace, not a durable historical performance record.
- A separate 0–100 prediction-conviction score summarizes evidence agreement and data coverage without modifying settlement scoring; it is not a probability.
- Verified historical accuracy, confidence calibration, target-touch hit rates, time-to-target calibration and walk-forward validation remain a required next milestone.
- Durable performance tracking requires persistent storage; do not treat an in-memory trace as a backtest or verified win rate.

## Dashboard navigation

- **Command:** spot, active strike and round clock.
- **Chart & Path:** live candles, multi-timeframe path and chart evidence.
- **Scenarios:** upside, downside and range/reversal paths with triggers and invalidation.
- **Technical Leans:** broad technical direction and strike-relative direction side by side.
- **Settlement:** the independent ABOVE/BELOW settlement view and its evidence breakdown.
- **Contracts:** UP/DOWN quotes, target ladder and exit intelligence.
- **Risk:** broad and settlement-specific reversal pressure.
- **Performance:** current-round evolution; durable outcome tracking is not yet implemented.

## Signal semantics

- **Lean / strength / scenario index:** evidence scores, not probabilities.
- **Settlement side:** a directional model estimate, not a guarantee.
- **Target-touch percentage:** an uncalibrated model estimate until validated against recorded outcomes.
- **Seal:** a provisional rule-based qualification, not proof of a profitable trade.

No system should be described as having a verified predictive edge until it has been evaluated out of sample with recorded, correctly labeled outcomes.
