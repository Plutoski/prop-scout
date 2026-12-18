"""
refine.py - tries to make Strategy A (your Varis rules) better, without fooling ourselves.

The 2-year backtest showed three problems with Strategy A:
  1. Stops sit right at the zone edge (10% of the zone height). Most trades are
     stopped out by a normal wick before the move (win rate 12%).
  2. Targets are the far 4H swing (median RR about 5). Price rarely gets there.
  3. It trades at any hour, including quiet Asian hours when sweeps are often fake.

So we test, WRITTEN DOWN BEFORE LOOKING (kocer guide, section 09: one sentence why):
  stop    zone10 = today's rule | atr15 = 1x the 15m average range beyond the zone |
          atr1h = half the 1H average range beyond the zone
          (why: a stop outside normal noise survives the wick that sweeps the zone)
  target  4h = today's rule | liq1h = nearest 1H swing in the trade's direction |
          r3 = fixed 3x the risk
          (why: nearer liquidity is reached far more often than the far 4H swing)
  session all | ldn_ny = only setups found 07:00-17:00 UTC
          (why: London/New York is when real moves and real sweeps happen)
  manage  hold | jaybe = half off at 1:1, rest at break-even
  Every version keeps the core Varis rules: daily trend, fresh 15m zone with a strong
  move away, a 1H liquidity sweep on the right side, zone within 1.5 daily ranges,
  RR at least 1:2 after costs. 3 x 3 x 2 x 2 = 36 versions.

How the winner is chosen (so luck can't pick it):
  * Data is split in time. DEVELOPMENT = Dec 2024 to Mar 2026. HOLDOUT = Apr 2026
    onwards, never used to choose anything.
  * The version with the best average result on DEVELOPMENT (at least 80 trades) is
    picked. Only that one is judged on HOLDOUT.
  * It passes only if, on HOLDOUT, it is positive after costs, has 30+ trades, and
    beats both baselines (random direction with the same stops/targets, and the
    daily trend rule). Otherwise the answer is no, however good development looked.

    python refine.py part EURUSD      one market (long history) -> refine-EURUSD.json
    python refine.py merge refine-*.json                     -> refine.json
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
import outcomes
import scanner

DEV_END = pd.Timestamp("2026-04-01", tz="UTC")
SEEN_FROM, SEEN_TO = bt.DEV_FROM, bt.DEV_TO        # 16-18 Dec: used while building
MIN_DEV_TRADES = 80
MIN_HOLDOUT_TRADES = 30
RANDOM_RUNS = 20

STOPS = ("zone10", "atr15", "atr1h")
TARGETS = ("4h", "liq1h", "r3")
SESSIONS = ("all", "ldn_ny")
MANAGE = ("hold", "jaybe")
CONFIGS = [dict(zip(("stop", "target", "session"), c))
           for c in itertools.product(STOPS, TARGETS, SESSIONS)]


def name(c, m=None):
    return f"{c['stop']}/{c['target']}/{c['session']}" + (f"/{m}" if m else "")


def atr(df, n=14):
    h, l, c = df["High"].values, df["Low"].values, df["Close"].values
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - prev), abs(l - prev)))
    return float(np.mean(tr[-n:]))


def context(sym, d1, h1, m15):
    """Everything the versions need at this moment (only closed candles)."""
    h4 = h1.resample("4h").agg({"Open": "first", "High": "max", "Low": "min",
                                "Close": "last"}).dropna()
    m15 = m15[m15.index >= m15.index[-1] - pd.Timedelta(days=scanner.M15_DAYS)]
    price = float(m15["Close"].iloc[-1])
    highs, lows = scanner.swings(h1)
    liq_above = min((p for _, p in highs if p > price), default=None)
    liq_below = max((p for _, p in lows if p < price), default=None)
    above, below = scanner.structure_4h(h4, price)
    return {"price": price, "trend": scanner.daily_trend(d1),
            "above4h": above, "below4h": below, "sweep": scanner.sweep_1h(h1, price),
            "adr": float((d1["High"] - d1["Low"]).tail(14).mean()),
            "atr15": atr(m15), "atr1h": atr(h1),
            "liq_above": liq_above, "liq_below": liq_below}, m15


def build(sym, ctx, z, cfg, t):
    """One version's setup from one zone, or None. Core Varis rules always apply."""
    buy = z["kind"] == "demand"
    trend = ctx["trend"]
    if trend not in ("up", "down") or (buy and trend == "down") or (not buy and trend == "up"):
        return None
    sw = ctx["sweep"]
    if not sw or (buy and sw["type"] != "swept_low") or (not buy and sw["type"] != "swept_high"):
        return None
    if scanner.zone_points(z["strength"]) < 2:              # strong move away (3x+)
        return None
    if cfg["session"] == "ldn_ny" and not (7 <= t.hour < 17):
        return None
    edge = z["top"] if buy else z["bottom"]
    if scanner.too_far(edge, ctx["price"], ctx["adr"]):
        return None
    h = z["top"] - z["bottom"]
    pad = {"zone10": 0.1 * h, "atr15": ctx["atr15"], "atr1h": 0.5 * ctx["atr1h"]}[cfg["stop"]]
    entry = z["top"] if buy else z["bottom"]
    stop = (z["bottom"] - pad) if buy else (z["top"] + pad)
    risk = abs(entry - stop)
    if cfg["target"] == "4h":
        target = ctx["above4h"] if buy else ctx["below4h"]
    elif cfg["target"] == "liq1h":
        target = ctx["liq_above"] if buy else ctx["liq_below"]
    else:
        target = entry + 3 * risk if buy else entry - 3 * risk
    if target is None or (buy and target <= entry) or (not buy and target >= entry):
        return None
    if costs.stop_too_tight(sym, entry, stop):
        return None
    if costs.rr_after_costs(sym, entry, stop, target) < scanner.MIN_RR:
        return None
    return {"symbol": sym, "direction": "BUY" if buy else "SELL", "entry": entry,
            "stop": stop, "target": target, "created": t}


