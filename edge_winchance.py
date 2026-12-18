"""
edge_winchance.py - an honest win chance for each setup of a version that passed.

Order (fixed in advance; every attempt is logged):
  1. model : small logistic regression on 5-6 traits, fitted on 2021-2026 trades
  2. table : win rate per bucket (higher-timeframe agreement x session x volatility third)
  3. plain : the version's overall win rate
A source is used only if it is CALIBRATED on the untouched pre-2021 trades:
  * 5 to 8 equal-count bins with at least 30 trades each, and in every bin the Wilson
    interval of the real win rate contains the bin's average prediction. The intervals are
    widened for the number of bins (Bonferroni), so a truly calibrated model passes about
    95% of the time overall; plain 95% per bin would fail a perfect model about 1 time in 3
    with 8 bins;
  * it beats the plain win rate on Brier score, and the 5% block-bootstrap lower bound of
    that improvement is above 0.
The number shown is a range: "41% (35-48%, 212 past trades, model)".
"""
import math
from statistics import NormalDist

import numpy as np
import pandas as pd

TRAITS = ["trend_strength", "atr_pct", "htf_agree", "london_ny", "stop_atr", "is_crypto"]
L2 = 1.0
MIN_BIN, MIN_BINS, MAX_BINS = 30, 5, 8
SHRINK_N = 30
BOOT_REPS, BOOT_BLOCK = 1000, 20


def traits_for(tf):
    return [t for t in TRAITS if not (tf == "1d" and t == "london_ny")]


def wilson(wins, n, z=1.96):
    if n <= 0:
        return 0.0, 1.0
    p = wins / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def _xy(rows, traits):
    d = pd.DataFrame(rows)
    X = np.column_stack([pd.to_numeric(d.get(t, np.nan), errors="coerce").to_numpy(float) for t in traits]) \
        if len(d) else np.zeros((0, len(traits)))
    y = (d["r"].to_numpy(float) > 0).astype(float) if len(d) else np.zeros(0)
    return X, y


# ---------------------------------------------------------------- model
def fit(rows, traits):
    X, y = _xy(rows, traits)
    mean = np.nanmean(X, 0) if len(X) else np.zeros(len(traits))
    std = np.nanstd(X, 0) if len(X) else np.ones(len(traits))
    mean, std = np.nan_to_num(mean), np.where(np.nan_to_num(std) > 0, std, np.inf)
    Z = np.nan_to_num((X - mean) / std)
    A = np.column_stack([np.ones(len(Z)), Z])
    w = np.zeros(A.shape[1])
    reg = np.eye(A.shape[1]) * L2
    reg[0, 0] = 0.0
    for _ in range(50):                                     # IRLS (Newton) with ridge penalty
        p = 1 / (1 + np.exp(-(A @ w)))
        W = p * (1 - p) + 1e-9
        H = A.T @ (A * W[:, None]) + reg
        g = A.T @ (y - p) - reg @ w
        step = np.linalg.solve(H, g)
        w += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return {"traits": traits, "intercept": float(w[0]), "coef": [float(x) for x in w[1:]],
            "mean": [float(x) for x in mean], "std": [float(x) if np.isfinite(x) else 0.0 for x in std]}


def predict(model, trait_rows):
    tr = model["traits"]
    X = np.atleast_2d(np.array([[float(r.get(t, np.nan)) if r.get(t) is not None else np.nan for t in tr]
                                for r in trait_rows], float))
    std = np.array([s if s else np.inf for s in model["std"]])
    Z = np.nan_to_num((X - np.array(model["mean"])) / std)
    return 1 / (1 + np.exp(-(model["intercept"] + Z @ np.array(model["coef"]))))


# ---------------------------------------------------------------- table
def _bucket(row, cuts):
    a = row.get("atr_pct")
    third = "?" if a is None or a != a else str(int(np.searchsorted(cuts, a)))
    ln = row.get("london_ny")
    ln = "-" if ln is None or ln != ln else str(int(ln))
    h = row.get("htf_agree")
    h = "?" if h is None or h != h else str(int(h))
    return f"{h}|{ln}|{third}"


def fit_table(rows):
    d = pd.DataFrame(rows)
    base = float((d["r"] > 0).mean()) if len(d) else 0.5
    a = pd.to_numeric(d.get("atr_pct", pd.Series(dtype=float)), errors="coerce").dropna()
    cuts = [float(x) for x in np.quantile(a, [1 / 3, 2 / 3])] if len(a) else [0.33, 0.67]
    cells = {}
    for r in rows:
        k = _bucket(r, cuts)
        n, w = cells.get(k, (0, 0))
        cells[k] = (n + 1, w + (r["r"] > 0))
    table = {}
    for k, (n, w) in cells.items():
        rate = w / n
        if n < SHRINK_N:                                    # few trades: lean on the base rate
            rate = (w + (SHRINK_N - n) * base) / SHRINK_N
        table[k] = {"rate": rate, "n": n}
    return {"cuts": cuts, "cells": table, "base": base}


