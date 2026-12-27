from app.intelligence import _regime_category_weights, frame_evidence


def _frame(adx=28, volatility="EXPANDING"):
    return {
        "ready": True,
        "close": 100.0,
        "atr": 1.2,
        "ema9": 102.0,
        "ema21": 101.0,
        "ema50": 100.5,
        "ema200": 99.0,
        "macd_histogram": 0.18,
        "rsi": 61.0,
        "roc": 0.08,
        "vwap": 99.5,
        "structure": {"score": 0.6, "label": "HH + HL", "event": "BULLISH BOS"},
        "volume_ratio": 1.7,
        "candle_pressure": 0.5,
        "bb_width_pct": 0.9 if volatility == "EXPANDING" else 0.15,
        "atr_pct": 0.25,
        "adx": adx,
        "plus_di": 26.0,
        "minus_di": 13.0,
        "trend_strength": "STRONG" if adx >= 25 else "WEAK",
        "candle_pattern": {"score": 0.4, "pattern": "BULLISH ENGULFING"},
        "divergence": {"score": 0.2, "rsi": "NONE", "macd": "NONE"},
        "williams_r": -24.0,
        "advanced": {
            "ready": True,
            "supertrend": {"score": 1.0, "direction": "UP"},
            "zlema": {"score": 1.0, "direction": "UP"},
            "cci": 110.0,
            "stochastic_rsi": {"available": True, "k": 74.0, "d": 61.0, "state": "MID-RANGE"},
            "squeeze": {"available": True, "on": False, "state": "SQUEEZE OFF"},
            "obv": {"slope": 0.5, "direction": "UP"},
            "parabolic_sar": {"score": 1.0, "direction": "UP"},
            "exhaustion": {"score": -0.1, "status": "NO STRONG EXHAUSTION",
                           "upside_risk": 10, "downside_risk": 20},
        },
        "rolling": {"ready": True, "score": 0.4, "detail": "Positive completed-candle behavior"},
    }


def test_expansion_weights_volume_and_momentum_more_than_trend():
    weights = _regime_category_weights("EXPANDING", 22)
    assert weights["volume"] > weights["trend"]
    assert weights["momentum"] > weights["trend"]
    assert weights["structure"] > 1.0


def test_compression_prioritizes_structure_over_volume():
    weights = _regime_category_weights("COMPRESSED", 16)
    assert weights["structure"] > weights["volume"]
    assert weights["momentum"] > weights["trend"]


def test_strong_trend_prioritizes_trend_and_structure():
    weights = _regime_category_weights("NORMAL", 31)
    assert weights["trend"] > weights["momentum"]
    assert weights["structure"] > weights["momentum"]


def test_frame_evidence_exposes_category_and_regime_weight_diagnostics():
    result = frame_evidence(_frame(), "1m")
    assert result is not None
    assert result["volatility_regime"] == "EXPANDING"
    assert result["category_weights"]["volume"] > result["category_weights"]["trend"]
    factors = {item["name"]: item for item in result["factors"]}
    assert factors["EMA alignment"]["category"] == "trend"
    assert factors["Volume-confirmed candle"]["category"] == "volume"
    assert factors["Volume-confirmed candle"]["regime_multiplier"] > 1.0
    assert factors["Stochastic RSI"]["category"] == "momentum"
    assert factors["Stochastic RSI"]["score"] > 0
