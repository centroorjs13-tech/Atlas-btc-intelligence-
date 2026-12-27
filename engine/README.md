# Python market intelligence service

FastAPI backend for BTC Intelligence Pro. The existing Next.js UI remains separate.

## Local run
1. cd engine
2. python -m venv .venv
3. Activate the environment, then run: pip install -r requirements.txt
4. Run: uvicorn app.main:app --reload --port 8000

Endpoints: /health, /api/state, and WebSocket /ws.

## Implemented foundation
- Coinbase BTC-USD WebSocket ticker and match stream.
- Binance BTCUSDT spot trades and best bid/ask feed.
- Binance public USD-M funding rate and open-interest snapshots.
- 1m / 3m / 5m / 15m / 1h context; EMA 9/21/50/200, RSI, MACD histogram, ROC, VWAP, ATR, Bollinger Bands, swing structure.
- Weighted multi-input lean, confirmed/wait state, opposing evidence and flip-risk warning.
- Feed availability and source labels.
- Active Kalshi BTC 15-minute market discovery and contract order-book polling with YES/NO bid ladders, derived binary asks, spread, and top-five-level depth imbalance.
- Stable strike prediction with a reversal-watch state and repeated-evidence switch logic.
- Entry opportunity panel with current executable ask, provisional settlement estimate, entry edge, and model-implied 70¢ / 75¢ / 80¢ target-touch estimates.

## Limitations and next validation
Kalshi public REST quotes/order-book are polled at a bounded cadence; authenticated Kalshi WebSocket streaming and Kalshi trade-tape aggressor flow are not connected. Coinbase/Binance spot are settlement proxies: official CF Benchmarks BRTI opening/closing 60-second settlement averages are not connected. Liquidation history is unavailable and excluded. The entry and target-touch probability outputs are provisional, uncalibrated model estimates; they must not be treated as measured win rates. Fees, queue position and slippage are not included. Run `python -m unittest discover -s tests` from the `engine` directory. No unavailable data is fabricated; stale/missing quotes block entry evaluation.

## Railway
Create a separate service from this same repository and set its Root Directory to /engine. Railway will use engine/Dockerfile. Set the frontend's NEXT_PUBLIC_ENGINE_URL to the backend's public HTTPS origin, then connect the UI to /api/state or /ws.
