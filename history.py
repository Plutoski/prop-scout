"""
history.py - long price history (about 2 years) for the backtest.

Yahoo only gives 60 days of 15-minute candles. That is about 15 trades per strategy,
far too few to judge anything. These free sources go back years:

  * FXCM public candle files, 1-minute BID candles: EURUSD, GBPUSD, AUDUSD (fast).
  * Gold: Binance PAXGUSDT 15-minute candles. PAX Gold is a token backed 1:1 by a
    troy ounce of gold, so it tracks the gold price closely. It trades at weekends
    when gold doesn't, so those candles are removed. Close enough to test zones and
    structure, not an exact copy of your broker's gold price.
  * Silver: Dukascopy (Swiss bank) 1-minute BID candles. Dukascopy often refuses
    GitHub's machines (HTTP 503), so silver is asked politely, one day at a time, and
    left out of the backtest if more than 5% of its files can't be downloaded.
  * Binance public data, 15-minute candles: BTC, ETH, SOL, XRP, BNB, DOGE, ADA and the
    extra coins in scanner.EXTRA_CRYPTO (vs USDT).

Everything is turned into the same 15m / 1H / 1D candles the strategies use.
Each source is checked against Yahoo's recent price, so a wrong price scale can't
slip through unnoticed.

    python history.py check     download a few days of each market and print a sanity report
"""
import io
import lzma
import random
import struct
import sys
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

FXCM = {"EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "AUDUSD": "AUDUSD"}
DUKAS = {"XAGUSD": "XAGUSD"}
BINANCE = {"BTCUSD": "BTCUSDT", "ETHUSD": "ETHUSDT", "XAUUSD": "PAXGUSDT",
           "SOLUSD": "SOLUSDT", "XRPUSD": "XRPUSDT", "BNBUSD": "BNBUSDT",
           "DOGEUSD": "DOGEUSDT", "ADAUSD": "ADAUSDT",
           "LTCUSD": "LTCUSDT", "LINKUSD": "LINKUSDT", "AVAXUSD": "AVAXUSDT", "DOTUSD": "DOTUSDT", "BCHUSD": "BCHUSDT", "TRXUSD": "TRXUSDT", "XLMUSD": "XLMUSDT", "ATOMUSD": "ATOMUSDT", "ETCUSD": "ETCUSDT", "FILUSD": "FILUSDT", "HBARUSD": "HBARUSDT", "NEARUSD": "NEARUSDT", "SUIUSD": "SUIUSDT", "UNIUSD": "UNIUSDT", "APTUSD": "APTUSDT", "ARBUSD": "ARBUSDT"}
METAL_HOURS_ONLY = ("XAUUSD",)        # drop weekend candles of the gold token
UA = {"User-Agent": "Mozilla/5.0 (prop-scout backtest)"}
YEARS = 2


FAILED = []      # urls that still failed after every retry (reported, never hidden)


def _get(url, tries=7):
    """Download with patient retries: Dukascopy answers 503 when asked too fast."""
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except Exception:
            pass
        time.sleep(min(60, 3 * 2 ** k) + random.random())
    FAILED.append(url)
    return None


# ---------------------------------------------------------------- Dukascopy
def _dukas_day(sym, day):
    """1-minute BID candles for one UTC day. Raw integer prices (scale fixed later)."""
    url = (f"https://datafeed.dukascopy.com/datafeed/{sym}/{day.year}/"
           f"{day.month - 1:02d}/{day.day:02d}/BID_candles_min_1.bi5")
    raw = _get(url)
    if not raw:
        return None
    data = lzma.decompress(raw)
    n = len(data) // 24
    rows = struct.iter_unpack(">5if", data[:n * 24])     # time, open, close, low, high, volume
    arr = np.array([r for r in rows], dtype=float)
    if not len(arr):
        return None
    idx = pd.Timestamp(day, tz="UTC") + pd.to_timedelta(arr[:, 0], unit="s")
    df = pd.DataFrame({"Open": arr[:, 1], "High": arr[:, 4], "Low": arr[:, 3],
                       "Close": arr[:, 2], "Volume": arr[:, 5]}, index=idx)
    return df[df["Volume"] > 0]                            # weekend / closed-market filler


DUKAS_BUDGET_MIN = 75      # give up on Dukascopy after this long, rather than stall the backtest


def dukascopy_1m(sym, start, end, workers=1):
    days = pd.date_range(start.tz_convert(None).normalize(), end.tz_convert(None).normalize(), freq="1D")
    days = [d for d in days if d.weekday() != 5]          # forex is shut on Saturdays
    # Quick health check: if Dukascopy refuses 3 sample days, stop now instead of
    # retrying hundreds of files for hours.
    sample = [days[len(days) // 4], days[len(days) // 2], days[-10]]
    ok = 0
    for d in sample:
        url = (f"https://datafeed.dukascopy.com/datafeed/{DUKAS[sym]}/{d.year}/"
               f"{d.month - 1:02d}/{d.day:02d}/BID_candles_min_1.bi5")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                r.read()
                ok += 1
        except Exception:
            pass
    if ok == 0:
        print(f"  {sym}: Dukascopy refused all 3 sample days, giving up", flush=True)
        FAILED.extend(["dukascopy-unreachable"] * len(days))
        return pd.DataFrame()
    deadline = time.time() + DUKAS_BUDGET_MIN * 60
    done = {"n": 0}

    def one(d):
        if time.time() > deadline:
            FAILED.append(f"deadline:{d.date()}")
            return None
        p = _dukas_day(DUKAS[sym], d.to_pydatetime())
        done["n"] += 1
        if done["n"] % 50 == 0:
            print(f"  {sym}: {done['n']}/{len(days)} days downloaded, {len(FAILED)} failed", flush=True)
        return p
    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(one, days) if p is not None and len(p)]
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts).sort_index()


# ---------------------------------------------------------------- FXCM
def _fxcm_week(url):
    raw = _get(url)
    if not raw:
        return None
    df = pd.read_csv(io.BytesIO(raw), compression="gzip")
    df.columns = [c.strip() for c in df.columns]
    t = df["DateTime"].astype(str)
    try:
        idx = pd.to_datetime(t, format="%m/%d/%Y %H:%M:%S.%f", utc=True)
    except ValueError:
        idx = pd.to_datetime(t, utc=True, format="mixed")
    return pd.DataFrame({"Open": df["BidOpen"].values, "High": df["BidHigh"].values,
                         "Low": df["BidLow"].values, "Close": df["BidClose"].values},
                        index=idx.values).tz_localize("UTC")


def fxcm_1m(sym, start, end, workers=8):
    import datetime as dt
    urls = []
    for year in range(start.year, end.year + 1):
        for week in range(1, 54):
            try:
                monday = pd.Timestamp(dt.date.fromisocalendar(year, week, 1), tz="UTC")
            except ValueError:
                continue
            if start - pd.Timedelta(days=8) <= monday <= end + pd.Timedelta(days=1):
                urls.append(f"https://candledata.fxcorporate.com/m1/{FXCM[sym]}/{year}/{week}.csv.gz")
    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(_fxcm_week, urls) if p is not None and len(p)]
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts).sort_index()
    df = df[~df.index.duplicated()]
    return df[(df.index >= start) & (df.index <= end)]


