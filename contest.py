"""
contest.py - Varis (A) vs Jaybe FX (B) vs Seiden Odds Enhancers (C), judged fairly.

Design: design/specs/2026-12-18-sd-contest-design.md

  * Each strategy gives its own signals: A = strict (score 7+ with a 1H sweep),
    B = every A+ setup, C = zones scoring 8+ of 10.
  * Every signal is traded with the same four exits:
      E1 own target | E2 nearest 1H liquidity | E3 1R with the stop half a 1H range
      beyond the zone (the high-win-rate exit) | E4 half off at 1R, rest at break-even
    each with and without a London + New York hours filter: 24 versions.
  * PICK on 1 Dec 2024 - 15 Dec 2026: best average after costs among versions with a
    55%+ win rate and 100+ trades (fallback: best average with 100+ trades).
  * JUDGE only the pick on 1 Jan 2021 - 30 Nov 2024 (never looked at). It passes only
    if all six checks hold (see CHECKS).

    python contest.py part EURUSD pick     -> contest-EURUSD-pick.json
    python contest.py part EURUSD test     -> contest-EURUSD-test.json
    python contest.py merge contest-*.json -> contest.json
"""
import itertools
import json
import random
import sys
import time

import numpy as np
import pandas as pd

import backtest as bt
import costs
import jaybe
import outcomes
import scanner
import seiden

PERIODS = {
    # ends 10 Dec so every trade has 8 days of later candles to finish (run on 18 Dec)
    "pick": (pd.Timestamp("2024-12-01", tz="UTC"), pd.Timestamp("2026-12-11", tz="UTC")),
    "test": (pd.Timestamp("2021-01-01", tz="UTC"), pd.Timestamp("2024-12-01", tz="UTC")),
}
FETCH = {"pick": pd.Timestamp("2024-01-01", tz="UTC"), "test": pd.Timestamp("2020-01-01", tz="UTC")}
HALF_SPLIT = pd.Timestamp("2023-01-01", tz="UTC")
WIN_GOAL = 0.55
MIN_TRADES = 100
RANDOM_MARGIN = 0.05
RANDOM_RUNS = 20
E3_BUFFER = 0.5            # x 1H ATR beyond the zone's far edge
SESSION = (7, 17)          # UTC hours, London + New York

VERSIONS = [dict(zip(("strategy", "exit", "session"), v))
            for v in itertools.product("ABC", ("E1", "E2", "E3", "E4"), ("all", "ldn_ny"))]


def vname(v):
    return f"{v['strategy']}/{v['exit']}/{v['session']}"


def atr(df, n=14):
    h, l, c = df["High"].values, df["Low"].values, df["Close"].values
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - prev), abs(l - prev)))
    return float(np.mean(tr[-n:]))


def exit_context(h1, price):
    highs, lows = scanner.swings(h1)
    return {"atr1h": atr(h1),
            "liq_above": min((p for _, p in highs if p > price), default=None),
            "liq_below": max((p for _, p in lows if p < price), default=None)}


def apply_exit(setup, exit_, ctx):
    """One shared exit applied to a strategy's raw setup. None = not tradeable."""
    s = dict(setup)
    buy = s["direction"] == "BUY"
    entry = s["entry"]
    if exit_ == "E2":
        s["target"] = ctx["liq_above"] if buy else ctx["liq_below"]
    elif exit_ == "E3":
        pad = E3_BUFFER * ctx["atr1h"]
        s["stop"] = s["zone_far"] - pad if buy else s["zone_far"] + pad
        risk = abs(entry - s["stop"])
        s["target"] = entry + risk if buy else entry - risk
    t, st = s.get("target"), s["stop"]
    if t is None or (buy and (t <= entry or st >= entry)) or (not buy and (t >= entry or st <= entry)):
        return None
    if costs.stop_too_tight(s["symbol"], entry, st):
        return None
    s["management"] = "jaybe" if exit_ == "E4" else "hold"
    s["break_even_win_rate"] = round(costs.break_even_hit_rate(s["symbol"], entry, st, t), 3)
    return s


def in_session(ts, session):
    return session == "all" or SESSION[0] <= pd.Timestamp(ts).hour < SESSION[1]


def is_strict_a(s):
    return s["score"] >= 7 and s.get("score_parts", {}).get("sweep", 0) >= 2


