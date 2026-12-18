"""
seiden.py - Strategy C: Sam Seiden's "Odds Enhancers" (Online Trading Academy), in code.

Timeframes: curve = daily, trend = 4H, zones and entries = 15m.

A zone is a base of 1-6 small candles followed by a strong move away. Each zone is
scored out of 10 (my reading of Seiden's public material; his full course rules are
not public):

  Strength       move away >= 3x average (1), >= 6x (2)                      0-2
  Time at level  base of 1-2 candles (1), 3-4 (0.5), 5-6 (0)                 0-1
  Freshness      never revisited (2), revisited once (1), more (0)            0-2
  Trend          4H structure with the trade (2), ranging (1), against (0)    0-2
  Curve          demand in the lower third / supply in the upper third of
                 the last 60 days' daily range (1.5), middle third (0.5)      0-1.5
  Profit zone    room to the nearest opposing zone >= 3x risk (1.5), >= 2x (0.75);
                 no opposing zone found = 0 (no proven room)                  0-1.5

Only zones scoring 8 or more are traded. Entry: limit at the near edge ("proximal").
Stop: beyond the far edge ("distal") plus the cost. Own target: the nearest opposing
zone's proximal line.
"""
import numpy as np
import pandas as pd

import costs
import scanner

MIN_SCORE = 8.0
BASE_MAX = 6
CURVE_DAYS = 60


def zones(m15):
    """Fresh-or-revisited zones that price has not closed through."""
    o, h, l, c = (m15[k].values for k in ("Open", "High", "Low", "Close"))
    move, avg = scanner.moves(m15)
    n = len(m15)
    out = []
    for i in range(21, n - 1):
        if not avg[i - 1] or move[i] < scanner.IMPULSE_X * avg[i - 1]:
            continue
        up = c[i] > c[i - 1]
        # base: 1-6 small candles right before the strong move
        base = []
        j = i - 1
        while j >= 1 and len(base) < BASE_MAX and move[j] <= scanner.BASE_CANDLE_X * avg[i - 1]:
            base.append(j)
            j -= 1
        if not base:
            continue
        idx = base + [i]
        if up:
            proximal = max(max(o[k], c[k]) for k in base)
            distal = min(l[k] for k in idx)
        else:
            proximal = min(min(o[k], c[k]) for k in base)
            distal = max(h[k] for k in idx)
        height = abs(proximal - distal)
        if height <= 0:
            continue
        # price must leave: 2x the zone's height by the 3rd candle after the move
        away = (max(h[i:i + 4]) - proximal) if up else (proximal - min(l[i:i + 4]))
        if away < scanner.DEPART_X * height:
            continue
        # revisits after it left; a close through the far edge kills the zone
        # (vectorised: the backtest calls this tens of thousands of times)
        cl, lo_, hi_ = c[i + 1:], l[i + 1:], h[i + 1:]
        through = (cl < distal) if up else (cl > distal)
        if through.any():
            continue
        touch = (lo_ <= proximal) if up else (hi_ >= proximal)
        prev = np.r_[True, touch[:-1]]                     # "inside" right after the move
        visits = int(np.sum(touch & ~prev))
        out.append({"kind": "demand" if up else "supply", "proximal": float(proximal),
                    "distal": float(distal), "base_len": len(base),
                    "strength": round(float(move[i] / avg[i - 1]), 1), "visits": visits,
                    "formed": str(m15.index[i])})
    return out


def score(z, trend_4h, curve_pos, room_r):
    demand = z["kind"] == "demand"
    s = z["strength"]
    parts = {
        "strength": 2 if s >= 6 else 1 if s >= 3 else 0,
        "time": 1 if z["base_len"] <= 2 else 0.5 if z["base_len"] <= 4 else 0,
        "fresh": 2 if z["visits"] == 0 else 1 if z["visits"] == 1 else 0,
        "trend": (1 if trend_4h is None else
                  2 if (trend_4h == "up") == demand else 0),
    }
    if demand:
        parts["curve"] = 1.5 if curve_pos <= 1 / 3 else 0.5 if curve_pos <= 2 / 3 else 0
    else:
        parts["curve"] = 1.5 if curve_pos >= 2 / 3 else 0.5 if curve_pos >= 1 / 3 else 0
    parts["room"] = (0 if room_r is None else 1.5 if room_r >= 3 else 0.75 if room_r >= 2 else 0)
    return {"total": float(sum(parts.values())), "parts": parts}


def trend_4h(h1):
    h4 = h1.resample("4h").agg({"Open": "first", "High": "max", "Low": "min",
                                "Close": "last"}).dropna()
    highs, lows = scanner.swings(h4)
    if len(highs) < 2 or len(lows) < 2:
        return None
    hh, hl = highs[-1][1] > highs[-2][1], lows[-1][1] > lows[-2][1]
    return "up" if hh and hl else "down" if (not hh and not hl) else None


def analyze(sym, d1, h1, m15):
    out = {"symbol": sym, "strategy": "C", "setups": [], "reason": ""}
    m15 = m15[m15.index >= m15.index[-1] - pd.Timedelta(days=scanner.M15_DAYS)]
    price = float(m15["Close"].iloc[-1])
    recent = d1.tail(CURVE_DAYS)
    lo, hi = float(recent["Low"].min()), float(recent["High"].max())

    def curve_of(level):                       # where the ZONE sits in the 60-day range
        return (level - lo) / (hi - lo) if hi > lo else 0.5
    curve = curve_of(price)
    adr = float((d1["High"] - d1["Low"]).tail(14).mean())
    trend = trend_4h(h1)
    zs = zones(m15)
    kept = 0
    for z in zs:
        demand = z["kind"] == "demand"
        if (demand and price <= z["proximal"]) or (not demand and price >= z["proximal"]):
            continue                                   # price is inside or beyond it
        if scanner.too_far(z["proximal"], price, adr):
            continue
        c = costs.cost(sym, z["proximal"])
        entry = z["proximal"]
        stop = z["distal"] - c if demand else z["distal"] + c
        if costs.stop_too_tight(sym, entry, stop):
            continue
        risk = abs(entry - stop)
        opp = [x["proximal"] for x in zs if x["kind"] != z["kind"] and
               ((demand and x["proximal"] > entry) or (not demand and x["proximal"] < entry))]
        target = (min(opp) if demand else max(opp)) if opp else None
        room = abs(target - entry) / risk if target is not None else None
        sc = score(z, trend, curve_of(z["proximal"]), room)
        if sc["total"] < MIN_SCORE:
            continue
        kept += 1
        out["setups"].append({
            "strategy": "C", "direction": "BUY" if demand else "SELL",
            "entry": round(entry, 6), "stop": round(stop, 6),
            "target": round(target, 6) if target is not None else None,
            "zone_far": z["distal"], "score": sc["total"], "score_parts": sc["parts"],
            "rr": round(costs.rr_after_costs(sym, entry, stop, target), 2) if target is not None else None,
            "why": (f"Seiden score {sc['total']:g}/10: " +
                    ", ".join(f"{k} {v:g}" for k, v in sc["parts"].items())),
            "zone_formed": z["formed"],
        })
    out["reason"] = (f"{kept} zone(s) scored 8+ out of {len(zs)} fresh 15m zones" if zs
                     else "no fresh 15m zones")
    out["trend_4h"], out["curve"] = trend, round(curve, 2)
    return out
