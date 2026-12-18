"""test_edge_run.py - end-to-end on synthetic candles. Run: python test_edge_run.py"""
import numpy as np
import pandas as pd

import edge_data as ed
import edge_run as er


def fake_bars(sym, period):
    if sym == "SOLUSD" and period == "final":
        return {}
    start, end = ed.PERIODS[period]
    if period == "final":
        start = pd.Timestamp("2019-01-01", tz="UTC")
    rng = np.random.default_rng(abs(hash(sym)) % 1000)
    idx = pd.date_range(start - pd.Timedelta(days=60), end, freq="4h", inclusive="left", tz="UTC")
    p = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
    h = pd.DataFrame({"Open": p, "High": p * 1.004, "Low": p * 0.996, "Close": p}, index=idx)
    out = {"1h": h, "4h": h, "1d": h.resample("1D").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()}
    for d in out.values():
        d.attrs["trade_from"], d.attrs["trade_to"] = ed.PERIODS[period]
    return out


def test_pick_then_final_flow():
    parts = [er.part(s, "pick", bars_fn=fake_bars, edge={}) for s in ("EURUSD", "BTCUSD")]
    assert "trend/4h/20" in parts[0]["versions"]
    assert "trend_long/1d/55" in parts[1]["versions"]
    assert parts[0]["versions"]["trend_long/1d/55"]["rows"] == []          # crypto only
    xm = er.part("XMOM", "pick", bars_fn=fake_bars, edge={})
    assert set(xm["versions"]) == {"xmom/1d/7", "xmom/1d/14", "xmom/1d/21"}
    edge, rows = er.merge("pick", parts + [xm], now="t")
    assert edge["n_trials"] == 82 and len(edge["versions"]) == 20
    assert len(edge["forwarded"]) <= 3
    # pretend one version was forwarded, then run the final stage
    edge["forwarded"] = ["trend/4h/20"]
    name = "trend/4h/20"
    t = next(r for r in edge["versions"] if r["name"] == name)
    edge["pick_series"] = {name: list(np.random.default_rng(0).normal(0.05, 1, 2170))}
    fparts = [er.part(s, "final", bars_fn=fake_bars, edge=edge) for s in ("EURUSD", "SOLUSD")]
    assert set(fparts[0]["versions"]) == {name}                              # only forwarded
    assert fparts[1]["no_data"] == ["SOLUSD"]
    out, results = er.merge("final", fparts, edge=edge, now="t2")
    assert out["final"][name]["verdict"] in ("pass", "fail", "inconclusive")
    assert out["no_data_final"] == ["SOLUSD"] and out["final_runs"] == 1
    out = er.add_winchance(out, rows if rows else {}, results)
    assert all(out["final"][n]["passes"] for n in out["eligible"])


def test_final_refuses_changed_forward():
    edge = {"stage": "final", "forwarded": ["trend/4h/20"], "final": {"trend/1d/55": {}},
            "pick_series": {"trend/4h/20": [0.0] * 10}, "pick_series_start": "2021-01-01T00:00:00+00:00"}
    try:
        er.merge("final", [], edge=edge)
    except er.Refused:
        return
    raise AssertionError("should refuse")


def test_pick_refuses_after_final_and_final_refuses_changed_rules():
    try:
        er.merge("pick", [], edge={"final": {}})
        raise AssertionError("pick after final should refuse")
    except er.Refused:
        pass
    edge = {"stage": "pick", "forwarded": [], "final": None, "rules": "different"}
    try:
        er.merge("final", [], edge=edge)
        raise AssertionError("changed rules should refuse")
    except er.Refused:
        pass


def test_failed_downloads_block_picking():
    import json, os, tempfile
    d = tempfile.mkdtemp(); cwd = os.getcwd(); os.chdir(d)
    try:
        for s in list(ed.MARKETS) + ["XMOM"]:
            part = {"symbol": s, "period": "pick", "versions": {}, "no_data": [s] if s == "XAUUSD" else [],
                    "failed_downloads": 3 if s == "EURUSD" else 0}
            json.dump(part, open(f"edge_part_{s}_pick.json", "w"))
        er.main(["x", "merge", "pick"])
        e = json.load(open("edge.json"))
        assert e["forwarded"] == [] and any("XAUUSD" in m for m in e["missing_parts"])
        assert any("EURUSD" in m for m in e["missing_parts"])
    finally:
        os.chdir(cwd)


def test_final_needs_pick():
    try:
        er.merge("final", [], edge=None)
    except er.Refused:
        return
    raise AssertionError("should refuse")


def test_eligible_only_passing():
    edge = {"final": {"trend/1d/55": {"passes": False}}}
    assert er.add_winchance(edge, {}, {})["eligible"] == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
