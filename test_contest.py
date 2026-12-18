"""test_contest.py - the contest must build exits correctly and pick/judge honestly.
Run: python test_contest.py"""
import random
import pandas as pd

import contest as c
import costs

BUY = {"symbol": "EURUSD", "strategy": "C", "direction": "BUY", "entry": 1.1000,
       "stop": 1.0989, "target": 1.1040, "zone_far": 1.0990, "score": 9,
       "zone_formed": "x", "created": pd.Timestamp("2025-03-03 09:00", tz="UTC")}
CTX = {"atr1h": 0.0010, "liq_above": 1.1025, "liq_below": 1.0950}


def test_24_versions():
    names = [c.vname(v) for v in c.VERSIONS]
    assert len(names) == 24 and len(set(names)) == 24


def test_e3_geometry():
    s = c.apply_exit(BUY, "E3", CTX)
    assert abs(s["stop"] - 1.0985) < 1e-9 and abs(s["target"] - 1.1015) < 1e-9
    assert s["management"] == "hold"


def test_e2_and_e4():
    assert c.apply_exit(BUY, "E2", CTX)["target"] == 1.1025
    assert c.apply_exit(BUY, "E4", CTX)["management"] == "jaybe"


def test_exit_target_wrong_side_dropped():
    assert c.apply_exit(BUY, "E2", dict(CTX, liq_above=1.0995)) is None
    assert c.apply_exit(dict(BUY, target=None), "E1", CTX) is None


def test_session_filter():
    assert not c.in_session(pd.Timestamp("2025-03-03 03:00", tz="UTC"), "ldn_ny")
    assert c.in_session(pd.Timestamp("2025-03-03 03:00", tz="UTC"), "all")
    assert c.in_session(pd.Timestamp("2025-03-03 16:45", tz="UTC"), "ldn_ny")


def test_cost_mult():
    base = costs.cost_in_r("EURUSD", 1.1, 1.099)
    costs.COST_MULT = 1.5
    try:
        assert abs(costs.cost_in_r("EURUSD", 1.1, 1.099) - 1.5 * base) < 1e-12
    finally:
        costs.COST_MULT = 1.0


def test_part_short_history():
    import test_backtest as tb
    d1, h1, m15 = tb.frames()                     # 13 days of 15m only
    old = c.PERIODS["pick"]
    c.PERIODS["pick"] = (m15.index[0].tz_convert("UTC"), m15.index[-1].tz_convert("UTC"))
    try:
        p = c.part("EURUSD", d1, h1, m15, "pick")
    finally:
        c.PERIODS["pick"] = old
    assert len(p["versions"]) == 24


# ---------------- merge (hand-made results)
def rows(n, start, mean, win=None, seed=1):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        ts = (pd.Timestamp(start, tz="UTC") + pd.Timedelta(hours=13 * i)).isoformat()
        if win is None:
            r = rng.gauss(mean, 0.5)
        else:
            r = (1.0 if rng.random() < win else -1.0) + mean
        out.append([ts, ts, round(r, 3)])
    return out


def make_parts(pick, test, test15=None, rnd=-0.2):
    """pick/test: {vname: rows}"""
    pp = {"symbol": "EURUSD", "period": "pick", "versions": {}}
    tp = {"symbol": "EURUSD", "period": "test", "versions": {}}
    for v in c.VERSIONS:
        n = c.vname(v)
        pp["versions"][n] = {"rows": pick.get(n, []), "rows_cost15": [], "random": []}
        tr = test.get(n, [])
        tp["versions"][n] = {"rows": tr, "rows_cost15": (test15 or {}).get(n, tr),
                             "random": [rows(len(tr) or 1, "2021-01-05", rnd, seed=k) for k in range(c.RANDOM_RUNS)]}
    return [pp, tp]


GOOD_TEST = rows(130, "2021-01-05", 0.15, win=0.62) + rows(130, "2023-02-01", 0.15, win=0.62, seed=2)