def collect(sym, d1, h1, m15, period):
    """Replay the period one closed 15m candle at a time. Returns raw signals:
    the first time each zone gives a signal, per strategy, with the exit context."""
    d1, h1, m15 = bt.utc(d1), bt.utc(h1), bt.utc(m15)
    p0, p1 = PERIODS[period]
    start = max(p0, m15.index[0] + pd.Timedelta(days=bt.WARMUP_DAYS))
    seen, raw = set(), []
    for open_ts in m15.index[(m15.index >= start) & (m15.index < p1 - pd.Timedelta(minutes=15))]:
        t = open_ts + pd.Timedelta(minutes=15)                 # always < p1
        m = bt.closed_before(m15, t, pd.Timedelta(minutes=15), keep=pd.Timedelta(days=scanner.M15_DAYS + 1))
        h = bt.closed_before(h1, t, pd.Timedelta(hours=1), keep=bt.H1_KEEP)
        d = bt.closed_before(d1, t, pd.Timedelta(days=1), keep=pd.Timedelta(days=370))
        if len(m) < 100 or len(h) < 100 or len(d) < 30:
            continue
        signals = [s for s in scanner.analyze(sym, d, h, m)["setups"] if is_strict_a(s)]
        signals += jaybe.analyze(sym, h, m)["setups"]
        signals += seiden.analyze(sym, d, h, m)["setups"]
        if not signals:
            continue
        ctx = None
        for s in signals:
            key = (s["strategy"], s["direction"], s["zone_formed"])
            if key in seen:
                continue
            seen.add(key)
            ctx = ctx or exit_context(h, float(m["Close"].iloc[-1]))
            raw.append((dict(s, symbol=sym, created=t), ctx))
    return raw


def part(sym, d1, h1, m15, period):
    t0 = time.time()
    raw = collect(sym, d1, h1, m15, period)
    m15u = bt.utc(m15)
    print(f"{sym} {period}: {len(raw)} raw signals in {time.time() - t0:.0f}s", flush=True)
    out = {"symbol": sym, "period": period, "versions": {},
           "data_from": str(m15u.index[0]) if len(m15u) else None,
           "data_to": str(m15u.index[-1]) if len(m15u) else None}
    for v in VERSIONS:
        setups = []
        for s, ctx in raw:
            if s["strategy"] != v["strategy"] or not in_session(s["created"], v["session"]):
                continue
            e = apply_exit(s, v["exit"], ctx)
            if e:
                setups.append(e)
        mgmt = "jaybe" if v["exit"] == "E4" else "hold"
        rows = bt.compact(bt.resolve_all(setups, m15u, mgmt))
        costs.COST_MULT = 1.5
        try:
            rows15 = bt.compact(bt.resolve_all(setups, m15u, mgmt))
        finally:
            costs.COST_MULT = 1.0
        rng = random.Random(f"{sym}-{period}-{vname(v)}")
        rnd = [bt.compact(bt.resolve_all(bt.random_fakes(setups, m15u, rng), m15u, mgmt))
               for _ in range(RANDOM_RUNS)] if period == "test" else []
        out["versions"][vname(v)] = {"rows": rows, "rows_cost15": rows15, "random": rnd}
    print(f"{sym} {period}: done in {time.time() - t0:.0f}s", flush=True)
    return out


# ---------------------------------------------------------------- merge
def _rows(parts, period, v, key="rows"):
    return bt.cap_per_day(bt._from_compact(
        sum((p["versions"].get(v, {}).get(key, []) for p in parts if p["period"] == period), [])))


def _avg(rows):
    rs = [r["r"] for r in rows if r.get("r") is not None]
    return float(np.mean(rs)) if rs else None


def without_top(rows, share=0.05):
    rs = sorted(r["r"] for r in rows if r.get("r") is not None)
    k = int(np.ceil(len(rs) * share))
    rest = rs[:-k] if k else rs
    return float(np.mean(rest)) if rest else None


EXPECTED_MARKETS = sorted(m for m in scanner.CORE_MARKETS if m != "XAGUSD")


