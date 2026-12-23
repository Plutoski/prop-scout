"""Turn a Freqtrade backtest into R per trade and compare with Prop Scout's own result.

R = profit per unit / risk per unit, where risk = entry - stop (2 x ATR(20) at entry),
recomputed from the same candles. Runs inside the Freqtrade Docker image.
"""
import json
import sys
from pathlib import Path

import pandas as pd
from freqtrade.data.btanalysis import load_backtest_data

UD = Path("/freqtrade/user_data")
PROP_SCOUT = {"trades": 131, "win_rate": 0.34, "avg_r": 2.17, "period": "2021-01-01 to 2026-12-10"}


def atr(df, n=20):
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def main():
    trades = load_backtest_data(UD / "backtest_results")
    rows = []
    for _, t in trades.iterrows():
        f = UD / "data" / "binanceus" / f"{t['pair'].replace('/', '_')}-1d.feather"
        c = pd.read_feather(f)
        c["atr"] = atr(c)
        before = c[c["date"] < t["open_date"]]
        risk = 2.0 * float(before["atr"].iloc[-1]) if len(before) else float("nan")
        r = float(t["profit_ratio"]) * float(t["open_rate"]) / risk if risk and risk > 0 else float("nan")
        rows.append({"pair": t["pair"], "open": str(t["open_date"])[:10], "close": str(t["close_date"])[:10],
                     "exit": t["exit_reason"], "profit_pct": round(float(t["profit_ratio"]) * 100, 2), "r": round(r, 3)})
    df = pd.DataFrame(rows)
    rs = df["r"].dropna()
    out = {"freqtrade": {"trades": int(len(df)), "win_rate": round(float((rs > 0).mean()), 3) if len(rs) else None,
                         "avg_r": round(float(rs.mean()), 3) if len(rs) else None,
                         "total_r": round(float(rs.sum()), 2) if len(rs) else None,
                         "exit_reasons": df["exit"].value_counts().to_dict() if len(df) else {},
                         "by_pair": df.groupby("pair")["r"].agg(["count", "mean"]).round(3).to_dict("index") if len(df) else {}},
           "prop_scout": PROP_SCOUT, "trades": rows}
    (UD / "r_report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: v for k, v in out.items() if k != "trades"}, indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
