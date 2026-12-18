"""
journal.py - the live track record (paper trading, stage 3 of the kocer guide).

Every setup both strategies find is written down the moment it appears, then checked
on every scan against the 15m candles that came after it, with the same conservative
rules as the backtest (outcomes.py). Nobody trades these: they are only counted.

Kill switch, written down on day one (kocer guide, section 16): once a strategy has
KILL_AFTER finished live alerts, and their average result after costs is below zero,
its Telegram alerts stop until the rules are reviewed. It keeps being tracked.
"""
import json
import os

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
         "r_hold": None, "r_jaybe": None}
    k = key(e)
    if any(key(x) == k for x in j["entries"]):
        return False
    j["entries"].append(e)
    return True


def mark_alerted(j, symbol, setup):
    k = f"{setup['strategy']}|{symbol}|{setup['direction']}|{setup['entry']}|{setup['stop']}"
    for e in j["entries"]:
        if key(e) == k:
            e["alerted"] = True


def update(j, m15_by_sym):
    """Re-check every unfinished entry against the candles since it was found."""
    for e in j["entries"]:
        if e["status"] in FINAL or e["symbol"] not in m15_by_sym:
            continue
        m15 = m15_by_sym[e["symbol"]].copy()
        m15.index = pd.to_datetime(m15.index, utc=True)
        created = pd.Timestamp(e["created"])
        after = m15[m15.index >= created]
        if after.empty or m15.index[0] > created:
            continue            # no candles yet, or the window no longer covers it
        hold = outcomes.resolve(e, after, "hold")
        jay = outcomes.resolve(e, after, "jaybe")
        e["status"] = hold["status"]
        e["r_hold"], e["r_jaybe"] = hold.get("r"), jay.get("r")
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
                "tracked": len(group),
                "waiting": sum(1 for e in group if e["status"] in ("pending", "open")),
            }
    return out


def killed(j, strategy, field="r_hold"):
    """True if this strategy's live alerts have failed the day-one rule."""
    done = [e[field] for e in j["entries"]
            if e["strategy"] == strategy and e["alerted"] and e.get(field) is not None]
    return len(done) >= KILL_AFTER and sum(done) / len(done) < 0