def predict_table(tab, trait_rows):
    return np.array([tab["cells"].get(_bucket(r, tab["cuts"]), {"rate": tab["base"]})["rate"] for r in trait_rows])


# ---------------------------------------------------------------- calibration
def calibrate(pred, y, base):
    pred, y = np.asarray(pred, float), np.asarray(y, float)
    n = len(y)
    k = min(MAX_BINS, n // MIN_BIN)
    out = {"n": int(n), "bins": [], "ok": False}
    if k < MIN_BINS:
        out["reason"] = f"too few trades to check ({n}; need {MIN_BINS * MIN_BIN})"
        return out
    order = np.argsort(pred, kind="stable")
    z = NormalDist().inv_cdf(1 - 0.025 / k)
    for part in np.array_split(order, k):
        wins, m = float(y[part].sum()), len(part)
        lo, hi = wilson(wins, m, z)
        mp = float(pred[part].mean())
        out["bins"].append({"n": m, "predicted": mp, "actual": wins / m, "lo": lo, "hi": hi,
                            "pass": lo <= mp <= hi})
    brier = float(np.mean((pred - y) ** 2))
    brier0 = float(np.mean((base - y) ** 2))
    gain = (base - y) ** 2 - (pred - y) ** 2                 # positive = better than plain
    rng = np.random.default_rng(0)
    nb = max(1, n // BOOT_BLOCK)
    starts = np.arange(0, n, BOOT_BLOCK)
    means = []
    for _ in range(BOOT_REPS):
        pick = rng.choice(starts, size=nb)
        idx = np.concatenate([np.arange(s, min(s + BOOT_BLOCK, n)) for s in pick])
        means.append(gain[idx].mean())
    lower = float(np.quantile(means, 0.05))
    out.update({"brier": brier, "brier_plain": brier0,
                "skill": 1 - brier / brier0 if brier0 else 0.0, "skill_lower": lower,
                "ok": all(b["pass"] for b in out["bins"]) and brier < brier0 and lower > 0})
    return out


def build(pick_rows, final_rows, tf):
    """Choose the win-chance source for one version. Rows must be in time order."""
    traits = traits_for(tf)
    base = float(np.mean([r["r"] > 0 for r in pick_rows])) if pick_rows else 0.5
    y = np.array([r["r"] > 0 for r in final_rows], float)
    attempts = []
    model = fit(pick_rows, traits)
    cal = calibrate(predict(model, final_rows) if final_rows else [], y, base)
    attempts.append({"source": "model", "ok": cal["ok"], "calibration": cal})
    if cal["ok"]:
        return {"source": "model", "model": model, "plain": base, "n": len(pick_rows),
                "calibration": cal, "attempts": attempts}
    tab = fit_table(pick_rows)
    cal = calibrate(predict_table(tab, final_rows) if final_rows else [], y, base)
    attempts.append({"source": "table", "ok": cal["ok"], "calibration": cal})
    if cal["ok"]:
        return {"source": "table", "table": tab, "plain": base, "n": len(pick_rows),
                "calibration": cal, "attempts": attempts}
    return {"source": "plain", "plain": base, "n": len(pick_rows), "attempts": attempts}


def chance(wc, traits):
    """(probability, low, high, source, past_trades) for one live setup."""
    n = wc.get("n", 0)
    if wc["source"] == "model":
        p = float(predict(wc["model"], [traits])[0])
        bins = wc["calibration"]["bins"]
        b = min(bins, key=lambda x: abs(x["predicted"] - p))
        m = b["n"]
    elif wc["source"] == "table":
        tab = wc["table"]
        cell = tab["cells"].get(_bucket(traits, tab["cuts"]), {"rate": tab["base"], "n": n})
        p, m = float(cell["rate"]), max(int(cell["n"]), 1)
    else:
        p, m = float(wc["plain"]), max(n, 1)
    lo, hi = wilson(p * m, m)
    return p, lo, hi, wc["source"], int(m)


def break_even(target_r, cost_r):
    """Win rate needed to break even: (1 + cost) / (target + 1)."""
    if not target_r or target_r != target_r:
        return None
    return (1 + cost_r) / (target_r + 1)
