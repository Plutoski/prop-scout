"""
edge_data.py - candles for the Edge Search, for the two periods.

  pick  : 2021-01-01 to 2026-12-10  (years already looked at; versions are picked here)
  final : before 2021-01-01         (untouched; used once, for the final verdict)

Only 1h / 4h / 1d candles are needed (15m was dropped after the research).
Each period also loads WARMUP_DAYS of earlier candles so indicators like the 200-bar
average have values on day one. Warm-up candles are only used to compute indicators:
no trade can start before the period's first day (edge_engine enforces this through
df.attrs["trade_from"] / ["trade_to"]).

Sources (all free):
  forex  : FXCM 1-minute files, turned into 1h candles
  crypto : Binance 1h candles
  gold   : Binance PAXGUSDT 1h (gold-backed token), weekend candles removed
"""
import pandas as pd

import history

T = lambda s: pd.Timestamp(s, tz="UTC")
PERIODS = {"pick": (T("2021-01-01"), T("2026-12-11")),
           "final": (T("2012-01-01"), T("2021-01-01"))}
WARMUP_DAYS = 320
TFS = ("1h", "4h", "1d")
GROUPS = {"forex": ("EURUSD", "GBPUSD", "AUDUSD"),
          "crypto": ("BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "BNBUSD", "DOGEUSD", "ADAUSD")}
MARKETS = GROUPS["forex"] + ("XAUUSD",) + GROUPS["crypto"]
CRYPTO = GROUPS["crypto"]
FINAL_EXCLUDED = ("SOLUSD",)     # history starts Aug 2020: too short to judge


def group_of(sym):
    for g, members in GROUPS.items():
        if sym in members:
            return g
    return None


def hourly(sym, start, end):
    """1h candles (Open/High/Low/Close, UTC) from the market's free source."""
    if sym in history.FXCM:
        m1 = history.fxcm_1m(sym, start, end)
        h1 = history.resample(m1, "1h")
    else:
        h1 = history.binance_15m(sym, start, end, interval="1h")
        if h1 is not None and not h1.empty:
            h1 = h1[["Open", "High", "Low", "Close"]]
            if sym in history.METAL_HOURS_ONLY:
                wd, hr = h1.index.weekday, h1.index.hour
                closed = (wd == 5) | ((wd == 6) & (hr < 23)) | ((wd == 4) & (hr >= 21))
                h1 = h1[~closed]
    if h1 is None or h1.empty:
        return pd.DataFrame()
    h1 = h1[(h1.index >= start) & (h1.index < end)]
    return h1[~h1.index.duplicated()].sort_index()


def make_bars(h1, trade_from, trade_to):
    """{"1h","4h","1d"} from 1h candles, each tagged with the tradable window."""
    if h1.empty:
        return {}
    out = {"1h": h1, "4h": history.resample(h1, "4h"), "1d": history.resample(h1, "1D")}
    for df in out.values():
        df.attrs["trade_from"], df.attrs["trade_to"] = trade_from, trade_to
    return out


def bars(sym, period, fetch=hourly):
    """Candles for one market and period; {} if the source has nothing there."""
    start, end = PERIODS[period]
    h1 = fetch(sym, start - pd.Timedelta(days=WARMUP_DAYS), end)
    if h1 is None or h1.empty or h1.index.max() < start:
        return {}
    return make_bars(h1, start, end)
