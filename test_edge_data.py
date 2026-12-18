"""test_edge_data.py - Run: python test_edge_data.py"""
import numpy as np
import pandas as pd

import edge_data as ed


def fake_h1(start, end):
    idx = pd.date_range(start, end, freq="1h", inclusive="left", tz="UTC")
    p = 100 + np.cumsum(np.ones(len(idx)) * 0.01)
    return pd.DataFrame({"Open": p, "High": p + 0.05, "Low": p - 0.05, "Close": p + 0.01}, index=idx)


def test_pick_window_and_warmup():
    seen = {}

    def fetch(sym, start, end):
        seen["start"], seen["end"] = start, end
        return fake_h1(start, end)
    b = ed.bars("BTCUSD", "pick", fetch=fetch)
    assert seen["start"] == ed.PERIODS["pick"][0] - pd.Timedelta(days=ed.WARMUP_DAYS)
    assert seen["end"] == ed.PERIODS["pick"][1]
    assert seen["end"] <= pd.Timestamp("2026-12-11", tz="UTC")
    assert b["1d"].attrs["trade_from"] == pd.Timestamp("2021-01-01", tz="UTC")


def test_final_never_reaches_2021():
    seen = {}

    def fetch(sym, start, end):
        seen["end"] = end
        return fake_h1(start, end)
    b = ed.bars("EURUSD", "final", fetch=fetch)
    assert seen["end"] == pd.Timestamp("2021-01-01", tz="UTC")
    assert b["1h"].index.max() < pd.Timestamp("2021-01-01", tz="UTC")


def test_resample_4h():
    h1 = fake_h1("2022-01-03", "2022-01-03 08:00")
    b = ed.make_bars(h1, h1.index[0], h1.index[-1])
    four = b["4h"]
    assert len(four) == 2
    assert four["Open"].iloc[0] == h1["Open"].iloc[0]
    assert four["High"].iloc[0] == h1["High"].iloc[:4].max()
    assert four["Close"].iloc[0] == h1["Close"].iloc[3]


def test_missing_market_empty():
    assert ed.bars("SOLUSD", "final", fetch=lambda s, a, b: pd.DataFrame()) == {}


def test_data_ending_before_period_is_empty():
    assert ed.bars("SOLUSD", "final", fetch=lambda s, a, b: fake_h1("2010-01-01", "2011-06-01")) == {}


def test_groups():
    assert ed.group_of("EURUSD") == "forex" and ed.group_of("ADAUSD") == "crypto"
    assert ed.group_of("XAUUSD") is None and len(ed.MARKETS) == 11


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
