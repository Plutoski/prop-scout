"""test_jaybe.py - Strategy B must follow Jaybe FX's 8 steps exactly.
Built from hand-made candles: 1H uptrend, impulsive break with an FVG, pullback that
taps the 1H zone while sweeping a 15m low, then a 15m shift with an FVG.
Run: python test_jaybe.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests"))
import pandas as pd
from synth import path_candles, to_h1
import jaybe

BASE = [(1.1060, 32), (1.1030, 24), (1.1090, 32), (1.1060, 24)]   # HH/HL structure
BREAK = [(1.1160, 8), (1.1170, 4)]                                  # impulsive BOS
PULL = [(1.1120, 16), (1.1135, 8), (1.1063, 24)]                    # lower high, sweep, tap
SHIFT = [(1.1145, 7)]                                               # 15m MSS


def run(points, sym="EURUSD", mirror=False):
    m15 = path_candles(points)
    if mirror:   # turn the uptrend into a downtrend
        m = pd.DataFrame({"Open": 2.2 - m15["Open"], "High": 2.2 - m15["Low"],
                          "Low": 2.2 - m15["High"], "Close": 2.2 - m15["Close"]})
        m15 = m
    return jaybe.analyze(sym, to_h1(m15), m15)


def test_full_a_plus_buy():
    r = run(BASE + BREAK + PULL + SHIFT)
    assert r["step"] == 8 and r["setups"], r
    s = r["setups"][0]
    assert s["direction"] == "BUY"
    assert abs(s["target"] - 1.1170) < 0.0001          # the 15m high where the pullback began
    assert s["stop"] < 1.1063                           # beyond the 15m low
    assert s["entry"] > 1.1063 and s["rr"] >= 2


def test_mirror_gives_a_sell():
    r = run(BASE + BREAK + PULL + SHIFT, mirror=True)
    assert r["step"] == 8 and r["setups"][0]["direction"] == "SELL", r


def test_slow_break_is_not_a_plus():
    r = run(BASE + [(1.1160, 48), (1.1170, 4)] + PULL + SHIFT)
    assert not r["setups"] and r["step"] in (4, 5, 6, 7, 8), r
    assert r["step"] != 8 or "A+" not in r["reason"]


def test_waits_for_the_tap():
    r = run(BASE + BREAK + [(1.1120, 16), (1.1135, 8), (1.1090, 12)])
    assert r["step"] == 5 and "waiting" in r["reason"], r


def test_close_through_zone_kills_it():
    # price closes below the protected low: zone dead and the uptrend is over
    r = run(BASE + BREAK + [(1.1120, 16), (1.1135, 8), (1.1040, 24), (1.1145, 7)])
    assert not any(s["direction"] == "BUY" for s in r["setups"]), r
    assert r["trend_1h"] != "up" or r["step"] in (5, 6), r


def test_no_shift_yet():
    r = run(BASE + BREAK + PULL + [(1.1080, 4)])
    assert r["step"] == 6 and not r["setups"], r


def test_forex_stop_over_15_pips_rejected():
    r = run(BASE + BREAK + PULL + [(1.1145, 4)])     # 20-pip shift candles: stop about 22 pips
    assert not r["setups"] and "15 pips" in r["reason"], r


def test_entry_already_reached_is_not_shown():
    r = run(BASE + BREAK + PULL + SHIFT + [(1.1070, 6)])
    assert not r["setups"] and r["step"] == 8, r


def test_no_future_data_used():
    full = path_candles(BASE + BREAK + PULL + SHIFT + [(1.1200, 20)])
    cut = full.index[len(path_candles(BASE + BREAK + PULL + SHIFT)) - 1]
    m15 = full[full.index <= cut]
    a = jaybe.analyze("EURUSD", to_h1(m15), m15)
    b = run(BASE + BREAK + PULL + SHIFT)
    assert a["setups"] == b["setups"], (a, b)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("All Jaybe tests passed.")
