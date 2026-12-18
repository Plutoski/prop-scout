"""test_edge_judge.py - Run: python test_edge_judge.py"""
import numpy as np
import pandas as pd

import edge_judge as j

S, E = pd.Timestamp("2021-01-01", tz="UTC"), pd.Timestamp("2026-12-11", tz="UTC")


def rows(rs, sym="BTCUSD", start=S, step_days=5, offset=None):
    out = []
    for k, r in enumerate(rs):
        t = start + pd.Timedelta(days=step_days * k)
        row = {"symbol": sym, "entry_time": t, "exit_time": t + pd.Timedelta(days=2), "r": float(r)}
        if offset is not None:
            row["offset"] = offset
        out.append(row)
    return out


def test_max_dd():
    assert j.max_drawdown([1, -1, -1, -1, 2]) == 3
    assert j.max_drawdown([]) is None


def test_empty_metrics_none():
    m = j.metrics([])
    assert m["trades"] == 0 and m["avg_r"] is None and m["win_rate"] is None


def _good(n=420, mean=0.3, sym="BTCUSD", seed=0):
    rng = np.random.default_rng(seed)
    return rows(rng.normal(mean, 1.0, n), sym=sym, step_days=5)


def _versions(*names):
    return {n: {"name": n, "family": "trend", "tf": "1d", "param": 20} for n in names}


def test_pick_gates_and_dd():
    rng = np.random.default_rng(3)
    good = rows(rng.normal(0.4, 1.0, 420), step_days=5)
    deep = rows(np.r_[np.full(30, -1.0), rng.normal(0.6, 1.0, 390)], step_days=5)
    res = {"a": {"rows": good, "random": [rows(np.zeros(420), step_days=5)]},
           "b": {"rows": deep, "random": [rows(np.zeros(420), step_days=5)]}}
    out = j.pick(res, _versions("a", "b"), S, E)
    t = {r["name"]: r for r in out["table"]}
    assert t["a"]["gates"]["max_dd"] is True or t["a"]["max_dd_r"] <= 20
    assert t["b"]["gates"]["max_dd"] is False


def test_pick_rejects_single_group():
    rng = np.random.default_rng(4)
    mix = rows(rng.normal(0.8, 1.0, 200), "BTCUSD") + rows(rng.normal(-0.5, 1.0, 200), "EURUSD", start=S + pd.Timedelta(days=1))
    res = {"a": {"rows": mix, "random": [rows(np.zeros(10))]}}
    t = j.pick(res, _versions("a"), S, E)["table"][0]
    assert t["gates"]["groups"] is False and t["candidate"] is False


def test_forwards_at_most_3_and_needs_pbo():
    res, names = {}, []
    for k in range(5):
        n = f"v{k}"
        names.append(n)
        res[n] = {"rows": _good(mean=0.5 + 0.05 * k, seed=k), "random": [rows(np.zeros(420), step_days=5)]}
    out = j.pick(res, _versions(*names), S, E, n_trials=5)
    assert len(out["forwarded"]) <= 3
    assert out["pbo"] is not None and 0 <= out["pbo"] <= 1
    if out["pbo"] > j.PBO_MAX:
        assert out["forwarded"] == []


def test_pbo_high_for_pure_noise():
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 1, size=(1600, 20))
    assert j.pbo(noise) > 0.3


def test_pbo_low_for_one_real_edge():
    rng = np.random.default_rng(8)
    m = rng.normal(0, 1, size=(1600, 10))
    m[:, 0] += 0.4
    assert j.pbo(m) < 0.1


def test_deflated_sharpe_more_trials_lower():
    rng = np.random.default_rng(9)
    x = rng.normal(0.05, 1, 1500)
    assert j.deflated_sharpe(x, 82, 0.001) < j.deflated_sharpe(x, 5, 0.001)


def test_holm():
    r = j.holm({"a": 0.01, "b": 0.03, "c": 0.04})
    assert r == {"a": True, "b": False, "c": False}
    assert j.holm({"a": 0.015, "b": 0.02, "c": 0.024}) == {"a": True, "b": True, "c": True}


def test_holm_with_missing_p():
    assert j.holm({"a": 0.01, "b": None}) == {"a": True, "b": False}


def test_bootstrap_detects_and_rejects():
    rng = np.random.default_rng(10)
    assert j.bootstrap_p(rng.normal(0.3, 1, 800), reps=2000) < 0.01
    assert j.bootstrap_p(rng.normal(0.0, 1, 800), reps=2000) > 0.05


def test_final_inconclusive_when_short_and_excludes_sol():
    FS, FE = pd.Timestamp("2017-01-01", tz="UTC"), pd.Timestamp("2021-01-01", tz="UTC")
    pick_ser = pd.Series(np.random.default_rng(1).normal(0.02, 1, 2000))
    short = rows([0.5] * 20, "BTCUSD", start=pd.Timestamp("2020-06-01", tz="UTC"), step_days=3)
    sol = rows([5.0] * 60, "SOLUSD", start=pd.Timestamp("2020-09-01", tz="UTC"), step_days=1)
    res = {"a": {"rows": short + sol, "random": [rows([0.0] * 20, start=pd.Timestamp("2020-06-01", tz="UTC"))],
                 "stress_rows": short}}
    out = j.final(res, _versions("a"), ["a"], {"a": pick_ser}, FS, FE)["a"]
    assert out["trades"] == 20                     # SOL left out
    assert out["verdict"] == "inconclusive" and out["passes"] is False


def test_final_fail_when_enough_data_and_losing():
    FS, FE = pd.Timestamp("2015-01-01", tz="UTC"), pd.Timestamp("2021-01-01", tz="UTC")
    rng = np.random.default_rng(2)
    pick_ser = pd.Series(rng.normal(0.3, 1, 2000))
    lose = rows(rng.normal(-0.3, 1, 300), "EURUSD", start=FS, step_days=7)
    res = {"a": {"rows": lose, "random": [rows(np.zeros(300), "EURUSD", start=FS, step_days=7)], "stress_rows": lose}}
    out = j.final(res, _versions("a"), ["a"], {"a": pick_ser}, FS, FE)["a"]
    assert out["verdict"] == "fail"


def test_short_but_losing_is_fail():
    FS, FE = pd.Timestamp("2017-01-01", tz="UTC"), pd.Timestamp("2021-01-01", tz="UTC")
    pick_ser = pd.Series(np.random.default_rng(1).normal(0.02, 1, 2000))
    lose = rows([-0.5] * 20, "BTCUSD", start=pd.Timestamp("2020-06-01", tz="UTC"), step_days=3)
    res = {"a": {"rows": lose, "random": [rows([0.0] * 20, start=pd.Timestamp("2020-06-01", tz="UTC"))], "stress_rows": lose}}
    assert j.final(res, _versions("a"), ["a"], {"a": pick_ser}, FS, FE)["a"]["verdict"] == "fail"


def test_xmom_weekday_gate():
    rs = []
    for o in range(7):
        rs += rows(np.full(100, 0.3 if o < 4 else -0.3), offset=o, start=S + pd.Timedelta(days=o))
    v = {"x": {"name": "x", "family": "xmom", "tf": "1d", "param": 7}}
    t = j.pick({"x": {"rows": rs, "random": [rows(np.zeros(5))]}}, v, S, E)["table"][0]
    assert t["offsets_positive"] == 4 and t["gates"]["weekdays"] is False
    assert t["trades"] == 100


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
