"""
edge_live.py - live setups from Edge Search versions that PASSED, for Telegram and the site.

  * Only versions in edge.json "eligible" (final verdict pass + win chance built) can alert.
  * Signals use CLOSED candles only, built exactly like the backtest (edge_families).
  * Each alert shows a win chance as a range, its source and sample size, the break-even
    win rate when there is a fixed target, and the version's average R on 2021-2026.
  * Every alert is paper-tracked with the same engine as the backtest. A version that has
    30 finished alerts with an average below 0 is switched off (kill switch).
"""
import json

import numpy as np
import pandas as pd

import edge_data as ed
import edge_engine as en
import edge_families as ef
import edge_winchance as ew

EDGE_FILE = "edge.json"
KILL_AFTER = 30
NOTICE = ("Research tool, not financial advice. Past results don't guarantee future results. "
          "Trading costs are estimates. You decide and place every trade.")
TF_DELTA = {"1h": pd.Timedelta(hours=1), "4h": pd.Timedelta(hours=4), "1d": pd.Timedelta(days=1)}
EXIT_WORDS = {"trail": "exit when price closes beyond the last {n} candles' low/high",
              "sma": "exit when price closes back through the {n}-candle average"}


def load_edge(path=EDGE_FILE):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def valid_edge(e):
    """An edge.json we can act on: a final verdict, eligible names we know, a win chance each.
    Anything malformed counts as 'no verdict' (never an exception)."""
    try:
        if not isinstance(e, dict) or e.get("stage") != "final" or not isinstance(e.get("eligible"), list):
            return False
        fin, wc = e.get("final"), e.get("winchance")
        if not isinstance(fin, dict) or not isinstance(wc, dict):
            return False
        return all(isinstance(n, str) and n in ef.BY_NAME and isinstance(fin.get(n), dict)
                   and fin[n].get("passes") is True and isinstance(wc.get(n), dict)
                   and wc[n].get("source") in ("model", "table", "plain")
                   for n in e["eligible"])
    except Exception:
        return False


def killed(j, name):
    done = [x["r"] for x in j.get("edge_trades", []) if x["version"] == name and x.get("r") is not None]
    return len(done) >= KILL_AFTER and float(np.mean(done)) < 0


def allowed(e, j):
    """(versions that may alert, why in plain words)."""
    if not valid_edge(e):
        return [], "no Edge Search version has passed the final test yet, so alerts are off"
    ok = [n for n in e["eligible"] if not killed(j, n)]
    stopped = [n for n in e["eligible"] if n not in ok]
    if not e["eligible"]:
        return [], "no Edge Search version passed the final test on untouched years, so alerts are off"
    why = "passed the Edge Search final test on years it was never tuned on"
    if stopped:
        why += f"; stopped by the kill switch: {', '.join(stopped)}"
    return ok, why


def closed(bars, now):
    """Drop candles that haven't finished yet."""
    out = {}
    for tf, df in bars.items():
        keep = df[df.index + TF_DELTA[tf] <= now]
        keep.attrs.update(df.attrs)
        out[tf] = keep
    return out


def live_bars(sym, fetch):
    """1h/4h/1d candles from ~2 years of live 1h data (fetch(ticker, period, interval))."""
    import scanner
    h1 = fetch(scanner.MARKETS[sym], "730d", "1h")
    if h1 is None or h1.empty:
        return {}
    h1 = h1[["Open", "High", "Low", "Close"]].copy()
    h1.index = h1.index.tz_convert("UTC") if h1.index.tz is not None else h1.index.tz_localize("UTC")
    far = pd.Timestamp("2100-01-01", tz="UTC")
    return ed.make_bars(h1, h1.index[0], far)


def _setup(name, sym, df, row, e):
    v = ef.BY_NAME[name]
    buy = row["direction"] == "BUY"
    price = float(df["Close"].iloc[-1])
    sd = float(row["stop_dist"])
    traits = {t: (None if pd.isna(row.get(t)) else float(row.get(t))) for t in ew.TRAITS if t in row}
    p, lo, hi, src, n = ew.chance(e["winchance"][name], traits)
    tr = row.get("target_r")
    tr = None if tr is None or tr != tr else float(tr)
    cost_r = en.trade_cost(sym, price, df.index[-1]) / sd
    kind, k = en._parse_exit(row.get("exit"))
    bars_limit = row.get("max_bars")
    limit = ef.MAX_HOLD[v["tf"]] if bars_limit is None or bars_limit != bars_limit else int(bars_limit)
    pick = next((x for x in e.get("versions", []) if x["name"] == name), {})
    return {"version": name, "symbol": sym, "tf": v["tf"], "family": v["family"],
            "direction": row["direction"], "signal_time": df.index[-1].isoformat(),
            "entry": round(price, 6), "stop": round(price - sd if buy else price + sd, 6),
            "stop_dist": sd, "target": None if tr is None else round(price + tr * sd if buy else price - tr * sd, 6),
            "exit_rule": (EXIT_WORDS[kind].format(n=k) if kind in EXIT_WORDS else "fixed hold")
                         + f", or after {limit} candles",
            "exit": row.get("exit"), "max_bars": limit, "target_r": tr,
            "win_chance": round(p, 3), "win_low": round(lo, 3), "win_high": round(hi, 3),
            "chance_source": src, "chance_n": n,
            "break_even": None if tr is None else round(ew.break_even(tr, cost_r), 3),
            "expected_r": pick.get("avg_r")}


