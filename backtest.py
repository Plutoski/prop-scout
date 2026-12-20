"""
backtest.py - replays both strategies over the last ~60 days, one 15m candle at a time.

    python backtest.py                       Yahoo, last ~60 days, all markets -> backtest.json
    python backtest.py part EURUSD long      one market, ~2 years (history.py) -> part-EURUSD.json
    python backtest.py merge part-*.json     combine the parts -> backtest.json

On GitHub the 7 markets run as 7 parallel jobs ("part"), then one job merges them.

Honesty rules (kocer guide, sections 04, 05, 08, 10, 17, 20; Jaybe: backtest 100+ trades):
  * At each step the strategy only gets candles that had CLOSED by then. A test
    (test_backtest.py) checks this.
  * Every result is after costs (costs.py, estimates until you add real spreads).
  * Outcomes use the same conservative rules as the live track record (outcomes.py).
  * Max 2 trades a day per strategy (Jaybe's rule), counted by fill time.
  * Two dumb baselines on the same days:
      - random: same moments, same stop and target sizes, random direction (50 runs)
      - trend rule: every day at 08:00 UTC trade the daily trend, stop a quarter of the
        average daily range, target 2R
    A strategy only counts as better if it beats BOTH after costs.
  * Trades from 16-18 Dec 2026 are reported separately: those days were used while
    building and fixing the scanner, so they are not a fair test. Every day after that
    counts again.
"""
import json
import random
import sys
import time
from collections import defaultdict

import numpy as np
import pandas as pd

import costs
import jaybe
import outcomes
import scanner

DEV_FROM = pd.Timestamp("2026-12-16", tz="UTC")   # days used while building and fixing the rules
DEV_TO = pd.Timestamp("2026-12-19", tz="UTC")     # (16-18 Dec); later days are fair again
MAX_PER_DAY = 2
MIN_TRADES = 30
RANDOM_RUNS = 50
WARMUP_DAYS = scanner.M15_DAYS
H1_KEEP = pd.Timedelta(days=scanner.H1_DAYS)


def yahoo_history(sym):
    t = scanner.MARKETS[sym]
    return (scanner.fetch(t, "2y", "1d"), scanner.fetch(t, "730d", "1h"),
            scanner.fetch(t, "60d", "15m"))


def utc(df):
    df = df.copy()
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def _pos(df, ts, side):
    return int(np.searchsorted(df.index.values, np.datetime64(ts.tz_convert(None)), side=side))


def closed_before(df, t, bar, keep=None):
    """Candles that had fully closed at time t (index = candle open time),
    optionally only the last `keep` worth of them."""
    end = _pos(df, t - bar, "right")
    start = _pos(df, t - keep, "left") if keep is not None else 0
    return df.iloc[start:end]


def replay(sym, d1, h1, m15, step_every=1):
    """Returns (setups_A, setups_B, trend_days). Each setup has 'created'."""
    d1, h1, m15 = utc(d1), utc(h1), utc(m15)
    start = m15.index[0] + pd.Timedelta(days=WARMUP_DAYS)
    seen_a, seen_b = {}, {}
    trend_days = {}
    times = m15.index[m15.index >= start]
    for n, open_ts in enumerate(times[:-1]):
        if n % step_every:
            continue
        t = open_ts + pd.Timedelta(minutes=15)                 # this candle just closed
        m = closed_before(m15, t, pd.Timedelta(minutes=15))
        h = closed_before(h1, t, pd.Timedelta(hours=1), keep=H1_KEEP)
        d = closed_before(d1, t, pd.Timedelta(days=1), keep=pd.Timedelta(days=370))
        if len(m) < 100 or len(h) < 100 or len(d) < 30:
            continue
        ra = scanner.analyze(sym, d, h, m)
        for s in ra["setups"]:
            key = (s["direction"], s["entry"], s["stop"])
            if key not in seen_a:
                seen_a[key] = dict(s, symbol=sym, created=t)
        rb = jaybe.analyze(sym, h, m)
        for s in rb["setups"]:
            key = (s["direction"], s["entry"], s["stop"])
            if key not in seen_b:
                seen_b[key] = dict(s, symbol=sym, created=t)
        day = t.normalize()
        if t.hour == 8 and t.minute == 0 and day not in trend_days:
            trend_days[day] = {"trend": ra["daily_trend"], "price": ra["price"],
                               "adr": float((d["High"] - d["Low"]).tail(14).mean()),
                               "created": t}
    return list(seen_a.values()), list(seen_b.values()), trend_days


def future(m15, created):
    """Candles that opened at or after `created` (m15 already in UTC)."""
    return m15.iloc[_pos(m15, pd.Timestamp(created), "left"):]


def resolve_all(setups, m15, management):
    """Outcome of every setup in one market (no daily cap yet: that needs all markets)."""
    out = []
    for s in setups:
        r = outcomes.resolve(s, future(m15, s["created"]), management)
        out.append({"status": r["status"], "r": r.get("r"), "filled_at": r.get("filled_at"),
                    "closed_at": r.get("closed_at"), "created": str(s["created"]),
                    "symbol": s["symbol"], "direction": s["direction"],
                    "rr": s.get("rr"), "score": s.get("score")})
    return out


