"""
outcomes.py - what happened to a setup after it was found, using later 15m candles.

Used by BOTH the backtest and the live track record, so they score trades the same way.

Rules (all chosen to be conservative, so results are never flattered):
  * The order is a LIMIT at `entry`. It fills when a candle trades through entry.
  * Before it fills, the order is cancelled if price reaches the target first
    (the move happened without us) or if it has waited longer than `expiry_hours`.
  * On the candle that fills it, touching the stop counts as a loss. Touching the
    target on that same candle does NOT count as a win (we can't know the order).
  * When one candle touches both stop and target, it counts as a loss.
  * Result is in R (1R = entry-to-stop distance), AFTER costs from costs.py.

Three ways to manage an open trade:
  "hold"  - stop or target, nothing in between.
  "jaybe" - Jaybe FX's rule: at 1:1, close half and move the stop to break-even.
  "swift" - the signal format shown to users since 18 Dec 2026: TP1 at 1:1 (close half,
            stop to break-even), TP2 at the target, and the trade is closed at the
            candle's close 48 hours after it filled if neither target nor stop was hit.
"""
import pandas as pd

import costs

EXPIRY_HOURS = 24
MAX_HOLD_DAYS = 5
SWIFT_HOLD_HOURS = 48


def resolve(setup, after, management="hold", expiry_hours=EXPIRY_HOURS):
    """setup: dict with symbol, direction, entry, stop, target, created (timestamp).
    after: 15m candles that OPENED at or after `created`, oldest first."""
    buy = setup["direction"] == "BUY"
    entry, stop, target = setup["entry"], setup["stop"], setup["target"]
    risk = abs(entry - stop)
    if risk <= 0:
        return {"status": "invalid", "r": None}
    rr = abs(target - entry) / risk
    cost_r = costs.cost_in_r(setup["symbol"], entry, stop)
    one_r = entry + risk if buy else entry - risk
    created = pd.Timestamp(setup["created"])

    # numpy arrays: the same rules, without pandas overhead (the backtest runs this a lot)
    after = after.iloc[:4 * expiry_hours + 96 * MAX_HOLD_DAYS + 8]
    ts = after.index
    t_ns = ts.as_unit("ns").asi8          # index may be in us or ns: compare in ns
    hi_a, lo_a, cl_a = after["High"].values, after["Low"].values, after["Close"].values
    expiry_ns = (created + pd.Timedelta(hours=expiry_hours)).value
    hold_ns = (pd.Timedelta(hours=SWIFT_HOLD_HOURS) if management == "swift"
               else pd.Timedelta(days=MAX_HOLD_DAYS)).value

    filled = None
    partial = False
    cur_stop = stop
    for i in range(len(t_ns)):
        hi, lo = hi_a[i], lo_a[i]
        if filled is None:
            if t_ns[i] > expiry_ns:
                return {"status": "expired", "r": None}
            reached_target = hi >= target if buy else lo <= target
            touched_entry = lo <= entry if buy else hi >= entry
            if touched_entry:
                filled = i
                hit_stop = lo <= stop if buy else hi >= stop
                if hit_stop:
                    return _done("loss", -1.0 - cost_r, ts[filled], ts[i])
                continue
            if reached_target:
                return {"status": "cancelled", "r": None}
            continue

        if t_ns[i] - t_ns[filled] > hold_ns:
            return _mark(setup, cl_a[i], ts[filled], ts[i], partial, cost_r)

        hit_stop = lo <= cur_stop if buy else hi >= cur_stop
        hit_target = hi >= target if buy else lo <= target
        if management in ("jaybe", "swift") and not partial:
            hit_one_r = hi >= one_r if buy else lo <= one_r
            if hit_stop:
                return _done("loss", -1.0 - cost_r, ts[filled], ts[i])
            if hit_one_r:
                partial, cur_stop = True, entry       # half off at +1R, rest at break-even
            continue
        if hit_stop:
            if partial:
                return _done("half_win", 0.5 * 1.0 - cost_r, ts[filled], ts[i])   # half at +1R, half at entry
            return _done("loss", -1.0 - cost_r, ts[filled], ts[i])
        if hit_target:
            gross = 0.5 * 1.0 + 0.5 * rr if partial else rr
            return _done("win", gross - cost_r, ts[filled], ts[i])

    if filled is None:
        return {"status": "pending", "r": None}
    return {"status": "open", "r": None, "filled_at": str(ts[filled])}


def _done(status, r, filled_at, closed_at):
    return {"status": status, "r": round(r, 3),
            "filled_at": str(filled_at), "closed_at": str(closed_at)}


def _mark(setup, close, filled_at, ts, partial, cost_r):
    """Held too long: close at this candle's close."""
    buy = setup["direction"] == "BUY"
    risk = abs(setup["entry"] - setup["stop"])
    move = (float(close) - setup["entry"]) if buy else (setup["entry"] - float(close))
    gross = move / risk
    if partial:
        gross = 0.5 * 1.0 + 0.5 * max(gross, 0.0)
    return _done("timeout", gross - cost_r, filled_at, ts)


def summarize(results):
    """Numbers that decide whether a strategy is worth anything."""
    closed = [r for r in results if r.get("r") is not None]
    n = len(closed)
    if not n:
        return {"trades": 0}
    rs = [r["r"] for r in closed]
    wins = sum(1 for x in rs if x > 0)
    equity, peak, worst_dd = 0.0, 0.0, 0.0
    streak = worst_streak = 0
    for x in rs:
        equity += x
        peak = max(peak, equity)
        worst_dd = min(worst_dd, equity - peak)
        streak = streak + 1 if x < 0 else 0
        worst_streak = max(worst_streak, streak)
    mean = sum(rs) / n
    var = sum((x - mean) ** 2 for x in rs) / (n - 1) if n > 1 else 0.0
    t = mean / ((var ** 0.5) / n ** 0.5) if var > 0 else 0.0
    return {"trades": n, "win_rate": round(wins / n, 3), "avg_r": round(mean, 3),
            "total_r": round(sum(rs), 2), "worst_drawdown_r": round(worst_dd, 2),
            "worst_losing_streak": worst_streak, "t_stat": round(t, 2),
            "signals_not_filled": sum(1 for r in results
                                      if r.get("status") in ("expired", "cancelled"))}
