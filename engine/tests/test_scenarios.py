from app.scenarios import build_market_scenarios


def _frame(score, structure_score, regime="NORMAL"):
    return {
        "ready": True,
        "score": score,
        "volatility_regime": regime,
        "structure": {"score": structure_score, "swing_high": 101.0, "swing_low": 99.0}
    }


def test_scenarios_rank_bullish_path_with_multi_timeframe_confirmation():
    frames = {
        "1m": _frame(2.0, 0.8),
        "3m": _frame(2.0, 0.8),
        "5m": _frame(1.0, 0.8),
        "15m": _frame(1.0, 0.4),
    }
    path = {"available": True, "score": 0.72, "technical_score": 0.72, "timeframe_scores": {"1m": 0.8, "3m": 0.6, "5m": 0.4}}
    swings = {"nearest_support": {"price": 99.0}, "nearest_resistance": {"price": 101.0}}
    result = build_market_scenarios(frames, path, swings, 100.5, {"floor_strike": 100.0, "seconds_remaining": 240})
    assert result["dominant_scenario"] == "UPSIDE CONTINUATION"
    assert result["scenarios"][0]["trigger"].startswith("Hold above 101.00")
    assert result["scenarios"][0]["index"] > result["scenarios"][1]["index"]


def test_scenarios_favor_range_when_timeframes_conflict_and_volatility_compresses():
    frames = {
        "1m": _frame(1.0, 0.0, "COMPRESSED"),
        "3m": _frame(-1.0, 0.0, "COMPRESSED"),
        "5m": _frame(0.0, 0.0, "COMPRESSED"),
        "15m": _frame(0.0, 0.0, "NORMAL"),
    }
    path = {"available": True, "score": 0.02, "technical_score": 0.02, "timeframe_scores": {"1m": 0.7, "3m": -0.6, "5m": 0.0}}
    result = build_market_scenarios(frames, path, {}, 100.0)
    assert result["dominant_scenario"] == "RANGE / REVERSAL"
    assert result["scenarios"][2]["index"] >= result["scenarios"][0]["index"]


def test_scenarios_wait_when_live_price_or_path_is_missing():
    result = build_market_scenarios({}, {}, {}, None)
    assert result["available"] is False
    assert result["dominant_scenario"] == "WAIT"

def test_bearish_divergence_and_high_volume_selling_reduce_bullish_scenario_score():
    path = {"available": True, "score": 0.35, "technical_score": 0.35, "timeframe_scores": {"1m": 0.3, "3m": 0.3, "5m": 0.2}}
    base = {tf: _frame(1.0, 0.2) for tf in ("1m", "3m", "5m", "15m")}
    bearish = {tf: dict(frame) for tf, frame in base.items()}
    for tf in ("1m", "3m", "5m"):
        bearish[tf] = {
            **base[tf],
            "ready": True,
            "volume_ratio": 2.0,
            "candle_pressure": -0.8,
            "divergence": {"score": -0.8, "rsi": "BEARISH", "macd": "BEARISH"},
        }
    baseline = build_market_scenarios(base, path, {}, 100.0)
    adjusted = build_market_scenarios(bearish, path, {}, 100.0)
    assert adjusted["chart_evidence"]["divergence_score"] < 0
    assert adjusted["chart_evidence"]["volume_score"] < 0
    assert adjusted["scenarios"][0]["index"] < baseline["scenarios"][0]["index"]

def test_scenarios_compare_spot_flow_against_chart_only_path_not_blended_path():
    frames = {
        "1m": _frame(-0.7, -0.5),
        "3m": _frame(-0.6, -0.5),
        "5m": _frame(-0.5, -0.3),
        "15m": _frame(-0.4, -0.2),
    }
    path = {
        "available": True,
        "side": "UP",
        "score": 0.75,
        "technical_score": -0.75,
        "timeframe_scores": {"1m": -0.7, "3m": -0.6, "5m": -0.5},
    }
    flow = {"available": True, "score": 0.9, "delta": 0.36}
    result = build_market_scenarios(frames, path, {}, 100.0, flow=flow)
    assert result["chart_evidence"]["spot_flow_conflict"] is True
    assert result["status"] == "FLOW / CHART DISAGREEMENT"
    assert result["dominant_scenario"] == "RANGE / REVERSAL"
