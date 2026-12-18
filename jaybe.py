"""
jaybe.py - Strategy B: Jaybe FX, "Demand & Supply Made Easy", the 8 steps in code.

  1. Only a trending market (1H: higher highs + higher lows, or lower highs + lower lows)
  2. The two most recent 1H swing highs and lows
  3. The most recent 1H break of structure (BOS): a close beyond an earlier swing
  4. The zone that caused that BOS. A+ only if the move has ALL THREE:
     an impulsive candle, a fair value gap (FVG) and the BOS itself
  5. Wait for price to come back and tap ("mitigate") that 1H zone
  6. On 15m, wait for a market structure shift (MSS): a close beyond the last
     15m swing that formed on the way into the zone
  7. The 15m zone that caused the MSS must have its own FVG, and the low (or high)
     before the MSS must have swept liquidity (an earlier 15m swing low/high)
  8. Limit order at the FVG, stop beyond the 15m low/high, target at the 15m high/low
     (where the pullback started). Minimum 1:2 after costs.
  Risk rule from the book: forex stop loss no bigger than 15 pips.

Choices the book leaves open, made here (tune later, judge only on new data):
  * 1H swings use 3 candles each side; 15m swings use 2.
  * The 1H zone is the last opposite-colour candle before the move, down to the low
    of the move (for demand; mirror for supply).
  * Entry is the near edge of the 15m FVG, so the order fills on the first touch.
  * The MSS must come within 48 hours of the first tap.
No AI here. It is plain rules, so the backtest can test them honestly.
"""
import numpy as np
import pandas as pd

import costs

H1_N = 3
M15_N = 2
IMPULSE_X = 2.0            # impulsive candle: body at least 2x the 20-candle average
MIN_RR = 2.0               # after costs
MAX_FX_STOP_PIPS = 15      # from the book's risk rules
MSS_WITHIN_H = 48


def _arrays(df):
    return (df["Open"].values, df["High"].values, df["Low"].values, df["Close"].values)


def swing_idx(df, n):
    """Indexes of swing highs and lows (confirmed: n candles each side).
    Strictly above the candles before it, so two equal highs count once."""
    _, h, l, _ = _arrays(df)
    highs = [i for i in range(n, len(df) - n)
             if h[i] > max(h[i - n:i]) and h[i] >= max(h[i + 1:i + n + 1])]
    lows = [i for i in range(n, len(df) - n)
            if l[i] < min(l[i - n:i]) and l[i] <= min(l[i + 1:i + n + 1])]
    return highs, lows


def trend_1h(h1):
    """Steps 1-3 together. The trend is the direction of the last 1H break of
    structure (BOS). It only flips when price closes beyond the PROTECTED swing: the
    low (or high) the breaking move started from. A pullback that breaks a small
    swing inside it is just a pullback (Jaybe's charts show exactly that).
    Returns (trend, (swing_index, bos_index)) or (None, None)."""
    _, h, l, c = _arrays(h1)
    up, down = last_bos(h1, "up"), last_bos(h1, "down")

    def origin(bos, trend):
        j, k = bos
        return float(min(l[j:k + 1])) if trend == "up" else float(max(h[j:k + 1]))

    def broken_after(bos, trend):
        lvl = origin(bos, trend)
        return any((c[t] < lvl) if trend == "up" else (c[t] > lvl)
                   for t in range(bos[1] + 1, len(h1)))

    cands = [(b, t) for b, t in ((up, "up"), (down, "down")) if b]
    if not cands:
        return None, None
    cands.sort(key=lambda x: x[0][1])               # oldest BOS first
    if len(cands) == 1:
        bos, trend = cands[0]
        return (None, None) if broken_after(bos, trend) else (trend, bos)
    (old, old_t), (new, new_t) = cands
    if broken_after(old, old_t):                    # the newer break was a real change
        return (None, None) if broken_after(new, new_t) else (new_t, new)
    return old_t, old                               # newer break was inside a pullback


