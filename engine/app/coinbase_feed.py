"""Helpers for recovering small Coinbase Exchange match-stream sequence gaps."""


def recoverable_missing_trades(after_id, before_id, rows, max_gap=1000):
    """Return every missing trade in ascending ID order, or None if recovery is incomplete."""
    try:
        after_id = int(after_id)
        before_id = int(before_id)
    except (TypeError, ValueError):
        return None
    gap = before_id - after_id - 1
    if gap <= 0 or gap > max_gap or not isinstance(rows, list):
        return None
    by_id = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            trade_id = int(row.get("trade_id"))
            price = float(row.get("price"))
            size = float(row.get("size"))
        except (TypeError, ValueError):
            continue
        if after_id < trade_id < before_id and price > 0 and size > 0:
            by_id[trade_id] = row
    expected = range(after_id + 1, before_id)
    if any(trade_id not in by_id for trade_id in expected):
        return None
    return [by_id[trade_id] for trade_id in expected]
