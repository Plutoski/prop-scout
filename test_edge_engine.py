"""test_edge_engine.py - Run: python test_edge_engine.py"""
import numpy as np
import pandas as pd

import edge_engine as en

T0 = pd.Timestamp("2022-03-01", tz="UTC")


def candles(rows, sym_from=T0):
    idx = pd.date_range(sym_from, periods=len(rows), freq="1h", tz="UTC")
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)
    df.attrs["trade_from"], df.attrs["trade_to"] = idx[0], idx[-1] + pd.Timedelta(hours=1)
    return df


def sig(i, d="BUY", sd=1.0, tr=np.nan, ex="none", mb=np.nan, **traits):
    return pd.DataFrame([{"i": i, "direction": d, "stop_dist": sd, "target_r": tr,
                          "exit": ex, "max_bars": mb, **traits}])


FLAT = [[100, 100.2, 99.8, 100]] * 30


def test_enters_next_open():
    rows = [list(r) for r in FLAT]
    rows[3] = [101, 101.2, 100.8, 101]
    tr = en.simulate("EURUSD", candles(rows), sig(2), max_hold=5)
    assert tr[0]["entry"] == 101 and tr[0]["entry_time"] == candles(rows).index[3]


def test_stop_and_target_same_bar_is_loss():
    rows = [list(r) for r in FLAT]
    rows[3] = [100, 103, 98, 100]
    tr = en.simulate("EURUSD", candles(rows), sig(2, sd=1.0, tr=2.0), max_hold=5)
    cost = en.trade_cost("EURUSD", 100, T0)
    assert tr[0]["reason"] == "stop"
    assert abs(tr[0]["r"] - (-1 - cost / 1.0)) < 1e-9


def test_gap_through_stop_fills_at_open():
    rows = [list(r) for r in FLAT]
    rows[4] = [97, 97.5, 96.5, 97]
    tr = en.simulate("EURUSD", candles(rows), sig(2, sd=1.0), max_hold=10)
    assert tr[0]["exit"] == 97 and tr[0]["r"] < -2.9


def test_one_trade_at_a_time():
    s = pd.concat([sig(2), sig(4)])
    tr = en.simulate("EURUSD", candles(FLAT), s, max_hold=10)
    assert len(tr) == 1


def test_time_exit_and_cost():
    tr = en.simulate("EURUSD", candles(FLAT), sig(2, mb=3), max_hold=10)
    cost = en.trade_cost("EURUSD", 100, T0)
    assert tr[0]["reason"] == "time"
    assert abs(tr[0]["r"] + cost) < 1e-9


def test_stress_costs():
    when = pd.Timestamp("2019-05-01", tz="UTC")
    assert en.cost_factor("BTCUSD", when) == 1.5 and en.cost_factor("BTCUSD", when, True) == 2.0
    assert en.cost_factor("EURUSD", when) == 1.0 and en.cost_factor("EURUSD", when, True) == 1.5
    assert en.cost_factor("BTCUSD", T0) == 1.0
    assert abs(en.trade_cost("BTCUSD", 10000, T0) - 7.0) < 1e-9


def test_trail_exit():
    rows = [[100 + k, 100.5 + k, 99.5 + k, 100 + k] for k in range(10)] + [[105, 105.2, 104, 104.2]] * 5
    tr = en.simulate("EURUSD", candles(rows), sig(3, sd=5.0, ex="trail:3"), max_hold=50)
    assert tr[0]["reason"] == "trail"


def test_no_trade_before_trade_from_or_after_period():
    df = candles(FLAT)
    df.attrs["trade_from"] = df.index[10]
    assert en.simulate("EURUSD", df, sig(5), max_hold=5) == []
    df = candles(FLAT)
    df.attrs["trade_to"] = df.index[20]
    tr = en.simulate("EURUSD", df, sig(15), max_hold=50)
    assert tr[0]["exit_time"] < df.index[20] and tr[0]["reason"] == "period_end"


def test_traits_copied():
    tr = en.simulate("EURUSD", candles(FLAT), sig(2, mb=2, htf_agree=1), max_hold=5)
    assert tr[0]["htf_agree"] == 1


def test_random_baselines():
    s = pd.concat([sig(k, sd=1.0) for k in (2, 8, 14)]).reset_index(drop=True)
    rd = en.random_direction(s, 0)
    assert list(rd["i"]) == list(s["i"])
    df = candles(FLAT)
    atr = np.ones(len(df))
    rt = en.random_times(s, df, atr, 0, long_only=True)
    assert len(rt) == 3 and set(rt["direction"]) == {"BUY"}
    assert (rt["i"] >= 0).all() and (rt["i"] < len(df) - 1).all()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
