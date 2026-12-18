"""
edge_families.py - the 20 pre-registered Edge Search versions and their signals.

Fixed on 18 Dec 2026 BEFORE any result was seen (plan: design/plans/2026-12-18-edge-search.md,
Revision 1). Do not change rules or grids after results are in; a change means a new run
with a new, larger trial count.

  trend/{1h,4h,1d}/{20,55,100}   channel breakout, long and short, 2xATR stop, trailing exit
  trend_long/1d/{55,100}         crypto only, buys only

Change on 18 Dec 2026, made BEFORE any result was looked at: the planned "ens" version
(enter when 2 of the 20/55/100 channels break) turned out to be identical to N=55 (a 55-bar
break always includes the 20-bar break, and a 100-bar break always includes the 55), so it
was replaced by N=100. A first pick run with the identical "ens" finished on GitHub; its
output was never opened and is overwritten by the corrected run.
  xmom/1d/{7,14,21}              crypto only: long 2 strongest, short 2 weakest coins, weekly
  meanrev/{1h,4h,1d}/{5,10}      RSI(2) fade with the 200-bar trend. Expected to FAIL (control).

Every signal carries the traits the win-chance model uses (edge_winchance.TRAITS).
"""
import numpy as np
import pandas as pd

import edge_data

ATR_N = 20
XMOM_HOLD = 7
MAX_HOLD = {"1h": 120, "4h": 90, "1d": 60}


def _v(family, tf, param):
    return {"name": f"{family}/{tf}/{param}", "family": family, "tf": tf, "param": param}


VERSIONS = ([_v("trend", tf, p) for tf in ("1h", "4h", "1d") for p in (20, 55, 100)]
            + [_v("trend_long", "1d", p) for p in (55, 100)]
            + [_v("xmom", "1d", p) for p in (7, 14, 21)]
            + [_v("meanrev", tf, p) for tf in ("1h", "4h", "1d") for p in (5, 10)])
BY_NAME = {v["name"]: v for v in VERSIONS}
LONG_ONLY = {"trend_long"}
CROSS_MARKET = {"xmom"}


# ---------------------------------------------------------------- indicators
def atr(df, n=ATR_N):
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def rsi(close, n=2):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0).where(dn.notna())


def traits(df, tf, sym, daily):
    """Per-bar traits, known at the bar's close."""
    a = atr(df)
    sma50 = df["Close"].rolling(50).mean()
    out = pd.DataFrame(index=df.index)
    out["trend_strength"] = (df["Close"] - sma50) / a
    out["atr_pct"] = a.rolling(250, min_periods=50).rank(pct=True)
    d_slope = np.sign(daily["Close"].rolling(50).mean().diff(5))
    if tf == "1d":
        out["htf_slope"] = d_slope.reindex(df.index).to_numpy()
    else:
        known = d_slope.shift(1)                      # yesterday's finished daily candle
        out["htf_slope"] = known.reindex(df.index.floor("D")).to_numpy()
        close_hour = (df.index + pd.Timedelta(tf)).hour
        out["london_ny"] = ((close_hour >= 7) & (close_hour <= 17)).astype(float)
    out["is_crypto"] = float(sym in edge_data.CRYPTO)
    out["atr"] = a
    return out


def _rows(df, tr, mask, direction, stop_mult, exit_, max_bars=np.nan, target_r=np.nan):
    idx = np.flatnonzero(mask.to_numpy(bool))
    if len(idx) == 0:
        return pd.DataFrame()
    t = tr.iloc[idx]
    rows = pd.DataFrame({"i": idx, "direction": direction,
                         "stop_dist": stop_mult * t["atr"].to_numpy(),
                         "target_r": target_r, "exit": exit_, "max_bars": max_bars})
    sgn = 1.0 if direction == "BUY" else -1.0
    rows["trend_strength"] = sgn * t["trend_strength"].to_numpy()       # aligned with the trade
    rows["atr_pct"] = t["atr_pct"].to_numpy()
    rows["htf_agree"] = (t["htf_slope"].to_numpy() == sgn).astype(float)
    if "london_ny" in t:
        rows["london_ny"] = t["london_ny"].to_numpy()
    rows["stop_atr"] = stop_mult
    rows["is_crypto"] = t["is_crypto"].to_numpy()
    return rows


def _fresh(cond):
    return cond & ~cond.shift(1, fill_value=False)


# ---------------------------------------------------------------- families
def signals(version, sym, bars):
    """Signals for one single-market version (not xmom). Empty DataFrame if none."""
    fam, tf, p = version["family"], version["tf"], version["param"]
    if not bars or tf not in bars:
        return pd.DataFrame()
    if fam in LONG_ONLY and sym not in edge_data.CRYPTO:
        return pd.DataFrame()
    df = bars[tf]
    if len(df) < 60:
        return pd.DataFrame()
    tr = traits(df, tf, sym, bars["1d"])
    c = df["Close"]
    parts = []
    if fam in ("trend", "trend_long"):
        up = c > df["High"].rolling(p).max().shift(1)
        dn = c < df["Low"].rolling(p).min().shift(1)
        ex = f"trail:{p // 2}"
        parts.append(_rows(df, tr, _fresh(up), "BUY", 2.0, ex))
        if fam == "trend":
            parts.append(_rows(df, tr, _fresh(dn), "SELL", 2.0, ex))
    elif fam == "meanrev":
        r2, sma200 = rsi(c), c.rolling(200).mean()
        parts.append(_rows(df, tr, (r2 < p) & (c > sma200), "BUY", 2.5, "sma:5", max_bars=10))
        parts.append(_rows(df, tr, (r2 > 100 - p) & (c < sma200), "SELL", 2.5, "sma:5", max_bars=10))
    else:
        raise ValueError(f"not a single-market family: {fam}")
    parts = [x for x in parts if len(x)]
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True).sort_values("i").reset_index(drop=True)
    return out[np.isfinite(out["stop_dist"].to_numpy(float)) & (out["stop_dist"] > 0)]


def xmom_signals(version, bars_by_sym, offset):
    """Crypto cross-market momentum on daily candles. offset 0..6 = rebalance weekday.
    Returns {sym: signals}."""
    look = int(version["param"])
    daily = {s: b["1d"] for s, b in bars_by_sym.items() if b and s in edge_data.CRYPTO and len(b["1d"]) > look + 30}
    if len(daily) < 4:
        return {}
    ret = pd.DataFrame({s: d["Close"].pct_change(look) for s, d in daily.items()})
    days = ret.index[ret.index.weekday == offset]
    picks = {s: [] for s in daily}
    for day in days:
        r = ret.loc[day].dropna()
        if len(r) < 4:
            continue
        order = r.sort_values()
        for s in order.index[-2:]:
            picks[s].append((day, "BUY"))
        for s in order.index[:2]:
            picks[s].append((day, "SELL"))
    out = {}
    for s, lst in picks.items():
        if not lst:
            continue
        df = daily[s]
        tr = traits(df, "1d", s, df)
        frames = []
        for direction in ("BUY", "SELL"):
            ds = [d for d, k in lst if k == direction]
            mask = pd.Series(df.index.isin(ds), index=df.index)
            frames.append(_rows(df, tr, mask, direction, 3.0, "none", max_bars=XMOM_HOLD))
        frames = [f for f in frames if len(f)]
        if frames:
            sig = pd.concat(frames, ignore_index=True).sort_values("i").reset_index(drop=True)
            out[s] = sig[np.isfinite(sig["stop_dist"].to_numpy(float)) & (sig["stop_dist"] > 0)]
    return out
