"""
explain_zones.py - shows every strong move on the 15m chart and WHY the scanner
kept or rejected the zone behind it. It uses the scanner's own code, so what it
says is exactly what the scanner does. Use it whenever the scanner disagrees
with your eye.

Run:  python explain_zones.py GBPUSD           (last 3 days)
      python explain_zones.py GBPUSD 5         (last 5 days)
      python explain_zones.py GBPUSD 3 1.281   (only moves with a zone near 1.281)
"""
import sys
import pandas as pd
import scanner as s

sym = (sys.argv[1] if len(sys.argv) > 1 else "GBPUSD").upper()
days = int(sys.argv[2]) if len(sys.argv) > 2 else 3
near = float(sys.argv[3]) if len(sys.argv) > 3 else None
if sym not in s.MARKETS:
    sys.exit(f"Unknown market. Use one of: {list(s.MARKETS)}")

m15 = s.fetch(s.MARKETS[sym], "30d", "15m")
o, h, l, c = (m15[k].values for k in ("Open", "High", "Low", "Close"))
body, avg = s.moves(m15)       # move = previous close -> this close
cutoff = m15.index[-1] - pd.Timedelta(days=days)
dec = 5 if sym in ("EURUSD", "GBPUSD", "AUDUSD") else 2

print(f"{sym}: strong 15m moves in the last {days} days (price now {c[-1]:.{dec}f})\n")
for i in range(21, len(m15) - 1):
    if m15.index[i] < cutoff:
        continue
    zone, reason = s.check_move(m15, i, body, avg)
    if reason == "not a strong move":
        continue
    if near is not None and not (min(l[max(i - 3, 0):i + 1]) <= near * 1.0015
                                 and max(h[max(i - 3, 0):i + 1]) >= near * 0.9985):
        continue
    kind = "demand (up move)" if c[i] > c[i - 1] else "supply (down move)"
    print(f"{m15.index[i]}  {kind}, move {body[i] / avg[i - 1]:.1f}x average")
    if zone:
        print(f"   zone {zone['bottom']:.{dec}f} - {zone['top']:.{dec}f} "
              f"({zone['base_candles']} base candles)")
    print(f"   {'KEPT' if zone else 'REJECTED'}: {reason}")
    if near is not None:   # show the candles leading into the move
        for k in range(max(i - 4, 0), i + 1):
            tag = "  <- the strong move" if k == i else ""
            print(f"      {m15.index[k]}  O {o[k]:.{dec}f}  H {h[k]:.{dec}f}  "
                  f"L {l[k]:.{dec}f}  C {c[k]:.{dec}f}  move {body[k] / avg[i - 1]:.1f}x avg{tag}")
    print()
