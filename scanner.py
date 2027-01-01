"""
scanner.py - finds supply & demand setups the way the strategy file describes.

  Daily -> trend (only trade in this direction)
  4H    -> structure (swing highs/lows become targets)
  1H    -> liquidity sweep (a wick past an old high/low that closes back inside)
  15m   -> fresh zone (the base right before a strong move, untouched since)

No AI in this file. It does the maths; the agent judges the results.
Run it alone:   python scanner.py            (all markets)
                python scanner.py XAUUSD     (one market)
"""
import json
import sys
import urllib.request
import numpy as np
import pandas as pd
import yfinance as yf

import costs

CORE_MARKETS = {
    "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "AUDUSD": "AUDUSD=X",
    "XAUUSD": "GC=F", "XAGUSD": "SI=F",
    "BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD",
    "SOLUSD": "SOL-USD", "XRPUSD": "XRP-USD", "BNBUSD": "BNB-USD",
    "DOGEUSD": "DOGE-USD", "ADAUSD": "ADA-USD",
}
# More liquid crypto pairs (19 Dec 2026, also listed on OKX). Scanned live and paper-tracked
# for your journal. Edge Search and the contest stay on CORE_MARKETS: their tests were run on
# those markets only and must not change after the fact.
EXTRA_CRYPTO = {
    "LTCUSD": "LTC-USD",
    "LINKUSD": "LINK-USD",
    "AVAXUSD": "AVAX-USD",
    "DOTUSD": "DOT-USD",
    "BCHUSD": "BCH-USD",
    "TRXUSD": "TRX-USD",
    "XLMUSD": "XLM-USD",
    "ATOMUSD": "ATOM-USD",
    "ETCUSD": "ETC-USD",
    "FILUSD": "FIL-USD",
    "HBARUSD": "HBAR-USD",
    "NEARUSD": "NEAR-USD",
    "SUIUSD": "SUI20947-USD",
    "UNIUSD": "UNI7083-USD",
    "APTUSD": "APT21794-USD",
    "ARBUSD": "ARB11841-USD",
}
MARKETS = {**CORE_MARKETS, **EXTRA_CRYPTO}

# ---- settings you can tune later ----
SWING_N = 2            # a swing high is higher than the 2 candles each side
DAILY_SWING_N = 5      # daily trend uses MAJOR swings: 5 days each side
IMPULSE_X = 2.0        # strong move = candle body at least 2x the average body
STRONG_X = 3.0         # strong move: +1 zone point
VERY_STRONG_X = 6.0    # very strong move: +1 more zone point
BASE_MAX = 3           # a base is 1 to 3 small candles before the strong move
BASE_CANDLE_X = 1.0    # ...and each base candle's body is no bigger than average
DEPART_X = 2.0         # price must move 2x the zone's height away within 3 candles
SWEEP_LOOKBACK = 24    # look for a 1H sweep in the last 24 hours
MIN_RR = 2.0           # skip setups below 1:2
MAX_DIST_ADR = 1.5     # ignore zones more than 1.5 average daily ranges from price
M15_DAYS = 10          # 15m history used for zones (same live and in the backtest)
H1_DAYS = 60           # 1H history used for sweeps and 4H structure


def fetch(ticker, period, interval):
    df = yf.Ticker(ticker).history(period=period, interval=interval)
    return df[["Open", "High", "Low", "Close"]].dropna()


# Backup source for crypto. Yahoo froze every crypto market at 22:00 UTC on 31 Dec 2026
# for hours, so when Yahoo's crypto candles are stale the scanner asks Binance's public
# market-data mirrors instead (no key; read-only). Same candles Prop Scout's tests use.
BINANCE_HOSTS = ("https://data-api.binance.vision", "https://api.binance.us")
BINANCE_SYMBOL = {s: s[:-3] + "USDT" for s in MARKETS if s not in ("EURUSD", "GBPUSD", "AUDUSD", "XAUUSD", "XAGUSD")}
BINANCE_LIMIT = 1000