def cap_per_day(results):
    """Jaybe: max 2 trades a day. Keep the first 2 fills of each UTC day."""
    per_day = defaultdict(int)
    out = []
    for r in sorted(results, key=lambda x: x.get("filled_at") or "9999"):
        if r.get("filled_at"):
            day = r["filled_at"][:10]
            if per_day[day] >= MAX_PER_DAY:
                r = dict(r, status="skipped_daily_limit", r=None)
            else:
                per_day[day] += 1
        out.append(r)
    return out


def random_fakes(setups, m15, rng):
    """Same moments and same stop/target sizes as the real setups, random direction,
    entry at the price of that moment."""
    fake = []
    for s in setups:
        i = _pos(m15, pd.Timestamp(s["created"]), "left")
        if i == 0:
            continue
        price = float(m15["Close"].iloc[i - 1])
        risk = abs(s["entry"] - s["stop"])
        reward = abs(s["target"] - s["entry"])
        up = rng.random() < 0.5
        fake.append({"symbol": s["symbol"], "direction": "BUY" if up else "SELL",
                     "entry": price, "stop": price - risk if up else price + risk,
                     "target": price + reward if up else price - reward,
                     "created": s["created"]})
    return fake


def trend_fakes(sym, trend_days):
    """Every day at 08:00 UTC: trade the daily trend, stop = a quarter of the average
    daily range, target 2R."""
    fake = []
    for d in trend_days.values():
        if d["trend"] not in ("up", "down"):
            continue
        up = d["trend"] == "up"
        risk, p = d["adr"] / 4, d["price"]
        fake.append({"symbol": sym, "direction": "BUY" if up else "SELL", "entry": p,
                     "stop": p - risk if up else p + risk,
                     "target": p + 2 * risk if up else p - 2 * risk, "created": d["created"]})
    return fake


def is_strict(s):
    return s["score"] >= 7 and s.get("score_parts", {}).get("sweep", 0) >= 2


def is_dev(created):
    return DEV_FROM <= pd.Timestamp(created) < DEV_TO


def compact(results):
    """Only what the merge needs, to keep the files small."""
    return [[r.get("created"), r.get("filled_at"), r.get("r")] for r in results]


def part(sym, d1, h1, m15, runs=RANDOM_RUNS):
    """Replay + outcomes for ONE market. The daily cap and the verdicts come in merge()."""
    d1, h1, m15 = utc(d1), utc(h1), utc(m15)
    a, b, td = replay(sym, d1, h1, m15)
    groups = {"A_all": a, "A_strict": [s for s in a if is_strict(s)], "B": b}
    out = {"symbol": sym, "data_from": str(m15.index[0]), "data_to": str(m15.index[-1]),
           "setups_found": {g: len(v) for g, v in groups.items()},
           "trades": {}, "random": {}, "trend": None}
    for g, setups in groups.items():
        out["trades"][g] = {m: resolve_all(setups, m15, m) for m in ("hold", "jaybe")}
        fair = [s for s in setups if not is_dev(s["created"])]
        rng = random.Random(f"{sym}-{g}")
        out["random"][g] = [compact(resolve_all(random_fakes(fair, m15, rng), m15, "hold"))
                            for _ in range(runs)]
    out["trend"] = compact(resolve_all(trend_fakes(sym, td), m15, "hold"))
    return out


def _from_compact(rows):
    return [{"created": c, "filled_at": f, "r": r, "status": "done" if r is not None else "none"}
            for c, f, r in rows]


def quarter(ts):
    t = pd.Timestamp(ts)
    return f"{t.year}-Q{(t.month - 1) // 3 + 1}"