# ---------------------------------------------------------------- Binance
def _binance_zip(url):
    raw = _get(url)
    if not raw:
        return None
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        txt = z.read(z.namelist()[0]).decode()
    df = pd.read_csv(io.StringIO(txt), header=None)
    if not str(df.iloc[0, 0]).isdigit():                   # some files have a header row
        df = df.iloc[1:].astype(float)
    t = df[0].astype("int64")
    unit = "us" if t.iloc[0] > 1e14 else "ms"              # Binance moved to microseconds in 2025
    idx = pd.to_datetime(t, unit=unit, utc=True)
    return pd.DataFrame({"Open": df[1].astype(float).values, "High": df[2].astype(float).values,
                         "Low": df[3].astype(float).values, "Close": df[4].astype(float).values,
                         "Volume": df[5].astype(float).values}, index=idx)


def binance_15m(sym, start, end, workers=8, interval="15m"):
    pair = BINANCE[sym]
    base = "https://data.binance.vision/data/spot"
    urls = []
    months = pd.period_range(start.tz_convert(None).to_period("M"),
                             end.tz_convert(None).to_period("M"), freq="M")
    this_month = pd.Timestamp.now(tz="UTC").tz_convert(None).to_period("M")
    for m in months:
        if m < this_month:
            urls.append(f"{base}/monthly/klines/{pair}/{interval}/{pair}-{interval}-{m.year}-{m.month:02d}.zip")
        else:
            for d in pd.date_range(m.start_time, min(end.tz_convert(None), m.end_time), freq="1D"):
                urls.append(f"{base}/daily/klines/{pair}/{interval}/{pair}-{interval}-{d:%Y-%m-%d}.zip")
    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(_binance_zip, urls) if p is not None and len(p)]
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts).sort_index()
    return df[~df.index.duplicated()]


# ---------------------------------------------------------------- common
def resample(df, rule):
    if df.empty:
        return pd.DataFrame()
    out = df.resample(rule, label="left", closed="left").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    return out


def fix_scale(df, reference_price):
    """Dukascopy stores prices as integers. Pick the power of ten that matches Yahoo."""
    if reference_price is None or df.empty:
        return df, None
    raw = float(df["Close"].iloc[-1])
    best = min((10.0 ** k for k in range(0, 7)),
               key=lambda s: abs(np.log(max(raw / s, 1e-12) / reference_price)))
    out = df.copy()
    for c in ("Open", "High", "Low", "Close"):
        out[c] = out[c] / best
    return out, best