def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "prop-scout"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def binance_klines(sym, interval, days, get=_get_json):
    """Recent candles for a crypto market from Binance (first host that answers).
    Returns Open/High/Low/Close indexed by UTC candle open time, oldest first."""
    pair = BINANCE_SYMBOL[sym]
    step = BAR[interval]
    need = int(pd.Timedelta(days=days) / step)
    last_err = None
    for host in BINANCE_HOSTS:
        try:
            rows, end = [], None
            while len(rows) < need:
                n = min(BINANCE_LIMIT, need - len(rows))
                url = f"{host}/api/v3/klines?symbol={pair}&interval={interval}&limit={n}"
                if end is not None:
                    url += f"&endTime={end}"
                batch = get(url)
                if not batch:
                    break
                rows = batch + rows
                end = int(batch[0][0]) - 1
                if len(batch) < n:
                    break
            if not rows:
                continue
            idx = pd.to_datetime([int(r[0]) for r in rows], unit="ms", utc=True)
            df = pd.DataFrame({"Open": [float(r[1]) for r in rows], "High": [float(r[2]) for r in rows],
                               "Low": [float(r[3]) for r in rows], "Close": [float(r[4]) for r in rows]}, index=idx)
            return df[~df.index.duplicated()].sort_index()
        except Exception as err:               # try the next host
            last_err = err
    raise RuntimeError(f"Binance backup failed for {sym}: {last_err}")


def swings(df, n=SWING_N):
    """Swing highs and lows: (time, price) pairs, oldest first."""
    highs, lows = [], []
    h, l = df["High"].values, df["Low"].values
    for i in range(n, len(df) - n):
        if h[i] == max(h[i - n:i + n + 1]):
            highs.append((df.index[i], float(h[i])))
        if l[i] == min(l[i - n:i + n + 1]):
            lows.append((df.index[i], float(l[i])))
    return highs, lows


def daily_trend(d1):
    # Major swings only: a small 2-3 day bounce inside a big move must not
    # count as a "higher low" (bug found 18 Dec on ETHUSD).
    highs, lows = swings(d1, n=DAILY_SWING_N)
    if len(highs) < 2 or len(lows) < 2:
        return "range"
    higher_high = highs[-1][1] > highs[-2][1]
    higher_low = lows[-1][1] > lows[-2][1]
    if higher_high and higher_low:
        return "up"
    if not higher_high and not higher_low:
        return "down"
    return "range"


def structure_4h(h4, price):
    highs, lows = swings(h4)
    above = sorted(p for _, p in highs if p > price)
    below = sorted((p for _, p in lows if p < price), reverse=True)
    return (above[0] if above else None), (below[0] if below else None)


def sweep_1h(h1, price):
    """Most recent wick past an older 1H swing that closed back inside
    AND that price has not broken through since (otherwise it was a breakout)."""
    recent = h1.iloc[-SWEEP_LOOKBACK:]
    older = h1.iloc[:-SWEEP_LOOKBACK]
    highs, lows = swings(older)
    high_levels = [p for _, p in highs[-5:]]
    low_levels = [p for _, p in lows[-5:]]
    for ts, row in recent[::-1].iterrows():          # newest candle first
        for lvl in high_levels:
            if row["High"] > lvl and row["Close"] < lvl and price < lvl:
                return {"type": "swept_high", "level": round(lvl, 5), "time": str(ts)}
        for lvl in low_levels:
            if row["Low"] < lvl and row["Close"] > lvl and price > lvl:
                return {"type": "swept_low", "level": round(lvl, 5), "time": str(ts)}
    return None


def moves(m15):
    """Size of each candle's move, measured from the PREVIOUS close to this close,
    plus the 20-candle average. (Bug found 18 Dec on GBPUSD: Yahoo's forex candles
    can open far from the last close, so open-to-close hid an 18-pip drop.)"""
    o, c = m15["Open"].values, m15["Close"].values
    prev = np.r_[o[0], c[:-1]]
    move = abs(c - prev)
    avg = pd.Series(move).rolling(20).mean().values
    return move, avg