def fvg_in(df, start, end, bullish):
    """First 3-candle fair value gap whose middle candle is in [start+1, end].
    Returns (gap_bottom, gap_top, middle_index) or None."""
    _, h, l, _ = _arrays(df)
    for i in range(max(start + 1, 1), min(end, len(df) - 2) + 1):
        if bullish and l[i + 1] > h[i - 1]:
            return float(h[i - 1]), float(l[i + 1]), i
        if not bullish and h[i + 1] < l[i - 1]:
            return float(h[i + 1]), float(l[i - 1]), i
    return None


def impulsive_in(df, start, end):
    o, _, _, c = _arrays(df)
    body = np.abs(c - o)
    avg = pd.Series(body).rolling(20, min_periods=5).mean().values
    return any(avg[i - 1] and body[i] >= IMPULSE_X * avg[i - 1]
               for i in range(max(start, 6), end + 1))


def order_block(df, origin, bullish, look=5):
    """Last opposite-colour candle at or before the move's origin."""
    o, _, _, c = _arrays(df)
    for j in range(origin, max(origin - look, 0) - 1, -1):
        if (bullish and c[j] < o[j]) or (not bullish and c[j] > o[j]):
            return j
    return origin


def last_bos(h1, trend):
    """Most recent close beyond an earlier confirmed swing, in the trend's direction.
    Returns (swing_index, bos_index) or None."""
    highs, lows = swing_idx(h1, H1_N)
    _, _, _, c = _arrays(h1)
    best = None
    swings_ = highs if trend == "up" else lows
    _, h, l, _ = _arrays(h1)
    for j in swings_:
        level = h[j] if trend == "up" else l[j]
        for k in range(j + H1_N + 1, len(h1)):
            if (trend == "up" and c[k] > level) or (trend == "down" and c[k] < level):
                if best is None or k > best[1]:
                    best = (j, k)
                break
    return best