def yahoo_reference(sym):
    """A recent Yahoo close, only used to check the price scale."""
    try:
        import scanner
        d = scanner.fetch(scanner.MARKETS[sym], "10d", "1d")
        return float(d["Close"].iloc[-1]) if len(d) else None
    except Exception:
        return None


def frames(sym, years=YEARS, end=None, start=None):
    """(d1, h1, m15) for about `years` years (or from `start`), all in UTC, oldest first."""
    end = end or pd.Timestamp.now(tz="UTC")
    if start is None:
        start = end - pd.Timedelta(days=int(365 * years) + 15)
    if sym in FXCM:
        m15 = resample(fxcm_1m(sym, start, end), "15min")
    elif sym in DUKAS:
        m1 = dukascopy_1m(sym, start, end)
        if m1.empty:                                        # Dukascopy refused (it often blocks GitHub)
            return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
        ref = yahoo_reference(sym)
        m1, scale = fix_scale(m1, ref)
        if scale is None:                                   # no Yahoo: use the known scales
            scale = 1e3 if sym in ("XAUUSD", "XAGUSD") else 1e5
            for c in ("Open", "High", "Low", "Close"):
                m1[c] = m1[c] / scale
        m15 = resample(m1, "15min")
    else:
        m15 = binance_15m(sym, start, end)
        if sym in METAL_HOURS_ONLY and not m15.empty:
            wd, hr = m15.index.weekday, m15.index.hour
            closed = (wd == 5) | ((wd == 6) & (hr < 23)) | ((wd == 4) & (hr >= 21))
            m15 = m15[~closed]
    if m15.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    m15 = m15[["Open", "High", "Low", "Close"]]
    return resample(m15, "1D"), resample(m15, "1h"), m15


def sanity(sym, d1, h1, m15):
    """Problems that would make a backtest meaningless. Empty list = fine."""
    issues = []
    if m15.empty:
        return ["no data"]
    days = (m15.index[-1] - m15.index[0]).days
    if days < 300:
        issues.append(f"only {days} days of data")
    bad = ((m15["High"] < m15[["Open", "Close"]].max(axis=1)) |
           (m15["Low"] > m15[["Open", "Close"]].min(axis=1))).mean()
    if bad > 0.001:
        issues.append(f"{bad:.1%} of candles have high/low outside open/close")
    jumps = (m15["Close"].pct_change().abs() > 0.2).sum()
    if jumps:
        issues.append(f"{jumps} jumps of more than 20% in 15 minutes")
    if FAILED:
        issues.append(f"{len(FAILED)} files could not be downloaded (e.g. {FAILED[0]})")
        expected = max(days * 5 / 7, 1) if sym in DUKAS else None
        if expected and len(FAILED) / expected > 0.05:
            issues.append("too many missing files")
    gaps = m15.index.to_series().diff() > pd.Timedelta(days=4)
    if gaps.sum():
        issues.append(f"{int(gaps.sum())} gaps longer than 4 days in the data")
    ref = yahoo_reference(sym)
    if ref and abs(np.log(float(m15["Close"].iloc[-1]) / ref)) > 0.1:
        issues.append(f"last price {m15['Close'].iloc[-1]:.5g} is far from Yahoo {ref:.5g}")
    return issues


def probe():
    """One request to each source, to see who answers GitHub's machines."""
    urls = {
        "dukascopy": "https://datafeed.dukascopy.com/datafeed/EURUSD/2026/10/02/BID_candles_min_1.bi5",
        "dukascopy_tick": "https://datafeed.dukascopy.com/datafeed/EURUSD/2026/10/02/10h_ticks.bi5",
        "binance": "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2026-10.zip",
        "fxcm": "https://candledata.fxcorporate.com/m1/EURUSD/2026/40.csv.gz",
        "fxcm_gold": "https://candledata.fxcorporate.com/m1/XAUUSD/2026/40.csv.gz",
    }
    for name, url in urls.items():
        t0 = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                body = r.read()
                print(f"{name}: HTTP {r.status}, {len(body)} bytes, {time.time() - t0:.1f}s")
        except urllib.error.HTTPError as e:
            print(f"{name}: HTTP {e.code} {e.reason}, {time.time() - t0:.1f}s")
        except Exception as e:
            print(f"{name}: {type(e).__name__} {e}, {time.time() - t0:.1f}s")


if __name__ == "__main__":
    if sys.argv[1:2] == ["probe"]:
        probe()
    if sys.argv[1:2] == ["check"]:
        for sym in list(FXCM) + list(BINANCE) + list(DUKAS):
            t0 = time.time()
            d1, h1, m15 = frames(sym, years=0.05)
            if m15.empty:
                print(f"{sym}: NO DATA")
                continue
            print(f"{sym}: {len(m15)} x 15m, {m15.index[0]} -> {m15.index[-1]}, "
                  f"last close {m15['Close'].iloc[-1]:.5g}, Yahoo {yahoo_reference(sym)}, "
                  f"{time.time() - t0:.0f}s, failed downloads so far {len(FAILED)}")
            print("   last 3 candles:\n" + m15.tail(3).to_string())