def collect(sym, d1, h1, m15):
    """Replay: at each closed 15m candle, store the context and the zones."""
    d1, h1, m15 = bt.utc(d1), bt.utc(h1), bt.utc(m15)
    start = m15.index[0] + pd.Timedelta(days=bt.WARMUP_DAYS)
    steps, trend_days = [], {}
    for open_ts in m15.index[m15.index >= start][:-1]:
        t = open_ts + pd.Timedelta(minutes=15)
        m = bt.closed_before(m15, t, pd.Timedelta(minutes=15))
        h = bt.closed_before(h1, t, pd.Timedelta(hours=1), keep=bt.H1_KEEP)
        d = bt.closed_before(d1, t, pd.Timedelta(days=1), keep=pd.Timedelta(days=370))
        if len(m) < 100 or len(h) < 100 or len(d) < 30:
            continue
        ctx, mw = context(sym, d, h, m)
        zones = scanner.zones_15m(mw)
        if zones:
            steps.append((t, ctx, zones))
        day = t.normalize()
        if t.hour == 8 and t.minute == 0 and day not in trend_days:
            trend_days[day] = {"trend": ctx["trend"], "price": ctx["price"],
                               "adr": ctx["adr"], "created": t}
    return steps, trend_days


def seen(created):
    return SEEN_FROM <= pd.Timestamp(created) < SEEN_TO


def part(sym, d1, h1, m15):
    m15u = bt.utc(m15)
    t0 = time.time()
    steps, trend_days = collect(sym, d1, h1, m15)
    print(f"{sym}: replay {len(steps)} steps in {time.time() - t0:.0f}s", flush=True)
    out = {"symbol": sym, "data_from": str(m15u.index[0]), "data_to": str(m15u.index[-1]),
           "configs": {}, "trend": None}
    for cfg in CONFIGS:
        first = {}
        for t, ctx, zones in steps:
            for z in zones:
                s = build(sym, ctx, z, cfg, t)
                if s:
                    # one trade per zone: the first moment this version would alert
                    key = (z["kind"], round(z["top"], 6), round(z["bottom"], 6))
                    if key not in first:
                        first[key] = s
        setups = [s for s in first.values() if not seen(s["created"])]
        entry = {"setups": len(setups)}
        for mgmt in MANAGE:
            entry[mgmt] = bt.compact(bt.resolve_all(setups, m15u, mgmt))
        hold_setups = [s for s in setups if s["created"] >= DEV_END]
        rng = random.Random(f"{sym}-{name(cfg)}")
        entry["random_holdout"] = [bt.compact(bt.resolve_all(bt.random_fakes(hold_setups, m15u, rng),
                                                             m15u, "hold"))
                                   for _ in range(RANDOM_RUNS)]
        out["configs"][name(cfg)] = entry
    out["trend"] = bt.compact(bt.resolve_all(bt.trend_fakes(sym, trend_days), m15u, "hold"))
    print(f"{sym}: done in {time.time() - t0:.0f}s", flush=True)
    return out