def merge(parts, expected=None):
    names = [vname(v) for v in VERSIONS]
    table = {n: {"pick": outcomes.summarize(_rows(parts, "pick", n))} for n in names}
    expected = sorted(expected if expected is not None else EXPECTED_MARKETS)
    have = {per: sorted({p["symbol"] for p in parts if p["period"] == per and p.get("versions")})
            for per in ("pick", "test")}
    missing = sorted(set(expected) - set(have["pick"]) | set(expected) - set(have["test"]))

    def eligible(n, need_goal):
        p = table[n]["pick"]
        return (p.get("trades", 0) >= MIN_TRADES and p.get("avg_r") is not None
                and (not need_goal or p.get("win_rate", 0) >= WIN_GOAL))

    goal = [n for n in names if eligible(n, True)]
    pool = goal or [n for n in names if eligible(n, False)]
    report = {"generated": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
              "markets": sorted({p["symbol"] for p in parts}),
              "periods": {k: [str(a.date()), str((b - pd.Timedelta(days=1)).date())]
                          for k, (a, b) in PERIODS.items()},
              "costs_are_estimates": costs.COSTS_ARE_ESTIMATES,
              "win_goal": WIN_GOAL, "min_trades": MIN_TRADES, "versions": table,
              "chosen": None, "win_rate_goal_met": False, "checks": {}, "passes": False}
    if not pool:
        report["why"] = "no version had 100+ trades in the picking period"
        return report
    chosen = max(pool, key=lambda n: table[n]["pick"]["avg_r"])
    report["chosen"], report["win_rate_goal_met"] = chosen, bool(goal)

    test = _rows(parts, "test", chosen)
    t = outcomes.summarize(test)
    table[chosen]["test"] = t                 # only the chosen version is ever judged
    first = [r for r in test if pd.Timestamp(r["created"]) < HALF_SPLIT]
    second = [r for r in test if pd.Timestamp(r["created"]) >= HALF_SPLIT]
    rnd_avgs = []
    for k in range(RANDOM_RUNS):
        rr = bt.cap_per_day(bt._from_compact(sum(
            (p["versions"].get(chosen, {}).get("random", [[]] * RANDOM_RUNS)[k]
             for p in parts if p["period"] == "test" and p["versions"].get(chosen, {}).get("random")), [])))
        a = _avg(rr)
        if a is not None:
            rnd_avgs.append(a)
    rnd = float(np.mean(rnd_avgs)) if rnd_avgs else None
    avg = t.get("avg_r")
    h1a, h2a = _avg(first), _avg(second)
    top = without_top(test)
    c15 = _avg(_rows(parts, "test", chosen, "rows_cost15"))
    checks = {
        "trades": t.get("trades", 0) >= MIN_TRADES,
        "win_rate": (t.get("win_rate") or 0) >= WIN_GOAL,
        "both_halves": h1a is not None and h2a is not None and h1a > 0 and h2a > 0,
        "beats_random": avg is not None and rnd is not None and avg >= rnd + RANDOM_MARGIN,
        "without_top5": top is not None and top > 0,
        "costs_x1_5": c15 is not None and c15 > 0,
    }
    if missing:
        report["why"] = (f"missing results for {', '.join(missing)}, so it cannot pass "
                         f"(every market must be in both periods)")
    report["missing_markets"] = missing
    report.update({"checks": checks, "passes": all(checks.values()) and not missing,
                   "test_detail": {"summary": t, "avg_2021_22": h1a, "avg_2023_24": h2a,
                                   "random_avg": rnd, "without_top5": top, "avg_costs_x1_5": c15}})
    print(f"Chosen on picking period: {chosen} (win-rate goal met: {bool(goal)}) "
          f"pick {table[chosen]['pick']} -> test {t} checks {checks} -> "
          f"{'PASSES' if report['passes'] else 'does not pass'}")
    return report


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["part"]:
        import history as hist
        sym, period = args[1].upper(), args[2]
        end = PERIODS[period][1] + pd.Timedelta(days=8)       # room to finish open trades
        d1, h1, m15 = hist.frames(sym, start=FETCH[period], end=min(end, pd.Timestamp.now(tz="UTC")))
        issues = hist.sanity(sym, d1, h1, m15) if not m15.empty else ["no data"]
        if issues:
            print(f"{sym}: DATA NOTES: {'; '.join(issues)}", flush=True)
        if m15.empty:
            p = {"symbol": sym, "period": period, "versions": {}, "data_from": None, "data_to": None}
        else:
            p = part(sym, d1, h1, m15, period)
        with open(f"contest-{sym}-{period}.json", "w") as f:
            json.dump(p, f, default=str)
    elif args[:1] == ["merge"]:
        parts = [json.load(open(p)) for p in args[1:]]
        with open("contest.json", "w") as f:
            json.dump(merge(parts), f, indent=1, default=str)
