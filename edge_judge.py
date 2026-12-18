"""
edge_judge.py - decides which Edge Search versions are real, with luck checks.

Picking (2021-2026): every gate in the plan, ranked by the t-stat of the version's DAILY
result (all markets added up per calendar day, 0 on flat days), so trades that overlap in
time across markets aren't counted as independent. Before anything is forwarded:
  * Deflated Sharpe >= 0.95 (Bailey & Lopez de Prado), N = every version ever tried
  * PBO <= 0.10 (probability of backtest overfitting, CSCV with 16 blocks) across all
    versions; if it fails, nothing is forwarded.
At most 3 versions go forward.

Final (pre-2021, run once): each forwarded version vs its random baseline with a stationary
block bootstrap over days, Holm-corrected. Verdict pass / fail / inconclusive (too little
old data to judge: fewer than 50 trades or fewer days than the minimum track record length;
a version that loses money on the old data is a fail even when the data is short).

A result row is a dict with symbol, entry_time, exit_time, r (and for xmom, offset).
"""
import itertools
import math
from statistics import NormalDist

import numpy as np
import pandas as pd

import edge_data

N01 = NormalDist()
HALF_SPLIT = pd.Timestamp("2024-01-01", tz="UTC")
MIN_TRADES_PICK, MIN_TRADES_FINAL = 100, 50
RANDOM_MARGIN = 0.05
MAX_DD_R = 20.0
GROUP_MIN = 30
MAX_FORWARD = 3
DSR_MIN, PBO_MAX, PBO_BLOCKS = 0.95, 0.10, 16
ALPHA = 0.05
BOOT_REPS, BOOT_BLOCK = 5000, 10
MINTRL_HAIRCUT = 0.5
XMOM_OFFSETS_MIN = 5
PRIOR_TRIALS = 24 + 36 + 2        # A/B/C contest + Varis refine + 2-year backtest


# ---------------------------------------------------------------- basics
def _df(rows):
    if not rows:
        return pd.DataFrame(columns=["symbol", "entry_time", "exit_time", "r"])
    d = pd.DataFrame(rows)
    for col in ("entry_time", "exit_time"):
        d[col] = pd.to_datetime(d[col], utc=True)
    return d


def _avg(x):
    return float(np.mean(x)) if len(x) else None


def max_drawdown(r):
    if len(r) == 0:
        return None
    eq = np.cumsum(np.asarray(r, float))
    peak = np.maximum.accumulate(np.r_[0.0, eq])[1:]
    return float(np.max(peak - eq)) if len(eq) else 0.0


def without_top(r, share=0.05):
    r = np.sort(np.asarray(r, float))
    k = int(math.ceil(len(r) * share))
    return _avg(r[:-k] if k else r)


def daily(rows, start, end):
    """Calendar-day series of summed R (by exit day), 0 on days with no exits."""
    days = pd.date_range(start.normalize(), end.normalize(), freq="1D", tz="UTC", inclusive="left")
    d = _df(rows)
    s = pd.Series(0.0, index=days)
    if len(d):
        g = d.groupby(d["exit_time"].dt.normalize())["r"].sum()
        s = s.add(g.reindex(days).fillna(0.0), fill_value=0.0)
    return s


def version_daily(rows, start, end, cross=False):
    """xmom: average of the 7 rebalance-weekday runs; others: plain daily series."""
    if not cross:
        return daily(rows, start, end)
    d = _df(rows)
    offs = sorted(d["offset"].unique()) if len(d) else []
    if not offs:
        return daily([], start, end)
    return sum(daily(d[d["offset"] == o].to_dict("records"), start, end) for o in offs) / len(offs)


def t_stat(series):
    x = np.asarray(series, float)
    if len(x) < 3 or np.std(x, ddof=1) == 0:
        return None
    return float(np.mean(x) / np.std(x, ddof=1) * math.sqrt(len(x)))