def summarize(rows, period):
    rows = [r for r in rows if not seen(r["created"])]
    if period == "dev":
        rows = [r for r in rows if pd.Timestamp(r["created"]) < DEV_END]
    else:
        rows = [r for r in rows if pd.Timestamp(r["created"]) >= DEV_END]
    return outcomes.summarize(bt.cap_per_day(rows))


def merge(parts):
    trend_rows = bt._from_compact(sum((p["trend"] for p in parts), []))
    report = {"generated": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
              "markets": [p["symbol"] for p in parts],
              "data_from": min(p["data_from"] for p in parts),
              "data_to": max(p["data_to"] for p in parts),
              "dev_until": str(DEV_END.date()), "costs_are_estimates": costs.COSTS_ARE_ESTIMATES,
              "trend_dev": summarize(trend_rows, "dev"),
              "trend_holdout": summarize(trend_rows, "holdout"), "versions": {}}
    for cfg in CONFIGS:
        n = name(cfg)
        for mgmt in MANAGE:
            r = bt._from_compact(sum((p["configs"][n][mgmt] for p in parts), []))
            report["versions"][f"{n}/{mgmt}"] = {
                "config": dict(cfg, manage=mgmt),
                "dev": summarize(r, "dev"), "holdout": summarize(r, "holdout")}
        rnd = []
        for k in range(RANDOM_RUNS):
            rr = bt._from_compact(sum((p["configs"][n]["random_holdout"][k] for p in parts), []))
            s = outcomes.summarize(bt.cap_per_day([x for x in rr if not seen(x["created"])]))
            if s["trades"]:
                rnd.append(s["avg_r"])
        for mgmt in MANAGE:
            report["versions"][f"{n}/{mgmt}"]["random_holdout_avg_r"] = (
                round(float(np.mean(rnd)), 3) if rnd else None)

    eligible = {k: v for k, v in report["versions"].items()
                if v["dev"].get("trades", 0) >= max(MIN_DEV_TRADES, 1)}
    ranking = sorted(eligible, key=lambda k: eligible[k]["dev"]["avg_r"], reverse=True)
    report["dev_ranking"] = [{"version": k, "dev_avg_r": eligible[k]["dev"]["avg_r"],
                              "dev_trades": eligible[k]["dev"]["trades"]} for k in ranking]
    today = "zone10/4h/all/hold"          # closest to today's strict rules
    report["today_rules"] = {"version": today, **report["versions"][today]}
    if not ranking:
        report["chosen"] = None
        report["verdict"] = {"passes": False, "why": "no version had enough development trades"}
        return report
    best = ranking[0]
    v = report["versions"][best]
    h = v["holdout"]
    rnd = v["random_holdout_avg_r"]
    tr = report["trend_holdout"].get("avg_r")
    passes = (h.get("trades", 0) >= MIN_HOLDOUT_TRADES and h.get("avg_r") is not None
              and h["avg_r"] > 0 and (rnd is None or h["avg_r"] > rnd)
              and (tr is None or h["avg_r"] > tr))
    report["chosen"] = {"version": best, **v}
    report["verdict"] = {
        "passes": bool(passes),
        "why": ("positive on the holdout, enough trades, and better than both baselines"
                if passes else
                f"only {h.get('trades', 0)} holdout trades (need {MIN_HOLDOUT_TRADES})"
                if h.get("trades", 0) < MIN_HOLDOUT_TRADES else
                "on the holdout it is not positive after costs and better than both baselines")}
    print(f"Best on development: {best} dev {v['dev'].get('avg_r')}R over {v['dev'].get('trades')} "
          f"-> holdout {h.get('avg_r')}R over {h.get('trades')} (random {rnd}, trend {tr}) "
          f"-> {'PASSES' if passes else 'does not pass'}")
    return report


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["part"]:
        import history as hist
        sym = args[1].upper()
        d1, h1, m15 = hist.frames(sym)
        issues = hist.sanity(sym, d1, h1, m15)
        if issues:
            print(f"{sym}: DATA PROBLEMS: {'; '.join(issues)}", flush=True)
        if m15.empty:
            raise SystemExit(f"{sym}: no data")
        with open(f"refine-{sym}.json", "w") as f:
            json.dump(part(sym, d1, h1, m15), f, default=str)
    elif args[:1] == ["merge"]:
        parts = [json.load(open(p)) for p in args[1:]]
        rep = merge(parts)
        with open("refine.json", "w") as f:
            json.dump(rep, f, indent=1, default=str)
