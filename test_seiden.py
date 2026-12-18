"""test_seiden.py - Strategy C must score zones exactly as the design says.
Run: python test_seiden.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests"))
import numpy as np
import pandas as pd
from synth import path_candles, to_h1
import seiden

Z = {"kind": "demand", "proximal": 1.1, "distal": 1.099, "base_len": 2, "strength": 6.5,
     "visits": 0, "formed": "x"}


def test_score_table():
    assert seiden.score(Z, "up", 0.2, 3.2)["total"] == 10
    z = dict(Z, strength=3.5, base_len=4, visits=1)
    assert seiden.score(z, None, 0.5, 2.1)["total"] == 4.75


def test_no_opposing_zone_scores_no_room():
    assert seiden.score(Z, "up", 0.2, None)["parts"]["room"] == 0


def test_wrong_third_scores_zero_curve():
    assert seiden.score(Z, "up", 0.9, 3.2)["parts"]["curve"] == 0
    assert seiden.score(dict(Z, kind="supply"), "down", 0.1, 3.2)["parts"]["curve"] == 0


def _candles():
    # 40 calm candles, a 2-candle base, one strong up candle, then price leaves
    return path_candles([(1.1060, 10), (1.0980, 10), (1.1040, 10), (1.1000, 10),
                         (1.10002, 2), (1.1080, 1), (1.1100, 6)])


def test_zone_found_then_closed_through_is_dropped():
    m = _candles()
    zs = seiden.zones(m)
    demand = [z for z in zs if z["kind"] == "demand" and z["base_len"] <= 6]
    assert demand, zs
    broken = path_candles([(1.1060, 10), (1.0980, 10), (1.1040, 10), (1.1000, 10),
                           (1.10002, 2), (1.1080, 1), (1.1100, 6), (1.0980, 12)])
    assert not [z for z in seiden.zones(broken)
                if z["kind"] == "demand" and abs(z["proximal"] - demand[0]["proximal"]) < 1e-9]


def _frames():
    m = _candles()
    h1 = to_h1(m)
    idx = pd.date_range(end=m.index[0].normalize() - pd.Timedelta(days=1), periods=80, freq="1D", tz="UTC")
    d1 = pd.DataFrame({"Open": 1.10, "High": 1.12, "Low": 1.095, "Close": 1.10}, index=idx)
    return d1, h1, m


def test_analyze_trades_only_8_plus():
    d1, h1, m = _frames()
    real = seiden.score
    try:
        seiden.score = lambda *a, **k: {"total": 7.5, "parts": {}}
        assert seiden.analyze("EURUSD", d1, h1, m)["setups"] == []
        seiden.score = lambda *a, **k: {"total": 8.0, "parts": {}}
        assert seiden.analyze("EURUSD", d1, h1, m)["setups"]
    finally:
        seiden.score = real


def test_setup_geometry_buy():
    d1, h1, m = _frames()
    real = seiden.score
    try:
        seiden.score = lambda *a, **k: {"total": 9.0, "parts": {}}
        s = [x for x in seiden.analyze("EURUSD", d1, h1, m)["setups"] if x["direction"] == "BUY"][0]
    finally:
        seiden.score = real
    assert s["stop"] < s["zone_far"] < s["entry"]
    assert s["target"] is None or s["target"] > s["entry"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("All Seiden tests passed.")
