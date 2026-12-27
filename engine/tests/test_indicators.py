from app.indicators import ema,rsi,calculate

def test_ema_trends_up():
    values=ema([1,2,3,4,5],3)
    assert values[-1]>values[0]

def test_rsi_flat_is_neutral():
    assert rsi([100.0]*20)==50.0

def test_insufficient_candles_not_ready():
    rows=[{"close":100,"high":101,"low":99,"volume":1}]*20
    assert calculate(rows)["ready"] is False


def _bars_from_close(closes, volume=10):
    rows=[]
    for i,close in enumerate(closes):
        rows.append({"time":i,"open":close-0.2,"high":close+0.5,"low":close-0.5,"close":close,"volume":volume})
    return rows


def test_structure_reports_range_position_and_volume_context():
    from app.indicators import structure
    rows=_bars_from_close([100,101,100,102,101,103,102,104,103,105,104,104])
    result=structure(rows)
    assert "range_position" in result
    assert "volume_confirmation" in result
    assert result["trend"] in ("UPTREND","DOWNTREND","RANGE / MIXED")


def test_structure_handles_short_history():
    from app.indicators import structure
    result=structure(_bars_from_close([100,101,100,102,101]))
    assert result["label"]=="BUILDING"
    assert result["event"]=="NONE"
