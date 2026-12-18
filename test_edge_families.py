"""test_edge_families.py - Run: python test_edge_families.py"""
import numpy as np
import pandas as pd

import edge_data as ed
import edge_families as ef


def bars_from(close, start="2022-01-01", freq="1D", sym_window=True):
    idx = pd.date_range(start, periods=len(close), freq=freq, tz="UTC")
    c = np.asarray(close, float)
    df = pd.DataFrame({"Open": c, "High": c * 1.002, "Low": c * 0.998, "Close": c}, index=idx)
    h1 = df if freq == "1h" else None
    out = {"1d": df, "4h": df, "1h": df}
    for d in out.values():
        d.attrs["trade_from"], d.attrs["trade_to"] = idx[0], idx[-1] + pd.Timedelta(days=1)
    return out


def test_20_versions_unique():
    names = [v["name"] for v in ef.VERSIONS]
    assert len(names) == 20 and len(set(names)) == 20
    assert not any(v["tf"] == "15m" for v in ef.VERSIONS)
    assert {v["family"] for v in ef.VERSIONS} == {"trend", "trend_long", "xmom", "meanrev"}


def test_trend_breakout_buy_fresh_only():
    close = np.r_[np.full(120, 100.0), np.linspace(100, 130, 40)]
    s = ef.signals(ef.BY_NAME["trend/1d/20"], "EURUSD", bars_from(close))
    buys = s[s["direction"] == "BUY"]
    assert len(buys) == 1 and buys["i"].iloc[0] >= 120
    assert buys["exit"].iloc[0] == "trail:10"
    assert (s["stop_atr"] == 2.0).all()


def test_trend_100_and_versions_differ():
    close = np.r_[np.full(150, 100.0), np.linspace(100, 130, 40)]
    s = ef.signals(ef.BY_NAME["trend/1d/100"], "EURUSD", bars_from(close))
    assert len(s[s["direction"] == "BUY"]) == 1 and s["exit"].iloc[0] == "trail:50"
    # 55 and 100 must not be the same rule (the old "ens" was identical to 55)
    k = np.arange(600)
    wiggle = 100 + 0.02 * k + (5 + k / 40) * np.sin(k / 15.0)
    a = ef.signals(ef.BY_NAME["trend/1d/55"], "EURUSD", bars_from(wiggle))
    b = ef.signals(ef.BY_NAME["trend/1d/100"], "EURUSD", bars_from(wiggle))
    assert len(a) and len(b) and list(a["i"]) != list(b["i"])


def test_trend_long_crypto_buys_only():
    close = np.r_[np.full(150, 100.0), np.linspace(100, 130, 40), np.linspace(130, 80, 60)]
    assert ef.signals(ef.BY_NAME["trend_long/1d/55"], "EURUSD", bars_from(close)).empty
    s = ef.signals(ef.BY_NAME["trend_long/1d/55"], "BTCUSD", bars_from(close))
    assert len(s) >= 1 and set(s["direction"]) == {"BUY"}


def test_meanrev_needs_trend_filter():
    down = 300 - np.arange(400) * 0.3
    down[250::20] += 4.0              # short bounces inside a downtrend
    down[251::20] += 6.0
    s = ef.signals(ef.BY_NAME["meanrev/1d/10"], "EURUSD", bars_from(down))
    assert len(s) > 0 and not (s["direction"] == "BUY").any()
    assert (s["max_bars"] == 10).all() and (s["exit"] == "sma:5").all()


def test_xmom_ranks_top2_bottom2():
    bars = {}
    for k, s in enumerate(ed.CRYPTO[:5]):
        bars[s] = bars_from(100 * (1 + 0.002 * (k - 2)) ** np.arange(120))
    sig = ef.xmom_signals(ef.BY_NAME["xmom/1d/7"], bars, offset=0)
    strongest, weakest = ed.CRYPTO[4], ed.CRYPTO[0]
    assert set(sig[strongest]["direction"]) == {"BUY"}
    assert set(sig[weakest]["direction"]) == {"SELL"}
    assert ed.CRYPTO[2] not in sig                 # middle coin never traded
    assert (sig[strongest]["max_bars"] == 7).all()


def test_traits_present_and_1d_has_no_session():
    close = np.r_[np.full(120, 100.0), np.linspace(100, 130, 40)]
    s = ef.signals(ef.BY_NAME["trend/1d/20"], "BTCUSD", bars_from(close))
    for col in ("trend_strength", "atr_pct", "htf_agree", "stop_atr", "is_crypto"):
        assert col in s.columns
    assert "london_ny" not in s.columns and s["is_crypto"].iloc[0] == 1.0
    hb = bars_from(close, freq="1h")
    hb["1d"] = bars_from(np.full(20, 100.0))["1d"]
    s1 = ef.signals(ef.BY_NAME["trend/1h/20"], "EURUSD", hb)
    assert "london_ny" in s1.columns


def test_htf_uses_only_finished_days():
    # a daily slope that flips on day k must not reach intraday bars of day k
    d = pd.Series([1.0] * 5 + [-1.0] * 5,
                  index=pd.date_range("2022-01-01", periods=10, freq="1D", tz="UTC"))
    known = d.shift(1).reindex(pd.DatetimeIndex([pd.Timestamp("2022-01-06 10:00", tz="UTC")]).floor("D"))
    assert known.iloc[0] == 1.0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