def test_pick_highest_avg_with_55pct():
    pick = {"C/E3/all": rows(150, "2025-01-02", 0.2, win=0.6),
            "A/E1/all": rows(150, "2025-01-02", 0.6, win=0.3)}
    r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {"C/E3/all": GOOD_TEST}))
    assert r["chosen"] == "C/E3/all" and r["win_rate_goal_met"]
    assert r["passes"], r["checks"]


def test_fallback_pick():
    pick = {"C/E3/all": rows(150, "2025-01-02", 0.0, win=0.45),
            "A/E1/all": rows(150, "2025-01-02", 0.4, win=0.3)}
    r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {}))
    assert r["chosen"] == "A/E1/all" and not r["win_rate_goal_met"]


def test_each_check_can_fail():
    pick = {"C/E3/all": rows(150, "2025-01-02", 0.2, win=0.6)}
    cases = {
        "trades": rows(60, "2021-01-05", 0.15, win=0.62),
        "win_rate": rows(130, "2021-01-05", 0.3, win=0.45) + rows(130, "2023-02-01", 0.3, win=0.45, seed=2),
        "both_halves": rows(130, "2021-01-05", 0.4, win=0.65) + rows(130, "2023-02-01", -0.35, win=0.6),
    }
    for check, test_rows in cases.items():
        r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {"C/E3/all": test_rows}))
        assert not r["checks"][check] and not r["passes"], (check, r["checks"])
    r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {"C/E3/all": GOOD_TEST}, rnd=0.5))
    assert not r["checks"]["beats_random"] and not r["passes"]
    lucky = rows(130, "2021-01-05", -0.05, seed=3) + rows(130, "2023-02-01", -0.05, seed=4)
    lucky[0][2], lucky[1][2], lucky[2][2] = 40.0, 40.0, 40.0          # 3 huge wins carry it
    r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {"C/E3/all": lucky}))
    assert not r["checks"]["without_top5"]
    r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {"C/E3/all": GOOD_TEST},
                           test15={"C/E3/all": rows(130, "2021-01-05", -0.2, win=0.6)
                                   + rows(130, "2023-02-01", -0.2, win=0.6, seed=2)}))
    assert not r["checks"]["costs_x1_5"] and not r["passes"]


def test_missing_market_cannot_pass():
    pick = {"C/E3/all": rows(150, "2025-01-02", 0.2, win=0.6)}
    r = c.merge(expected=["EURUSD", "GBPUSD"], parts=make_parts(pick, {"C/E3/all": GOOD_TEST}))
    assert all(r["checks"].values()) and not r["passes"] and "GBPUSD" in r["why"]


def test_only_chosen_is_judged():
    pick = {"C/E3/all": rows(150, "2025-01-02", 0.2, win=0.6),
            "A/E1/all": rows(150, "2025-01-02", -0.3, win=0.3)}
    r = c.merge(expected=["EURUSD"], parts=make_parts(pick, {"C/E3/all": GOOD_TEST, "A/E1/all": GOOD_TEST}))
    assert "test" in r["versions"]["C/E3/all"] and "test" not in r["versions"]["A/E1/all"]


def test_e3_sell_geometry_and_break_even():
    sell = dict(BUY, direction="SELL", entry=1.1000, stop=1.1011, target=1.0960, zone_far=1.1010)
    s = c.apply_exit(sell, "E3", CTX)
    assert abs(s["stop"] - 1.1015) < 1e-9 and abs(s["target"] - 1.0985) < 1e-9
    assert 0.5 < s["break_even_win_rate"] < 0.6


def test_merge_empty_version():
    pick = {"C/E3/all": rows(150, "2025-01-02", 0.2, win=0.6)}
    r = c.merge(expected=['EURUSD'], parts=make_parts(pick, {}))
    assert r["versions"]["B/E1/all"]["pick"]["trades"] == 0
    assert r["chosen"] == "C/E3/all"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("All contest tests passed.")