def check_move(m15, i, body=None, avg=None, arrs=None):
    """Looks at candle i. If it is a strong move, decides whether the zone behind
    it is valid and fresh. Returns (zone or None, reason). Used by the scanner AND
    by explain_zones.py, so the two can never disagree."""
    o, h, l, c = arrs if arrs is not None else (m15[k].values for k in ("Open", "High", "Low", "Close"))
    if body is None:
        body, avg = moves(m15)
    if not avg[i - 1] or body[i] < IMPULSE_X * avg[i - 1]:
        return None, "not a strong move"
    bullish = c[i] > c[i - 1]

    # Base = 1-3 candles right before the move that are small BY THEMSELVES
    # (bug found 18 Dec on GBPUSD: big candles were counted as "base" next to a
    # huge move, making 39-66 pip zones that wiped out real ones).
    base, j = [], i - 1
    while (j >= i - BASE_MAX and body[j] < 0.5 * body[i]
           and body[j] <= BASE_CANDLE_X * avg[i - 1]):
        base.append(j)
        j -= 1
    if not base:
        b = body[i - 1]
        return None, (f"no small-candle base right before the move (the candle before "
                      f"was {b / avg[i - 1]:.1f}x average, limit {BASE_CANDLE_X:g}x; "
                      f"and {b / body[i]:.0%} of the move, limit 50%)")
    top = max(h[k] for k in base)
    bottom = min(l[k] for k in base)
    if bullish:
        bottom = min(bottom, l[i])
    else:
        top = max(top, h[i])
    height = top - bottom
    zone = {"kind": "demand" if bullish else "supply",
            "top": round(float(top), 5), "bottom": round(float(bottom), 5),
            "formed": str(m15.index[i]),
            "strength": round(float(body[i] / avg[i - 1]), 1),
            "base_candles": len(base)}

    # Strong move AWAY: within 3 candles price must travel 2x the zone's height
    # (bug found 18 Dec on GBPUSD: a slow staircase down counted as a strong move).
    end = min(i + 3, len(m15))
    away = (max(h[i:end]) - top) if bullish else (bottom - min(l[i:end]))
    if height > 0 and away < DEPART_X * height:
        return None, (f"weak move away: only {away / height:.1f}x the zone height "
                      f"in 3 candles (needs {DEPART_X:g}x)")

    # Fresh: price has not come back to the zone since
    for k in range(i + 1, len(m15)):
        if (bullish and l[k] <= top) or (not bullish and h[k] >= bottom):
            touch = l[k] if bullish else h[k]
            return None, (f"price came back to it at {m15.index[k]} "
                          f"(candle {'low' if bullish else 'high'} {touch:.5f})")
    return zone, "fresh"


def zones_15m(m15):
    """Fresh zones: the small-candle base right before a strong move away,
    which price has not come back to since."""
    body, avg = moves(m15)
    arrs = tuple(m15[k].values for k in ("Open", "High", "Low", "Close"))
    zones = []
    for i in range(21, len(m15) - 1):
        zone, _ = check_move(m15, i, body, avg, arrs)
        if zone:
            zones.append(zone)
    return zones


