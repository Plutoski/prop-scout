"""
edge_engine.py - turns strategy signals into trades, the same way for every strategy.

Rules (conservative, so results are never flattered):
  * A signal is made on a bar's CLOSE. The trade enters at the NEXT bar's open (market order).
  * Stop is checked first on every bar. If a bar opens beyond the stop (a gap), the fill is
    that open, not the stop. If one bar touches both stop and target, it is a loss.
  * Exits: stop, optional target (in R), "trail:N" (close beyond the prior N-bar low/high),
    "sma:N" (close back through the N-bar average), a per-signal bar limit, or max hold.
  * One open trade per market per version: signals while a trade is open are ignored
    (a signal on the very bar a trade closed is allowed; it enters on the next open).
  * No trade starts before df.attrs["trade_from"]; every trade is closed by the last bar
    before df.attrs["trade_to"].
  * Result in R (1R = entry-to-stop distance) AFTER costs.

Costs: forex and gold use costs.COST (price units). Crypto uses a share of price, so old,
cheaper coin prices aren't overcharged: BTC 0.07%, ETH 0.08%, others costs.PCT_COST.
Crypto before 2020 costs 1.5x as the base case (wider spreads then), 2.0x under stress;
everything else 1.0x base, 1.5x under stress.
"""
import numpy as np
import pandas as pd

import costs

CRYPTO_PCT = {"BTCUSD": 0.0007, "ETHUSD": 0.0008, **costs.PCT_COST}
OLD_CRYPTO_BEFORE = pd.Timestamp("2020-01-01", tz="UTC")


def cost_factor(sym, when, stress=False):
    old_crypto = sym in CRYPTO_PCT and when < OLD_CRYPTO_BEFORE
    if old_crypto:
        return 2.0 if stress else 1.5
    return 1.5 if stress else 1.0


def trade_cost(sym, price, when, stress=False):
    base = CRYPTO_PCT[sym] * abs(price) if sym in CRYPTO_PCT else costs.COST[sym]
    return base * cost_factor(sym, when, stress)


def _parse_exit(spec):
    if not isinstance(spec, str) or ":" not in spec:
        return None, 0
    kind, n = spec.split(":")
    return kind, int(n)


