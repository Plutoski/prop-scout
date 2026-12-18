"""test_edge_live.py - the only alert route. Run: python test_edge_live.py"""
import numpy as np
import pandas as pd

import edge_data as ed
import edge_live as el
import notify

NAME = "trend/1d/20"
WC = {"source": "plain", "plain": 0.41, "n": 212}
GOOD = {"stage": "final", "eligible": [NAME], "final": {NAME: {"passes": True}},
        "winchance": {NAME: WC}, "versions": [{"name": NAME, "avg_r": 0.31}]}


def test_no_edge_no_alerts():
    assert notify.allowed_strategies(None, {})[0] == []
    assert el.allowed({"stage": "pick", "eligible": []}, {})[0] == []
    assert el.allowed({"stage": "final", "eligible": [], "final": {}}, {})[0] == []


def test_malformed_edge_no_alerts():
    for bad in ("x", [], {"stage": "final", "eligible": "trend"},
                {"stage": "final", "eligible": ["nope/1d/1"], "final": {}, "winchance": {}},
                {"stage": "final", "eligible": [NAME], "final": {NAME: {"passes": False}}, "winchance": {NAME: WC}},
                {"stage": "final", "eligible": [NAME], "final": {NAME: {"passes": True}}, "winchance": {}}):
        assert el.allowed(bad, {})[0] == []
    assert el.allowed(GOOD, {})[0] == [NAME]


def test_killed_version_silenced():
    j = {"edge_trades": [{"version": NAME, "r": -0.5} for _ in range(el.KILL_AFTER)]}
    assert el.allowed(GOOD, j)[0] == []
    j["edge_trades"] = j["edge_trades"][:-1]
    assert el.allowed(GOOD, j)[0] == [NAME]


def _bars(now):
    idx = pd.date_range(now - pd.Timedelta(days=200), now, freq="1D", tz="UTC", inclusive="left")
    c = np.r_[np.full(len(idx) - 2, 100.0), 104.0, 105.0]
    df = pd.DataFrame({"Open": c, "High": c * 1.002, "Low": c * 0.998, "Close": c}, index=idx)
    b = ed.make_bars(df, idx[0], pd.Timestamp("2100-01-01", tz="UTC"))
    b["1d"] = df
    return b


def test_only_closed_bar_and_message():
    now = pd.Timestamp("2026-12-18 12:00", tz="UTC")
    b = _bars(pd.Timestamp("2026-12-19", tz="UTC"))            # last daily candle (18 Dec) still open
    sig = el.live_signals({"EURUSD": b}, GOOD, [NAME], now)
    assert all(s["signal_time"] < "2026-12-18" for s in sig)
    assert len(sig) == 1 and sig[0]["direction"] == "BUY"
    text = el.format_signal(sig[0])
    assert "Win chance 41% (range 35%-48%, 212 past trades, plain)" in text
    assert el.NOTICE in text and "+0.31R" in text


def test_track_scores_finished_trade():
    now = pd.Timestamp("2026-12-18 12:00", tz="UTC")
    b = _bars(pd.Timestamp("2026-12-19", tz="UTC"))
    t = b["1d"].index[-5]
    j = {"edge_trades": [{"version": NAME, "symbol": "EURUSD", "tf": "1d", "direction": "BUY",
                          "signal_time": t.isoformat(), "stop_dist": 1.0, "exit": "none",
                          "max_bars": 2, "target_r": None, "r": None}]}
    el.track(j, {"EURUSD": b}, now)
    assert j["edge_trades"][0]["r"] is not None


def test_garbage_edge_never_raises():
    for bad in ({"stage": "final", "eligible": [NAME], "final": [1], "winchance": {}},
                {"stage": "final", "eligible": [{"x": 1}], "final": {}, "winchance": {}},
                {"stage": "final", "eligible": [NAME], "final": {NAME: {"passes": True}}, "winchance": {NAME: []}},
                {"versions": ["x"], "calibration": [1], "winchance": [1]}):
        assert el.allowed(bad, {})[0] == []
        el.brief(bad)                          # must not raise


def test_brief_handles_missing():
    assert el.brief(None) is None
    assert el.brief(GOOD)["eligible"] == [NAME]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