CRYPTO = ("BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "BNBUSD", "DOGEUSD", "ADAUSD") + tuple(EXTRA_CRYPTO)


def market_holiday(now):
    """Forex and metals close for Christmas Day and New Year's Day (from the evening
    before, about 21:00 UTC, until about 22:00 UTC on the day)."""
    for month, day in ((12, 25), (1, 1)):
        day_of = pd.Timestamp(year=now.year, month=month, day=day, tz="UTC")
        if day_of - pd.Timedelta(hours=3) <= now < day_of + pd.Timedelta(hours=22):
            return True
    return False


def stale_minutes(sym, last_candle, now=None):
    """How many minutes old the data is, IF that is too old to trust; else None.
    (Bug found 18 Dec: Yahoo sent ETHUSD data ending 2 hours early, and the
    scanner used it as if it were live.)"""
    now = now or pd.Timestamp.now(tz="UTC")
    last = pd.Timestamp(last_candle).tz_convert("UTC")
    age = (now - last).total_seconds() / 60
    if sym in CRYPTO:                         # crypto trades 24/7
        return round(age) if age > 45 else None
    wd, hr = now.weekday(), now.hour          # forex/metals close at the weekend
    weekend = wd == 5 or (wd == 4 and hr >= 21) or (wd == 6 and hr < 22)
    if weekend or market_holiday(now):
        return None
    return round(age) if age > 90 else None


def zone_points(strength):
    """0-3 zone points: fresh = 1, plus 1 for a 3x move, plus 1 more for a 6x move."""
    return 1 + (strength >= STRONG_X) + (strength >= VERY_STRONG_X)


def describe_dropped(n_zones, dropped):
    """One plain sentence: why fresh zones did not become setups."""
    if n_zones == 0:
        return "no fresh 15m zones right now"
    parts = [f"{n} {reason}" for reason, n in dropped.items() if n]
    return ("of the fresh 15m zones: " + ", ".join(parts)) if parts else "none dropped"


def too_far(near_edge, price, adr):
    """True if a zone is too far from price to matter right now."""
    return abs(near_edge - price) > MAX_DIST_ADR * adr


def normalize(symbol):
    return symbol.upper().replace("/", "").replace("GOLD", "XAUUSD").replace("SILVER", "XAGUSD")


BAR = {"1d": pd.Timedelta(days=1), "1h": pd.Timedelta(hours=1), "15m": pd.Timedelta(minutes=15)}


def closed_only(df, interval, now=None):
    """Drop the candle that is still forming. Yahoo's last row is usually unfinished;
    the backtest (backtest.closed_before) only ever sees finished candles, so the live
    scan must too, or live signals and backtest results are not the same strategy
    (bug found 19 Dec in a Freqtrade-style lookahead review)."""
    if df.empty:
        return df
    now = now or pd.Timestamp.now(tz="UTC")
    end = df.index + BAR[interval]
    end = end.tz_convert("UTC") if end.tz is not None else end.tz_localize("UTC")
    return df[end <= now]


def fetch_frames(sym, now=None):
    """Live data for one market, finished candles only. Returns (d1, h1, m15).
    Crypto falls back to Binance when Yahoo's candles are missing or stale."""
    t = MARKETS[sym]
    now = now or pd.Timestamp.now(tz="UTC")
    try:
        frames = (closed_only(fetch(t, "1y", "1d"), "1d", now),
                  closed_only(fetch(t, f"{H1_DAYS}d", "1h"), "1h", now),
                  closed_only(fetch(t, f"{M15_DAYS}d", "15m"), "15m", now))
    except Exception as err:
        if sym not in BINANCE_SYMBOL:
            raise
        print(f"{sym}: Yahoo failed ({err}); using Binance")
        frames = (pd.DataFrame(),) * 3
    if sym in BINANCE_SYMBOL:
        m15 = frames[2]
        if m15.empty or stale_minutes(sym, m15.index[-1], now):
            try:
                frames = (closed_only(binance_klines(sym, "1d", 365), "1d", now),
                          closed_only(binance_klines(sym, "1h", H1_DAYS), "1h", now),
                          closed_only(binance_klines(sym, "15m", M15_DAYS), "15m", now))
                print(f"{sym}: Yahoo stale or empty, used Binance candles")
            except Exception as err:
                print(f"{sym}: {err}")
    return frames


def scan(symbol):
    """Full top-down scan of one market, live. Returns a dict the agent can read."""
    sym = normalize(symbol)
    if sym not in MARKETS:
        return {"error": f"Unknown market '{symbol}'. Use one of: {list(MARKETS)}"}
    d1, h1, m15 = fetch_frames(sym)
    if d1.empty or h1.empty or m15.empty:
        return {"error": f"No data for {sym} right now. Try again in a minute."}
    old = stale_minutes(sym, m15.index[-1])
    if old:
        return {"error": (f"{sym}: STALE DATA. The latest candle is {old} minutes old "
                          f"({m15.index[-1]}), so no setups are shown. "
                          f"Try again in a minute.")}
    return analyze(sym, d1, h1, m15)


def analyze(sym, d1, h1, m15):
    """The strategy itself, on whatever candles it is given. The backtest calls this
    with history cut off at a past moment, so it can never see the future."""
    h4 = h1.resample("4h").agg({"Open": "first", "High": "max",
                                "Low": "min", "Close": "last"}).dropna()
    m15 = m15[m15.index >= m15.index[-1] - pd.Timedelta(days=M15_DAYS)]

    price = float(m15["Close"].iloc[-1])
    trend = daily_trend(d1)
    swing_above, swing_below = structure_4h(h4, price)
    sweep = sweep_1h(h1, price)
    zones = zones_15m(m15)
    adr = float((d1["High"] - d1["Low"]).tail(14).mean())   # average daily range

    setups = []
    # Count WHY zones were dropped, so the agent can quote facts instead of
    # inventing a reason (bug found 18 Dec on XAUUSD).
    dropped = {"against the daily trend": 0, "too far from price": 0,
               "no 4H target beyond it": 0, "stop too tight for trading costs": 0,
               f"risk/reward after costs below 1:{MIN_RR:g}": 0}
    for z in zones:
        buy = z["kind"] == "demand"
        if (buy and trend == "down") or (not buy and trend == "up"):
            dropped["against the daily trend"] += 1     # never trade against the trend
            continue
        near_edge = z["top"] if buy else z["bottom"]
        if too_far(near_edge, price, adr):
            dropped["too far from price"] += 1          # too far to matter now
            continue
        height = z["top"] - z["bottom"]
        if buy:
            entry, stop, target = z["top"], z["bottom"] - 0.1 * height, swing_above
        else:
            entry, stop, target = z["bottom"], z["top"] + 0.1 * height, swing_below
        if target is None or entry == stop:
            dropped["no 4H target beyond it"] += 1
            continue
        # Costs (kocer guide, sec. 04): a stop of a few pips is mostly spread.
        if costs.stop_too_tight(sym, entry, stop):
            dropped["stop too tight for trading costs"] += 1
            continue
        rr_gross = abs(target - entry) / abs(entry - stop)
        rr = costs.rr_after_costs(sym, entry, stop, target)
        if rr < MIN_RR:
            dropped[f"risk/reward after costs below 1:{MIN_RR:g}"] += 1
            continue

        trend_pts = 2 if trend in ("up", "down") else 1
        sweep_ok = sweep and ((buy and sweep["type"] == "swept_low") or
                              (not buy and sweep["type"] == "swept_high"))
        sweep_pts = 2 if sweep_ok else 0
        # Zone points: fresh (1) + strong move (3x: +1) + very strong move (6x: +1).
        # Your rule (18 Dec): the sharper the move away, the better the zone.
        zone_pts = zone_points(z["strength"])
        rr_pts = 1 if rr >= 3 else 0
        score = trend_pts + sweep_pts + zone_pts + rr_pts

        why = [f"daily trend {trend}",
               "1H liquidity swept" if sweep_ok else "no 1H sweep yet",
               f"fresh 15m {z['kind']} zone, move {z['strength']}x average",
               f"RR {rr:.1f} after costs"]
        setups.append({
            "strategy": "A",
            "direction": "BUY" if buy else "SELL",
            "entry": round(entry, 5), "stop": round(stop, 5),
            "target": round(target, 5), "rr": round(rr, 2), "rr_gross": round(rr_gross, 2),
            "break_even_win_rate": round(costs.break_even_hit_rate(sym, entry, stop, target), 3),
            "score": score, "score_parts": {"trend": trend_pts, "sweep": sweep_pts,
                                            "zone": zone_pts, "rr": rr_pts},
            "why": "; ".join(why), "zone_formed": z["formed"],
            "zone_far": z["bottom"] if buy else z["top"],
            "distance_in_daily_ranges": round(abs(near_edge - price) / adr, 2),
        })

    setups.sort(key=lambda s: (-s["score"], abs(s["entry"] - price)))
    return {
        "symbol": sym, "price": round(price, 5), "as_of": str(m15.index[-1]),
        "daily_trend": trend,
        "4h_swing_high_above": swing_above and round(swing_above, 5),
        "4h_swing_low_below": swing_below and round(swing_below, 5),
        "1h_sweep": sweep,
        "fresh_15m_zones": len(zones),
        "zones_dropped": describe_dropped(len(zones), dropped),
        "setups": setups[:3],
        "note": ("gold/silver are futures prices, slightly above spot"
                 if sym in ("XAUUSD", "XAGUSD") else ""),
    }


if __name__ == "__main__":
    targets = sys.argv[1:] or list(MARKETS)
    for s in targets:
        r = scan(s)
        print("\n" + "=" * 60)
        if "error" in r:
            print(r["error"])
            continue
        print(f"{r['symbol']}  price {r['price']}  ({r['as_of']})")
        print(f"  Daily trend : {r['daily_trend']}")
        print(f"  4H targets  : high above {r['4h_swing_high_above']}, "
              f"low below {r['4h_swing_low_below']}")
        print(f"  1H sweep    : {r['1h_sweep'] or 'none in last 24h'}")
        print(f"  15m zones   : {r['fresh_15m_zones']} fresh ({r['zones_dropped']})")
        if not r["setups"]:
            print("  SETUPS      : none that pass your rules right now")
        for st in r["setups"]:
            print(f"  >> {st['direction']} score {st['score']}/8  entry {st['entry']}  "
                  f"stop {st['stop']}  target {st['target']}  RR {st['rr']}  "
                  f"({st['distance_in_daily_ranges']} daily ranges away)")
            print(f"     why: {st['why']}")
        if r["note"]:
            print(f"  note: {r['note']}")
