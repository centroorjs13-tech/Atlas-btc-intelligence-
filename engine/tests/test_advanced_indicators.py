from app.advanced_indicators import calculate_advanced


def _trend_bars():
    rows = []
    price = 100.0
    for i in range(100):
        price += 0.18 if i < 85 else 0.015
        rows.append({
            "time": i * 60,
            "open": price - 0.04,
            "high": price + (0.45 if i >= 85 else 0.12),
            "low": price - 0.10,
            "close": price,
            "volume": 100.0 if i < 85 else 45.0,
        })
    return rows


def test_advanced_chart_indicators_return_all_requested_families():
    result = calculate_advanced(_trend_bars())
    assert result["ready"] is True
    assert result["supertrend"]["direction"] in ("UP", "DOWN")
    assert result["zlema"]["direction"] in ("UP", "DOWN", "FLAT")
    assert result["cci"] is not None
    assert result["stochastic_rsi"]["available"] is True
    assert 0 <= result["stochastic_rsi"]["k"] <= 100
    assert result["keltner"]["available"] is True
    assert result["squeeze"]["state"] in ("SQUEEZE ON", "SQUEEZE OFF")
    assert result["obv"]["direction"] in ("UP", "DOWN", "FLAT")
    assert result["parabolic_sar"]["direction"] in ("UP", "DOWN")
    assert result["fibonacci"]["available"] is True
    assert "0.618" in result["fibonacci"]["levels"]
    assert 0 <= result["exhaustion"]["upside_risk"] <= 100
    assert 0 <= result["exhaustion"]["downside_risk"] <= 100


def test_advanced_indicators_wait_for_warmup():
    assert calculate_advanced(_trend_bars()[:20])["ready"] is False
