"""test_backtest.py - the backtest must never see the future, and must apply the
daily trade limit. Run: python test_backtest.py"""
import numpy as np
import pandas as pd

import backtest
import jaybe
import scanner

END = pd.Timestamp("2026-12-10 00:00", tz="UTC")


def walk(n, freq, vol, seed):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(END - pd.Timedelta(freq) * n, periods=n, freq=freq, tz="UTC")
    c = 1.1 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    o = np.r_[1.1, c[:-1]]
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.0002,
                         "Low": np.minimum(o, c) * 0.9998, "Close": c}, index=idx)


def frames():
    m15 = walk(96 * 13, "15min", 0.0006, 1)
    h1 = walk(24 * 80, "1h", 0.0012, 2)
    d1 = walk(400, "1D", 0.006, 3)
    return d1, h1, m15


def test_strategies_only_get_closed_candles():
    d1, h1, m15 = frames()
    seen = {"calls": 0}
    real_a, real_b = scanner.analyze, jaybe.analyze

    def spy_a(sym, d, h, m):
        t = m.index[-1] + pd.Timedelta(minutes=15)          # the moment of this step
        assert h.index[-1] + pd.Timedelta(hours=1) <= t, "1H candle not closed yet"
        assert d.index[-1] + pd.Timedelta(days=1) <= t, "daily candle not closed yet"
        assert (m15.index > m.index[-1]).sum() >= 1          # future candles exist, unseen
        seen["calls"] += 1
        return real_a(sym, d, h, m)

    def spy_b(sym, h, m):
        t = m.index[-1] + pd.Timedelta(minutes=15)
        assert h.index[-1] + pd.Timedelta(hours=1) <= t
        return real_b(sym, h, m)

    scanner.analyze, jaybe.analyze = spy_a, spy_b
    try:
        backtest.replay("EURUSD", d1, h1, m15, step_every=8)
    finally:
        scanner.analyze, jaybe.analyze = real_a, real_b
    assert seen["calls"] >= 30, seen


def test_created_is_after_the_data_used():
    d1, h1, m15 = frames()
    a, b, _ = backtest.replay("EURUSD", d1, h1, m15, step_every=4)
    for s in a + b:
        # the setup's zone must have formed before the moment it was found
        assert pd.Timestamp(s["zone_formed"]) < s["created"], s


def test_daily_limit_keeps_first_two_fills():
    res = [{"filled_at": f"2026-12-01 0{h}:00", "r": 1.0, "status": "win"} for h in range(4)]
    out = backtest.cap_per_day(res)
    assert sum(1 for r in out if r["r"] is not None) == 2
    assert [r["status"] for r in out][2:] == ["skipped_daily_limit"] * 2


def test_market_without_data_is_skipped_not_crashed():
    # 18 and 20 Dec: Dukascopy refused silver, frames() crashed on the empty table and the
    # whole weekly run went red. Now: empty frames -> skipped part -> listed in the report.
    import history
    orig = history.dukascopy_1m
    history.dukascopy_1m = lambda *a, **k: pd.DataFrame()
    try:
        d1, h1, m15 = history.frames("XAGUSD")
    finally:
        history.dukascopy_1m = orig
    assert d1.empty and h1.empty and m15.empty
    try:
        backtest.merge([{"symbol": "XAGUSD", "skipped": "no data"}])
        raise AssertionError("merge with no real markets must stop")
    except SystemExit:
        pass
    d1, h1, m15 = frames()
    real = backtest.part("EURUSD", d1, h1, m15)
    real["source"] = "test"
    import json
    real = json.loads(json.dumps(real, default=str))       # same shape as the saved part file
    rep = backtest.merge([real, {"symbol": "XAGUSD", "skipped": "no data"}])
    assert rep["markets"] == ["EURUSD"] and rep["skipped_markets"] == {"XAGUSD": "no data"}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("All backtest tests passed.")