def _moments(x):
    x = np.asarray(x, float)
    sd = np.std(x, ddof=1)
    if sd == 0 or len(x) < 4:
        return 0.0, 0.0, 3.0
    z = (x - x.mean()) / sd
    return float(x.mean() / sd), float(np.mean(z ** 3)), float(np.mean(z ** 4))


def deflated_sharpe(series, n_trials, sr_variance):
    """Probability the true per-day Sharpe beats the best Sharpe expected from luck alone."""
    sr, skew, kurt = _moments(series)
    T = len(series)
    if T < 4 or n_trials < 2:
        return None
    g = 0.5772156649
    sr0 = math.sqrt(max(sr_variance, 0.0)) * ((1 - g) * N01.inv_cdf(1 - 1 / n_trials)
                                              + g * N01.inv_cdf(1 - 1 / (n_trials * math.e)))
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0:
        return None
    return float(N01.cdf((sr - sr0) * math.sqrt(T - 1) / math.sqrt(denom)))


def pbo(matrix, blocks=PBO_BLOCKS):
    """Probability of backtest overfitting via CSCV. matrix: days x versions."""
    M = np.asarray(matrix, float)
    T, N = M.shape
    if N < 2 or T < blocks * 5:
        return None
    edges = np.linspace(0, T, blocks + 1).astype(int)
    s1 = np.array([M[a:b].sum(0) for a, b in zip(edges[:-1], edges[1:])])
    s2 = np.array([(M[a:b] ** 2).sum(0) for a, b in zip(edges[:-1], edges[1:])])
    n = np.diff(edges)
    lam = []
    for combo in itertools.combinations(range(blocks), blocks // 2):
        is_ = np.zeros(blocks, bool)
        is_[list(combo)] = True

        def sharpe(mask):
            cnt = n[mask].sum()
            mu = s1[mask].sum(0) / cnt
            var = s2[mask].sum(0) / cnt - mu ** 2
            return mu / np.sqrt(np.where(var > 0, var, np.inf))
        best = int(np.argmax(sharpe(is_)))
        oos = sharpe(~is_)
        rank = (oos < oos[best]).sum() + 1           # 1 = worst
        w = rank / (N + 1)
        lam.append(math.log(w / (1 - w)))
    return float(np.mean(np.array(lam) <= 0))


def holm(pvalues, alpha=ALPHA):
    """{name: rejected?} with Holm's step-down."""
    items = sorted(pvalues.items(), key=lambda kv: (kv[1] is None, kv[1] if kv[1] is not None else 1.0))
    m, out, still = len(items), {}, True
    for k, (name, p) in enumerate(items):
        still = still and p is not None and p <= alpha / (m - k)
        out[name] = bool(still)
    return out


def bootstrap_p(diff, reps=BOOT_REPS, block=BOOT_BLOCK, seed=0):
    """One-sided p that the mean daily difference (version - random) is <= 0.
    Stationary bootstrap (Politis-Romano) with mean block length `block` days."""
    d = np.asarray(diff, float)
    T = len(d)
    if T < 10:
        return None
    rng = np.random.default_rng(seed)
    centred = d - d.mean()
    idx = rng.integers(0, T, size=reps)
    total = centred[idx].copy()
    pnew = 1.0 / block
    for _ in range(1, T):
        jump = rng.random(reps) < pnew
        idx = np.where(jump, rng.integers(0, T, size=reps), (idx + 1) % T)
        total += centred[idx]
    means = total / T
    return float((np.sum(means >= d.mean()) + 1) / (reps + 1))


def min_track_record(series, haircut=MINTRL_HAIRCUT, alpha=ALPHA):
    """Days needed to be (1-alpha) sure a Sharpe of `haircut` x the observed one is > 0."""
    sr, skew, kurt = _moments(series)
    sr *= haircut
    if sr <= 0:
        return math.inf
    z = N01.inv_cdf(1 - alpha)
    return float(1 + (1 - skew * sr + (kurt - 1) / 4 * sr ** 2) * (z / sr) ** 2)


# ---------------------------------------------------------------- per version
def metrics(rows):
    d = _df(rows)
    r = d["r"].to_numpy(float) if len(d) else np.array([])
    return {"trades": int(len(r)), "win_rate": _avg(r > 0) if len(r) else None,
            "avg_r": _avg(r), "max_dd_r": max_drawdown(r[np.argsort(d["exit_time"].to_numpy())] if len(r) else r),
            "without_top5": without_top(r) if len(r) else None}


def groups(rows):
    d = _df(rows)
    out = {}
    for g, members in edge_data.GROUPS.items():
        x = d[d["symbol"].isin(members)]["r"].to_numpy(float) if len(d) else np.array([])
        out[g] = {"n": int(len(x)), "avg_r": _avg(x)}
    return out


def groups_ok(gr):
    tested = [v for v in gr.values() if v["n"] >= GROUP_MIN]
    return bool(tested) and all(v["avg_r"] > 0 for v in tested)


def random_avg(runs):
    vals = [m for m in (_avg(_df(run)["r"].to_numpy(float)) for run in runs) if m is not None]
    return _avg(vals)


def _per_offset(rows):
    d = _df(rows)
    if "offset" not in d or not len(d):
        return {}
    return {int(o): _avg(g["r"].to_numpy(float)) for o, g in d.groupby("offset")}


def summarize(res, start, end, cross=False):
    rows = res["rows"]
    m = metrics(rows)
    d = _df(rows)
    if cross and len(d):
        m["trades"] = int(round(len(d) / max(1, d["offset"].nunique())))   # per weekday run
    m["groups"] = groups(rows)
    m["halves"] = [_avg(d[d["entry_time"] < HALF_SPLIT]["r"].to_numpy(float)) if len(d) else None,
                   _avg(d[d["entry_time"] >= HALF_SPLIT]["r"].to_numpy(float)) if len(d) else None]
    m["random_avg"] = random_avg(res.get("random", []))
    if res.get("random_times"):
        m["random_times_avg"] = random_avg(res["random_times"])
    m["stress_avg_r"] = _avg(_df(res.get("stress_rows", []))["r"].to_numpy(float)) if res.get("stress_rows") else None
    ser = version_daily(rows, start, end, cross)
    m["t_daily"] = t_stat(ser)
    if m["trades"]:
        m["max_dd_r"] = max_drawdown(ser.to_numpy())      # on the daily series (xmom: weekday average)
    if cross:
        po = _per_offset(rows)
        m["offsets_positive"] = int(sum(1 for v in po.values() if v is not None and v > 0))
        m["offsets"] = po
    return m, ser


def _gt(x, y):
    return x is not None and y is not None and x > y


# ---------------------------------------------------------------- picking
def pick(results, versions, start, end, n_trials=None):
    """results: {name: {"rows", "random", "random_times"?, "stress_rows"?}}.
    versions: {name: version dict}. Returns the picking table, PBO, forwarded list."""
    n_trials = n_trials or (len(versions) + PRIOR_TRIALS)
    table, series = [], {}
    for name, v in versions.items():
        cross = v["family"] == "xmom"
        m, ser = summarize(results.get(name, {"rows": []}), start, end, cross)
        series[name] = ser
        gates = {
            "trades": m["trades"] >= MIN_TRADES_PICK,
            "profitable": _gt(m["avg_r"], 0),
            "both_halves": all(_gt(h, 0) for h in m["halves"]),
            "beats_random": m["avg_r"] is not None and m["random_avg"] is not None
            and m["avg_r"] - m["random_avg"] >= RANDOM_MARGIN,
            "without_top5": _gt(m["without_top5"], 0),
            "max_dd": m["max_dd_r"] is not None and m["max_dd_r"] <= MAX_DD_R,
            "groups": groups_ok(m["groups"]),
        }
        if cross:
            gates["weekdays"] = m.get("offsets_positive", 0) >= XMOM_OFFSETS_MIN
        table.append({"name": name, "family": v["family"], "tf": v["tf"], "param": v["param"],
                      **m, "gates": gates, "candidate": all(gates.values())})
    mat = pd.DataFrame(series).fillna(0.0)
    sr_list = [_moments(mat[c])[0] for c in mat.columns]
    sr_var = float(np.var(sr_list, ddof=1)) if len(sr_list) > 1 else 0.0
    for row in table:
        row["dsr"] = deflated_sharpe(mat[row["name"]], n_trials, sr_var)
    p = pbo(mat.to_numpy())
    cands = sorted([r for r in table if r["candidate"] and (r["dsr"] or 0) >= DSR_MIN],
                   key=lambda r: -(r["t_daily"] or -1e9))
    forwarded = [] if (p is None or p > PBO_MAX) else [r["name"] for r in cands[:MAX_FORWARD]]
    return {"table": table, "pbo": p, "n_trials": n_trials, "forwarded": forwarded,
            "pick_sharpe": {r["name"]: _moments(mat[r["name"]])[0] for r in table},
            "series": series}


# ---------------------------------------------------------------- final
def final(results, versions, forwarded, pick_series, start, end, seeds=(0, 1)):
    """Judge the forwarded versions once on the untouched years."""
    out, pvals = {}, {}
    for name in forwarded:
        v = versions[name]
        cross = v["family"] == "xmom"
        res = results.get(name, {"rows": []})
        keep = lambda rows: [x for x in rows if x["symbol"] not in edge_data.FINAL_EXCLUDED]
        res = {**res, "rows": keep(res.get("rows", [])),
               "random": [keep(run) for run in res.get("random", [])],
               "stress_rows": keep(res.get("stress_rows", []))}
        m, ser = summarize(res, start, end, cross)
        d = _df(res["rows"])
        first = d["entry_time"].min() if len(d) else end
        active = ser[ser.index >= first.normalize()] if len(d) else ser.iloc[0:0]
        rnd = [version_daily(run, start, end, cross) for run in res["random"]] or [ser * 0]
        rnd_mean = sum(rnd) / len(rnd)
        diff = (ser - rnd_mean)[active.index] if len(active) else active
        ps = [bootstrap_p(diff, seed=s) for s in seeds]
        p = max(ps) if all(x is not None for x in ps) else None
        pvals[name] = p
        mintrl = min_track_record(pick_series[name]) if name in pick_series else math.inf
        checks = {
            "trades": m["trades"] >= MIN_TRADES_FINAL,
            "profitable": _gt(m["avg_r"], 0),
            "beats_random": m["avg_r"] is not None and m["random_avg"] is not None
            and m["avg_r"] - m["random_avg"] >= RANDOM_MARGIN,
            "costs_stress": _gt(m["stress_avg_r"], 0),
            "max_dd": m["max_dd_r"] is not None and m["max_dd_r"] <= MAX_DD_R,
            "groups": groups_ok(m["groups"]),
            "track_record": len(active) >= mintrl,
        }
        out[name] = {**m, "p_value": p, "p_values_by_seed": ps, "days": int(len(active)),
                     "min_track_record_days": None if math.isinf(mintrl) else round(mintrl),
                     "checks": checks}
    rejected = holm(pvals)
    for name, row in out.items():
        row["checks"]["luck_test"] = rejected.get(name, False)
        too_short = not row["checks"]["trades"] or not row["checks"]["track_record"]
        losing = not row["checks"]["profitable"] or not row["checks"]["costs_stress"]
        if all(row["checks"].values()):
            row["verdict"] = "pass"
        elif too_short and not losing:          # a loser is a fail, however little data
            row["verdict"] = "inconclusive"
        else:
            row["verdict"] = "fail"
        row["passes"] = row["verdict"] == "pass"
    return out
