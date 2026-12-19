"""
journal.py - the live track record (paper trading, stage 3 of the kocer guide).

Every setup both strategies find is written down the moment it appears, then checked
on every scan against the 15m candles that came after it, with the same conservative
rules as the backtest (outcomes.py). Nobody trades these: they are only counted.

Since 18 Dec 2026 each entry is also scored the way signals are now shown ("swift":
TP1 at 1:1 then break-even, TP2 at the target, closed after 48 hours), and gets a RANDOM
TWIN: the same levels in a coin-flip direction, scored the same way. The public ledger
compares every strategy with its twins, so luck and plain market drift are visible.

Kill switch, written down on day one (kocer guide, section 16): once a strategy has
KILL_AFTER finished live alerts, and their average result after costs is below zero,
its Telegram alerts stop until the rules are reviewed. It keeps being tracked.
"""
import json
import os
import zlib

import pandas as pd

import outcomes

HERE = os.path.dirname(os.path.abspath(__file__))
JOURNAL_FILE = os.path.join(HERE, "journal.json")
KILL_AFTER = 30
FINAL = ("win", "loss", "half_win", "timeout", "expired", "cancelled", "invalid")


def load():
    try:
        with open(JOURNAL_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"entries": []}


def save(j):
    with open(JOURNAL_FILE, "w") as f:
        json.dump(j, f, indent=1, default=str)


def key(e):
    return f"{e['strategy']}|{e['symbol']}|{e['direction']}|{e['entry']}|{e['stop']}"


def add(j, symbol, setup, created, strict, alerted):
    """Write a setup down the first time it is seen. Returns True if it was new."""
    e = {"strategy": setup["strategy"], "symbol": symbol, "direction": setup["direction"],
         "entry": setup["entry"], "stop": setup["stop"], "target": setup["target"],
         "rr": setup.get("rr"), "score": setup.get("score"), "strict": bool(strict),
         "alerted": bool(alerted), "created": str(created), "status": "pending",
         "r_hold": None, "r_jaybe": None, "r_swift": None, "r_twin": None,
         "zone_far": setup.get("zone_far")}
    k = key(e)
    if any(key(x) == k for x in j["entries"]):
        return False
    j["entries"].append(e)
    return True


def twin(e):
    """Same entry and distances, direction set by a fair coin seeded from the entry's key
    (so it never changes between scans)."""
    flip = zlib.crc32(key(e).encode()) % 2 == 1
    if not flip:
        return dict(e)
    d = "SELL" if e["direction"] == "BUY" else "BUY"
    return dict(e, direction=d, stop=2 * e["entry"] - e["stop"], target=2 * e["entry"] - e["target"])


def mark_alerted(j, symbol, setup):
    k = f"{setup['strategy']}|{symbol}|{setup['direction']}|{setup['entry']}|{setup['stop']}"
    for e in j["entries"]:
        if key(e) == k:
            e["alerted"] = True


def update(j, m15_by_sym):
    """Re-check every unfinished entry against the candles since it was found."""
    for e in j["entries"]:
        done_swift = e.get("swift_status") in FINAL and e.get("twin_status") in FINAL
        if (e["status"] in FINAL and done_swift) or e["symbol"] not in m15_by_sym:
            continue
        m15 = m15_by_sym[e["symbol"]].copy()
        m15.index = pd.to_datetime(m15.index, utc=True)
        created = pd.Timestamp(e["created"])
        after = m15[m15.index >= created]
        if after.empty or m15.index[0] > created:
            continue            # no candles yet, or the window no longer covers it
        hold = outcomes.resolve(e, after, "hold")
        jay = outcomes.resolve(e, after, "jaybe")
        sw = outcomes.resolve(e, after, "swift")
        tw = outcomes.resolve(twin(e), after, "swift")
        e["status"] = hold["status"]
        e["r_hold"], e["r_jaybe"] = hold.get("r"), jay.get("r")
        e["r_swift"], e["r_twin"] = sw.get("r"), tw.get("r")
        e["swift_status"], e["twin_status"] = sw["status"], tw["status"]
        e["filled_at"], e["closed_at"] = hold.get("filled_at"), hold.get("closed_at")


def summary(j):
    """Per strategy: all setups, strict ones, and the ones actually alerted."""
    out = {}
    for strat in ("A", "B", "c"):        # c = the contest winner
        es = [e for e in j["entries"] if e["strategy"] == strat]
        for name, group in (("all", es), ("strict", [e for e in es if e["strict"]]),
                            ("alerted", [e for e in es if e["alerted"]])):
            out[f"{strat}_{name}"] = {
                "hold": outcomes.summarize([{"status": e["status"], "r": e["r_hold"]} for e in group]),
                "jaybe": outcomes.summarize([{"status": e["status"], "r": e["r_jaybe"]} for e in group]),
                "swift": outcomes.summarize([{"r": e.get("r_swift")} for e in group]),
                "twin": outcomes.summarize([{"r": e.get("r_twin")} for e in group]),
                "tracked": len(group),
                "waiting": sum(1 for e in group if e["status"] in ("pending", "open")),
            }
    return out


def killed(j, strategy, field="r_hold"):
    """True if this strategy's live alerts have failed the day-one rule."""
    done = [e[field] for e in j["entries"]
            if e["strategy"] == strategy and e["alerted"] and e.get(field) is not None]
    return len(done) >= KILL_AFTER and sum(done) / len(done) < 0


LEDGER_KEYS = ("strategy", "symbol", "direction", "entry", "stop", "target", "zone_far", "score",
               "strict", "alerted", "created", "status", "filled_at", "closed_at",
               "r_swift", "r_twin", "swift_status")


def ledger(j):
    """Every setup ever written down, newest first, for the public ledger page.
    Entries are never edited after the fact except to record what price did next; the
    data branch's git history shows every change. Each row carries its short journal ID
    (my_journal.setup_id), used by /took and /skip."""
    import my_journal
    rows = [dict({k: e.get(k) for k in LEDGER_KEYS}, id=my_journal.setup_id(e)) for e in j.get("entries", [])]
    for x in j.get("edge_trades", []):
        rows.append({"strategy": "edge:" + x["version"], "symbol": x["symbol"], "direction": x["direction"],
                     "created": x["signal_time"], "status": "closed" if x.get("r") is not None else "open",
                     "closed_at": x.get("closed_at"), "r_swift": x.get("r"), "alerted": True})
    return sorted(rows, key=lambda r: str(r.get("created")), reverse=True)