def simulate(sym, df, signals, max_hold, stress=False):
    """df: candles with Open/High/Low/Close and attrs trade_from/trade_to.
    signals: DataFrame with columns i, direction, stop_dist, target_r, exit, max_bars,
    plus any trait columns (copied onto each trade). Returns a list of trade dicts."""
    if signals is None or len(signals) == 0 or df.empty:
        return []
    o, h, l, c = (df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    t = df.index
    n = len(df)
    tf_from = df.attrs.get("trade_from", t[0])
    tf_to = df.attrs.get("trade_to", t[-1] + pd.Timedelta(days=1))
    last_ok = int(np.searchsorted(t.as_unit("ns").asi8, tf_to.value, side="left")) - 1
    roll_cache = {}

    def roll(kind, k):
        key = (kind, k)
        if key not in roll_cache:
            s = df["Low"] if kind == "lo" else df["High"] if kind == "hi" else df["Close"]
            if kind == "sma":
                roll_cache[key] = s.rolling(k).mean().to_numpy(float)
            else:
                f = s.rolling(k).min() if kind == "lo" else s.rolling(k).max()
                roll_cache[key] = f.shift(1).to_numpy(float)      # prior k bars only
        return roll_cache[key]

    traits = [col for col in signals.columns
              if col not in ("i", "direction", "stop_dist", "target_r", "exit", "max_bars")]
    trades, busy_until = [], -1
    for sig in signals.sort_values("i").itertuples(index=False):
        i = int(sig.i)
        if i < busy_until or i + 1 > last_ok or t[i] < tf_from:
            continue
        buy = sig.direction == "BUY"
        e_i = i + 1
        entry, sd = o[e_i], float(sig.stop_dist)
        if not np.isfinite(sd) or sd <= 0 or not np.isfinite(entry):
            continue
        stop = entry - sd if buy else entry + sd
        tr = float(sig.target_r) if sig.target_r == sig.target_r else None
        target = (entry + tr * sd if buy else entry - tr * sd) if tr else None
        kind, k = _parse_exit(sig.exit)
        ref = roll("lo" if buy else "hi", k) if kind == "trail" else roll("sma", k) if kind == "sma" else None
        limit = max_hold if not sig.max_bars or sig.max_bars != sig.max_bars else min(max_hold, int(sig.max_bars))
        end_j = min(e_i + limit - 1, last_ok)
        exit_px, reason, j = None, None, e_i
        for j in range(e_i, end_j + 1):
            if buy:
                if l[j] <= stop:
                    exit_px, reason = (o[j] if o[j] < stop and j > e_i else stop), "stop"
                    break
                if target is not None and h[j] >= target:
                    exit_px, reason = (o[j] if o[j] > target and j > e_i else target), "target"
                    break
            else:
                if h[j] >= stop:
                    exit_px, reason = (o[j] if o[j] > stop and j > e_i else stop), "stop"
                    break
                if target is not None and l[j] <= target:
                    exit_px, reason = (o[j] if o[j] < target and j > e_i else target), "target"
                    break
            if kind == "trail" and np.isfinite(ref[j]) and ((c[j] < ref[j]) if buy else (c[j] > ref[j])):
                exit_px, reason = c[j], "trail"
                break
            if kind == "sma" and np.isfinite(ref[j]) and ((c[j] > ref[j]) if buy else (c[j] < ref[j])):
                exit_px, reason = c[j], "sma"
                break
        if exit_px is None:
            exit_px, reason = c[end_j], ("period_end" if end_j == last_ok and end_j < e_i + limit - 1 else "time")
            j = end_j
        cost = trade_cost(sym, entry, t[e_i], stress)
        move = (exit_px - entry) if buy else (entry - exit_px)
        trade = {"symbol": sym, "direction": sig.direction, "entry_time": t[e_i], "exit_time": t[j],
                 "entry": float(entry), "exit": float(exit_px), "stop_dist": sd,
                 "r": float((move - cost) / sd), "reason": reason}
        for col in traits:
            trade[col] = getattr(sig, col)
        trades.append(trade)
        busy_until = j
    return trades


def random_direction(signals, seed):
    """Same times, stops and exits; random direction (baseline for long-short versions)."""
    rng = np.random.default_rng(seed)
    out = signals.copy()
    out["direction"] = np.where(rng.random(len(out)) < 0.5, "BUY", "SELL")
    return out


def random_times(signals, df, atr, seed, long_only=False):
    """Same number of signals at random bars inside the tradable window, stop sized like the
    real signals (same ATR multiples), same exit rules. long_only: all BUY (baseline for
    long-only versions, so plain crypto drift isn't credited to the rule)."""
    if signals is None or len(signals) == 0:
        return signals
    rng = np.random.default_rng(seed)
    t = df.index.as_unit("ns").asi8
    lo = int(np.searchsorted(t, df.attrs.get("trade_from", df.index[0]).value))
    hi = int(np.searchsorted(t, df.attrs.get("trade_to", df.index[-1] + pd.Timedelta(days=1)).value)) - 2
    if hi <= lo:
        return signals.iloc[0:0]
    a = np.asarray(atr, float)
    mult = (signals["stop_dist"].to_numpy(float) / a[signals["i"].to_numpy(int)])
    mult = mult[np.isfinite(mult)]
    if len(mult) == 0:
        return signals.iloc[0:0]
    rows = signals.sample(n=len(signals), replace=True, random_state=int(rng.integers(1 << 31))).reset_index(drop=True)
    idx = rng.integers(lo, hi, size=len(rows))
    rows["i"] = idx
    rows["stop_dist"] = rng.choice(mult, size=len(rows)) * a[idx]
    rows["direction"] = "BUY" if long_only else np.where(rng.random(len(rows)) < 0.5, "BUY", "SELL")
    return rows[np.isfinite(rows["stop_dist"].to_numpy(float))]
