import pandas as pd, numpy as np
T0 = pd.Timestamp("2026-11-02 00:00", tz="UTC")
def path_candles(points, start=1.1000, wick=0.00002):
    """points: list of (target_price, n_candles). Linear 15m path."""
    closes=[]; p=start
    for tgt,n in points:
        for k in range(1,n+1):
            closes.append(p+(tgt-p)*k/n)
        p=tgt
    rows=[]; prev=start
    for c in closes:
        o=prev; rows.append([o,max(o,c)+wick,min(o,c)-wick,c]); prev=c
    idx=[T0+pd.Timedelta(minutes=15*i) for i in range(len(rows))]
    return pd.DataFrame(rows,columns=["Open","High","Low","Close"],index=idx)
def to_h1(m15):
    return m15.resample("1h").agg({"Open":"first","High":"max","Low":"min","Close":"last"}).dropna()
BULL=[(1.1060,32),(1.1030,24),(1.1090,32),(1.1060,24),(1.1160,8),(1.1170,4),
      (1.1120,16),(1.1135,8),(1.1063,24),(1.1145,7)]
