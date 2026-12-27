# BTC Intelligence Pro

A mobile-first BTC market intelligence dashboard inspired by the PulsarBTC workflow and independently implemented for this project.

## System architecture

See [docs/architecture.md](docs/architecture.md) for the six-department design, dashboard organization, signal boundaries and validation status.

## Current dashboard

- Live Coinbase BTC-USD ticker over WebSocket with automatic reconnect and exponential backoff.
- REST candle refresh and 1m / 3m / 5m / 15m / 1h market context.
- Live directional lean (UP or DOWN) shown before a stricter confirmed signal.
- Separate confirmed UP / DOWN / WAIT signal with timeframe conflict warnings.
- Multi-timeframe table with EMA trend, RSI, MACD, ROC, swing structure and directional bias.
- Advanced indicator pack includes Zero-Lag EMA, Supertrend, CCI, OBV, Parabolic SAR, Fibonacci retracements, Stochastic RSI, Keltner Channels and Bollinger/Keltner squeeze detection.
- Regime-adaptive evidence-family weights use volatility regime and ADX to adjust trend, momentum, volume, structure and exhaustion contributions; these are deterministic evidence multipliers, not trained probabilities.
- Automatic Kalshi BTC 15-minute active-market and strike discovery.
- Kalshi UP / DOWN bid and ask quotes, derived from the active binary order book and refreshed on a bounded polling schedule.
- Contract spread, top-five-level depth and UP-vs-DOWN order-book pressure.
- Independent UP / DOWN seal qualification.
- Separate evidence-conviction score (0–100) for the existing settlement side; it does not change settlement scoring.
- Independent UP and DOWN contract target-touch estimates with rough volatility-scaled time-to-target labels.
- Round-reset Coinbase cumulative volume delta (CVD) displayed as separate diagnostic context (not an extra settlement-model vote), plus a descriptive five-minute large-spot-print tape (≥$100K) with buyer/seller notional and largest-print context.
- Existing flow/price absorption and candle-based momentum-exhaustion warnings surfaced alongside the spot-flow dashboard.
- Reference entry, invalidation and objective levels based on recent candle range.
- Candle-volume-weighted buy/sell pressure proxy, clearly distinguished from actual aggressor-side order flow.
- Local signal snapshot history (not a verified performance record).

## Run locally

```bash
npm install
npm run dev
```

## Data and limitations

The Python engine combines Coinbase and Binance spot feeds, multi-timeframe price action, trade-flow proxies, spot order-book pressure, funding/open-interest context, and Kalshi strike positioning. Kalshi contract quotes and bid-only order-book depth are collected for the active BTC 15-minute market; asks are inferred from the opposite binary bid. The REST order book is polled, not streamed over an authenticated Kalshi WebSocket.

The entry panel compares the executable ask with a provisional settlement estimate and estimates the chance of the model-implied contract value touching 70¢ / 75¢ / 80¢ before expiry. These target probabilities are uncalibrated model estimates, not observed win rates or guaranteed executable quote forecasts. Time-to-target labels are rough volatility-scaled first-passage estimates, not guaranteed arrival times. Official CF Benchmarks BRTI settlement averages are not connected. Fees, queue position and slippage are not included. Missing or stale data is excluded and should result in WAIT rather than fabricated quotes. Historical walk-forward testing and probability calibration remain required before relying on the percentages.

## Next engineering milestones

1. Verify the feature branch with Python unit tests and a production dashboard build.
2. Validate Kalshi quote freshness, order-book parsing and 429 backoff against live rounds.
3. Record settled outcomes and run historical walk-forward calibration for settlement and target-touch probabilities.
4. Connect the official CF Benchmarks settlement reference if an authorized reliable feed is available.
5. Add additional derivatives/liquidation inputs only when reliable sources are connected.
