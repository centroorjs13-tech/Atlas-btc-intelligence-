from app.rolling_candles import analyze_rolling_candles


def make_bars(closes):
    rows=[]
    for i, close in enumerate(closes):
        prior=closes[i-1] if i else close-1
        rows.append({
            "time":i*180,"open":prior,"high":max(prior,close)+0.25,
            "low":min(prior,close)-0.25,"close":close,"volume":10,
        })
    return rows


def test_rolling_read_uses_sequence_not_only_latest_candle():
    closes=[100+i for i in range(14)] + [108]
    result=analyze_rolling_candles(make_bars(closes))
    assert result["ready"]
    assert result["count"]==15
    assert result["direction"]=="UP"
    assert result["latest_candle_opposes_sequence"] is True


def test_rolling_read_warms_with_insufficient_completed_candles():
    result=analyze_rolling_candles(make_bars([100,101,102]))
    assert result["ready"] is False
    assert result["status"]=="WARMING"
    assert result["count"]==3


def test_rolling_read_detects_persistent_bearish_sequence():
    result=analyze_rolling_candles(make_bars([115-i for i in range(15)]))
    assert result["direction"]=="DOWN"
    assert result["down_streak"]>=2