def analyze(sym, h1, m15):
    """Strategy B on the candles it is given (history cut at 'now' in the backtest)."""
    out = {"symbol": sym, "strategy": "B", "setups": [], "step": None}

    def stop(step, reason):
        out["step"], out["reason"] = step, reason
        return out

    trend, bos = trend_1h(h1)
    out["trend_1h"] = trend
    if trend is None:
        return stop(1, "1H is not trending (no break of structure with higher lows / lower highs)")
    bull = trend == "up"
    j, k = bos
    o, h, l, c = _arrays(h1)
    origin = j + int(np.argmin(l[j:k + 1])) if bull else j + int(np.argmax(h[j:k + 1]))
    if not impulsive_in(h1, origin + 1, k):
        return stop(4, "the move that broke structure was not impulsive")
    if not fvg_in(h1, origin, k, bull):
        return stop(4, "the move that broke structure left no fair value gap")
    ob = order_block(h1, origin, bull)
    if bull:
        z_top, z_bot = float(h[ob]), float(min(l[ob:origin + 1]))
    else:
        z_top, z_bot = float(max(h[ob:origin + 1])), float(l[ob])
    out["zone_1h"] = {"top": round(z_top, 5), "bottom": round(z_bot, 5),
                      "bos_at": str(h1.index[k])}

    # Step 5: first tap of the 1H zone after the BOS; a close through it kills it
    tap = None
    for t in range(k + 1, len(h1)):
        if (bull and c[t] < z_bot) or (not bull and c[t] > z_top):
            return stop(5, "price closed through the 1H zone, so it is no longer valid")
        if (bull and l[t] <= z_top) or (not bull and h[t] >= z_bot):
            tap = t
            break
    if tap is None:
        return stop(5, "waiting for price to come back to the 1H zone")
    tap_time = h1.index[tap]
    bos_time = h1.index[k]

    # Step 6: on 15m, MSS after the tap
    mo, mh, ml, mc = _arrays(m15)
    idx = m15.index
    after_bos = np.where(idx >= bos_time)[0]
    after_tap = np.where(idx >= tap_time)[0]
    if not len(after_bos) or not len(after_tap):
        return stop(6, "not enough 15m data since the tap")
    pull_start_i = after_bos[0] + int(np.argmax(mh[after_bos[0]:after_tap[0] + 1]) if bull
                                      else np.argmin(ml[after_bos[0]:after_tap[0] + 1]))
    target = float(mh[pull_start_i] if bull else ml[pull_start_i])     # the 15m high/low
    sh, sl = swing_idx(m15, M15_N)
    deadline = tap_time + pd.Timedelta(hours=MSS_WITHIN_H)
    mss = None
    for q in range(after_tap[0] + 1, len(m15)):
        if idx[q] > deadline:
            break
        if (bull and mc[q] < z_bot) or (not bull and mc[q] > z_top):
            return stop(6, "price closed through the 1H zone before any 15m shift")
        seg = slice(after_tap[0], q)
        ext = after_tap[0] + int(np.argmin(ml[seg]) if bull else np.argmax(mh[seg]))
        # last 15m swing on the way down (up) into the zone, confirmed before q
        prior = [s for s in (sh if bull else sl) if pull_start_i <= s < ext and s + M15_N < q]
        if not prior:
            continue
        level = mh[prior[-1]] if bull else ml[prior[-1]]
        if (bull and mc[q] > level) or (not bull and mc[q] < level):
            mss = (q, ext, prior[-1])
            break
    if not mss:
        if idx[-1] > deadline:
            return stop(6, f"no 15m shift within {MSS_WITHIN_H}h of the tap, so the zone has expired")
        return stop(6, "price tapped the 1H zone; waiting for a 15m market structure shift")
    q, ext, broken = mss

    # Step 7: the 15m zone behind the MSS needs an FVG and a liquidity sweep
    gap = fvg_in(m15, ext, q, bull)
    if not gap:
        return stop(7, "the 15m shift left no fair value gap")
    swept = [s for s in (sl if bull else sh) if pull_start_i <= s < ext and
             ((bull and ml[ext] < ml[s]) or (not bull and mh[ext] > mh[s]))]
    if not swept:
        return stop(7, "the 15m low before the shift did not sweep liquidity"
                    if bull else "the 15m high before the shift did not sweep liquidity")

    # Step 8: limit at the FVG, stop beyond the 15m low/high, target the 15m high/low
    c_ = costs.cost(sym, gap[1])
    if bull:
        entry, stopp = gap[1], float(ml[ext]) - c_
    else:
        entry, stopp = gap[0], float(mh[ext]) + c_
    if (bull and target <= entry) or (not bull and target >= entry):
        return stop(8, "the 15m target is not beyond the entry")
    if sym in costs.FOREX and abs(entry - stopp) > MAX_FX_STOP_PIPS * costs.PIP[sym]:
        return stop(8, f"stop would be over {MAX_FX_STOP_PIPS} pips (book's limit)")
    if costs.stop_too_tight(sym, entry, stopp):
        return stop(8, "stop too tight for trading costs")
    rr = costs.rr_after_costs(sym, entry, stopp, target)
    if rr < MIN_RR:
        return stop(8, f"risk/reward after costs is {rr:.1f}, below 1:{MIN_RR:g}")

    # still live? (not filled and not already at target since the shift)
    for t in range(q + 1, len(m15)):
        if (bull and ml[t] <= entry) or (not bull and mh[t] >= entry):
            return stop(8, "the entry was already reached after the shift")
        if (bull and mh[t] >= target) or (not bull and ml[t] <= target):
            return stop(8, "price already reached the target without us")

    out["step"] = 8
    out["reason"] = "A+ setup: all 8 steps passed"
    out["setups"] = [{
        "strategy": "B",
        "direction": "BUY" if bull else "SELL",
        "entry": round(entry, 5), "stop": round(stopp, 5), "target": round(target, 5),
        "rr": round(rr, 2), "rr_gross": round(abs(target - entry) / abs(entry - stopp), 2),
        "break_even_win_rate": round(costs.break_even_hit_rate(sym, entry, stopp, target), 3),
        "score": 8, "score_parts": {"A+": 8},
        "why": (f"1H {trend}trend; BOS {bos_time:%d %b %H:%M}; A+ 1H zone "
                f"(impulse + FVG + BOS) tapped {tap_time:%d %b %H:%M}; 15m shift "
                f"{idx[q]:%d %b %H:%M} with FVG and liquidity sweep; RR {rr:.1f} after costs"),
        "zone_formed": str(idx[q]),
        "zone_far": float(ml[ext] if bull else mh[ext]),
        "created": str(idx[q]),
    }]
    return out
