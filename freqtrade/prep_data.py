"""Write Binance (global) daily candles as Freqtrade feather files, for backtesting.

GitHub's servers are in the US, where Binance's live API is blocked, so the backtest reads
Binance's public data files (data.binance.vision, the same source Prop Scout's own tests
use) and runs under the binanceus market list. Prices are Binance global's.
Usage: python freqtrade/prep_data.py  (from the repo root)
"""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import history  # noqa: E402

PAIRS = {"BTCUSD": "BTC_USDT", "ETHUSD": "ETH_USDT", "SOLUSD": "SOL_USDT", "XRPUSD": "XRP_USDT",
         "BNBUSD": "BNB_USDT", "DOGEUSD": "DOGE_USDT", "ADAUSD": "ADA_USDT"}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_data", "data", "binanceus")
START = pd.Timestamp("2020-06-01", tz="UTC")          # warm-up for the 2021-01-01 test start
END = pd.Timestamp("2026-12-11", tz="UTC")            # same end as the Edge Search picking period


def main():
    os.makedirs(OUT, exist_ok=True)
    for sym, name in PAIRS.items():
        df = history.binance_15m(sym, START, END, interval="1d")
        if df is None or df.empty:
            print(f"{sym}: no data")
            continue
        df = df[(df.index >= START) & (df.index < END)]
        out = pd.DataFrame({"date": df.index, "open": df["Open"].values, "high": df["High"].values,
                            "low": df["Low"].values, "close": df["Close"].values, "volume": df["Volume"].values})
        out.reset_index(drop=True).to_feather(os.path.join(OUT, f"{name}-1d.feather"))
        print(f"{sym}: {len(out)} daily candles {out['date'].iloc[0]:%Y-%m-%d} to {out['date'].iloc[-1]:%Y-%m-%d}")
    if history.FAILED:
        print(f"WARNING: {len(history.FAILED)} files failed to download")
        sys.exit(1)


if __name__ == "__main__":
    main()