def live_signals(bars_by_sym, e, names, now):
    """Setups that fired on the last closed candle of each allowed version."""
    out = []
    cbars = {s: closed(b, now) for s, b in bars_by_sym.items() if b}
    for name in names:
        v = ef.BY_NAME[name]
        try:
            if v["family"] in ef.CROSS_MARKET:
                days = [b["1d"].index[-1] for b in cbars.values() if len(b.get("1d", []))]
                if not days:
                    continue
                sigs = ef.xmom_signals(v, cbars, max(days).weekday())
            else:
                sigs = {s: ef.signals(v, s, b) for s, b in cbars.items()}
            for sym, sig in sigs.items():
                if sig is None or len(sig) == 0:
                    continue
                df = cbars[sym][v["tf"]]
                last = sig[sig["i"] == len(df) - 1]
                for _, row in last.iterrows():
                    out.append(_setup(name, sym, df, row.to_dict(), e))
        except Exception as err:                      # one version must not stop the scan
            print(f"edge_live {name}: skipped ({err})")
    return out


def format_signal(s):
    lines = [f"{'🔴 SELL' if s['direction'] == 'SELL' else '🟢 BUY'} {s['symbol']}  ·  {s['tf']} candles",
             f"Edge Search · {s['version']}",
             f"Entry  about {s['entry']}  (market, next candle)",
             f"Stop   {s['stop']}"]
    lines.append(f"Target {s['target']}" if s["target"] is not None else f"Exit   {s['exit_rule']}")
    chance = (f"Win chance {s['win_chance']:.0%} (range {s['win_low']:.0%}-{s['win_high']:.0%}, "
              f"{s['chance_n']} past trades, {s['chance_source']})")
    if s["break_even"] is not None:
        chance += f" · break-even at this target {s['break_even']:.0%}"
    lines.append(chance)
    if s.get("expected_r") is not None:
        lines.append(f"Average per trade 2021-2026: {s['expected_r']:+.2f}R after est. costs")
    lines.append(NOTICE)
    return "\n".join(lines)


def record(j, s):
    """Paper-track one alerted setup."""
    j.setdefault("edge_trades", []).append({k: s[k] for k in (
        "version", "symbol", "tf", "direction", "signal_time", "stop_dist", "exit", "max_bars", "target_r")}
        | {"r": None})


def track(j, bars_by_sym, now):
    """Score open paper trades with the backtest engine once they have finished."""
    for x in j.get("edge_trades", []):
        if x.get("r") is not None or x["symbol"] not in bars_by_sym:
            continue
        df = closed(bars_by_sym[x["symbol"]], now).get(x["tf"])
        if df is None or df.empty:
            continue
        pos = df.index.get_indexer([pd.Timestamp(x["signal_time"])])[0]
        if pos < 0:
            continue
        sig = pd.DataFrame([{"i": pos, "direction": x["direction"], "stop_dist": x["stop_dist"],
                             "target_r": x["target_r"] if x["target_r"] is not None else np.nan,
                             "exit": x["exit"], "max_bars": x["max_bars"]}])
        df2 = df.copy()
        df2.attrs["trade_from"], df2.attrs["trade_to"] = df.index[0], df.index[-1] + TF_DELTA[x["tf"]]
        trades = en.simulate(x["symbol"], df2, sig, ef.MAX_HOLD[x["tf"]])
        if trades and trades[0]["reason"] != "period_end":
            x["r"], x["closed_at"] = round(trades[0]["r"], 4), trades[0]["exit_time"].isoformat()


def brief(e):
    """What the website shows from edge.json (None if it is missing or malformed)."""
    try:
        return _brief(e)
    except Exception as err:
        print(f"edge brief skipped ({err})")
        return None


def _brief(e):
    if not isinstance(e, dict):
        return None
    keep = ("generated", "stage", "n_trials", "pbo", "pbo_max", "dsr_min", "forwarded", "final",
            "eligible", "no_data_pick", "no_data_final", "missing_parts", "missing_parts_final")
    out = {k: e.get(k) for k in keep}
    out["versions"] = [{k: r.get(k) for k in ("name", "family", "tf", "param", "trades", "win_rate", "avg_r",
                                              "max_dd_r", "t_daily", "dsr", "random_avg", "candidate", "gates")}
                       for r in e.get("versions", [])]
    out["calibration"] = {n: (w.get("calibration") or {}) | {"source": w.get("source")}
                          for n, w in (e.get("winchance") or {}).items()}
    return out