def merge(parts):
    """All markets together: daily cap, fair/dev split, baselines, verdicts."""
    skipped = {p["symbol"]: p["skipped"] for p in parts if p.get("skipped")}
    parts = [p for p in parts if not p.get("skipped")]
    if not parts:
        raise SystemExit("every market was skipped: no data at all")
    report = {"skipped_markets": skipped,"generated": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
              "data_from": min(p["data_from"] for p in parts),
              "data_to": max(p["data_to"] for p in parts),
              "markets": [p["symbol"] for p in parts],
              "costs_are_estimates": costs.COSTS_ARE_ESTIMATES,
              "dev_days_from": str(DEV_FROM.date()),
              "dev_days_to": str((DEV_TO - pd.Timedelta(days=1)).date()),
              "strategies": {}}
    trend_all = cap_per_day(_from_compact(sum((p["trend"] for p in parts), [])))
    trend = outcomes.summarize([r for r in trend_all if not is_dev(r["created"])])
    report["trend_rule_baseline"] = trend
    for g in ("A_all", "A_strict", "B"):
        entry = {"setups_found": sum(p["setups_found"][g] for p in parts)}
        for mgmt in ("hold", "jaybe"):
            res = cap_per_day(sum((p["trades"][g][mgmt] for p in parts), []))
            fair = [r for r in res if not is_dev(r["created"])]
            dev = [r for r in res if is_dev(r["created"])]
            quarters = sorted({quarter(r["created"]) for r in fair})
            entry[mgmt] = {
                "fair_test": outcomes.summarize(fair),
                "dev_days": outcomes.summarize(dev),
                "by_market": {p["symbol"]: outcomes.summarize([r for r in fair if r["symbol"] == p["symbol"]])
                              for p in parts},
                "by_quarter": {q: outcomes.summarize([r for r in fair if quarter(r["created"]) == q])
                               for q in quarters},
            }
            if mgmt == "hold" and g != "A_all":
                entry["trades"] = res
        runs = min(len(p["random"][g]) for p in parts)
        avgs = []
        for k in range(runs):
            rows = cap_per_day(_from_compact(sum((p["random"][g][k] for p in parts), [])))
            summ = outcomes.summarize(rows)
            if summ["trades"]:
                avgs.append(summ["avg_r"])
        entry["random_baseline"] = {
            "runs": len(avgs), "avg_r": round(float(np.mean(avgs)), 3) if avgs else None,
            "avg_r_best_5pct": round(float(np.percentile(avgs, 95)), 3) if avgs else None}

        def avg(m):
            a_ = entry[m]["fair_test"].get("avg_r")
            return a_ if a_ is not None else float("-inf")
        mgmt_best = max(("hold", "jaybe"), key=avg)
        best = entry[mgmt_best]["fair_test"].get("avg_r")
        n = entry[mgmt_best]["fair_test"].get("trades", 0)
        rnd = entry["random_baseline"]["avg_r"]
        trend_avg = trend.get("avg_r") if trend.get("trades") else None
        beats = (n >= MIN_TRADES and best is not None and best > 0
                 and rnd is not None and best > rnd
                 and (trend_avg is None or best > trend_avg))
        entry["verdict"] = {
            "best_management": mgmt_best, "fair_trades": n, "avg_r": best,
            "beats_baselines": bool(beats),
            "why": ("enough trades, positive after costs and better than both baselines" if beats
                    else f"only {n} fair trades (need {MIN_TRADES})" if n < MIN_TRADES
                    else "not better than the baselines after costs")}
        report["strategies"][g] = entry
        print(f"{g}: {n} fair trades, avg {best}R ({mgmt_best}), random {rnd}R, "
              f"trend {trend_avg}R -> {'BEATS' if beats else 'does not beat'} baselines")
    report["alerts_from"] = [k for k in ("A_strict", "B")
                             if report["strategies"][k]["verdict"]["beats_baselines"]]
    print(f"\nAlerts allowed from: {report['alerts_from'] or 'none (no strategy beat the baselines)'}")
    return report


def write(report, path="backtest.json"):
    with open(path, "w") as f:
        json.dump(report, f, indent=1, default=str)


def run(markets, source="yahoo"):
    """Everything in one process (fine for 60 days; GitHub splits the 2-year run)."""
    t0 = time.time()
    parts = []
    for sym in markets:
        p = run_part(sym, source)
        if p:
            parts.append(p)
            print(f"{sym}: {p['setups_found']} ({time.time() - t0:.0f}s)")
    report = merge(parts)
    report["source"] = source
    report["seconds"] = round(time.time() - t0)
    write(report)
    return report


def run_part(sym, source):
    if source == "long":
        import history as hist
        d1, h1, m15 = hist.frames(sym)
        issues = hist.sanity(sym, d1, h1, m15)
        if issues:
            print(f"{sym}: DATA PROBLEMS: {'; '.join(issues)}")
            if "no data" in issues or "too many missing files" in issues:
                return None
    else:
        d1, h1, m15 = yahoo_history(sym)
    if m15.empty or h1.empty or d1.empty:
        print(f"{sym}: no data, skipped")
        return None
    p = part(sym, d1, h1, m15)
    p["source"] = source
    return p


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["part"]:
        sym, source = args[1].upper(), (args[2] if len(args) > 2 else "yahoo")
        t0 = time.time()
        p = run_part(sym, source)
        if p is None:
            # No usable data (e.g. Dukascopy blocks GitHub for silver): record the market as
            # skipped so the report says so, instead of failing the whole weekly run.
            with open(f"part-{sym}.json", "w") as f:
                json.dump({"symbol": sym, "skipped": "no usable history from the data source"}, f)
            print(f"{sym}: no usable data, recorded as skipped")
            raise SystemExit(0)
        with open(f"part-{sym}.json", "w") as f:
            json.dump(p, f, default=str)
        print(f"{sym}: {p['setups_found']} in {time.time() - t0:.0f}s, "
              f"{p['data_from']} -> {p['data_to']}")
    elif args[:1] == ["merge"]:
        parts = []
        for path in args[1:]:
            with open(path) as f:
                parts.append(json.load(f))
        report = merge(parts)
        report["source"] = parts[0].get("source") if parts else None
        write(report)
    else:
        run([m.upper() for m in args] or list(scanner.MARKETS))
