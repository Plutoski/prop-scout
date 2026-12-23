"""
notify.py - sends your setups to Telegram.

    python notify.py test     send one test message (check the bot works)
    python notify.py once     scan all markets once and send any NEW setups
    python notify.py          keep running: scan every 15 minutes, send NEW setups

Signals come straight from the strategy code (no AI in between), so every number
is the code's number. It only messages YOUR chat ID, and never sends the same
setup twice. It finds and reports: you decide and place every trade.

Strategies A (Varis) and B (Jaybe FX) are still paper-tracked on every scan for the
site (journal.py), but since 18 Dec 2026 the ONLY route to Telegram is the Edge Search
(edge_live.py): a version must pass the final test on untouched pre-2021 years. If none
has, alerts stay off. Every alert carries the public notice (edge_live.NOTICE).
"""
import json, os, ssl, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

import certifi
import pandas as pd

import contest
import costs
import edge_live
import jaybe
import journal
import my_journal
import scanner
import seiden
import tg_commands

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
HERE = os.path.dirname(os.path.abspath(__file__))
SENT_FILE = os.path.join(HERE, "sent.json")      # setups already sent
LATEST_FILE = os.path.join(HERE, "latest.json")  # last full scan (for the website)
CANDLES_FILE = os.path.join(HERE, "candles.json")  # recent candles for the website charts
BACKTEST_FILE = os.path.join(HERE, "backtest.json")
REFINE_FILE = os.path.join(HERE, "refine.json")
CONTEST_FILE = os.path.join(HERE, "contest.json")

MIN_SCORE = 7          # STRICT: only setups scoring 7/8 or more
REQUIRE_SWEEP = True   # STRICT: the 1H liquidity sweep must have happened
EVERY_MINUTES = 15     # how often to scan
JOURNAL_PINGS = True   # send strict A and all B setups to your Telegram as JOURNAL setups (not signals)


def send(text):
    """Send one Telegram message to your chat ID only. Returns True if delivered."""
    if not TOKEN or not CHAT_ID:
        print("Telegram is not set up (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing): "
              "nothing sent.")
        return False
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text}).encode()
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    ctx = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(url, data=data, timeout=20, context=ctx) as r:
        if json.load(r).get("ok") is not True:
            raise RuntimeError("Telegram refused the message")
    return True


def setup_key(sym, s):
    """Same strategy + market + direction + entry = same setup (only sent once).
    Strategy A keeps its old key format so earlier alerts are not resent."""
    base = f"{sym}|{s['direction']}|{s['entry']}"
    return base if s.get("strategy", "A") == "A" else f"{s['strategy']}|{base}"


STRATEGY_NAMES = {"A": "Strategy A · Varis rules", "B": "Strategy B · Jaybe FX 8 steps",
                  "C": "Strategy C · Seiden Odds Enhancers", "c": "Contest winner"}


def format_signal(r, s):
    strat = s.get("strategy", "A")
    grade = (f"score {s['score']}/8" if strat == "A" else "A+ (all 8 steps)" if strat == "B"
             else f"Seiden score {s['score']:g}/10")
    lines = [
        f"{'🔴 SELL' if s['direction'] == 'SELL' else '🟢 BUY'} {r['symbol']}  ·  {grade}",
        STRATEGY_NAMES[strat] + (f"  ·  contest winner {s['version']}" if s.get("version") else ""),
        (f"Entry zone {s['entry_zone'][0]} - {s['entry_zone'][1]}  (limit at {s['entry']})"
         if s.get("entry_zone") else f"Entry  {s['entry']}  (limit order)"),
        f"Stop   {s['stop']}",
        (f"TP1    {s['tp1']}  (1:1, close half, move stop to entry)" if s.get("tp1") is not None else None),
        f"TP2    {s['target']}   (RR {s['rr']} after est. costs)",
        (f"Time limit {s['time_limit_hours']}h after fill: close if neither stop nor TP2 is hit"
         if s.get("time_limit_hours") else None),
    ]
    lines = [x for x in lines if x is not None]
    if s.get("break_even_win_rate") is not None:
        lines.append(f"Break-even win rate {s['break_even_win_rate']:.0%}")
    lines += [
        f"Why: {s.get('why', '')}",
        f"Price now {r['price']} · data {r['as_of']}",
    ]
    if r.get("note"):
        lines.append(f"Note: {r['note']}")
    lines.append("Check the zone on your chart before you enter.")
    lines.append(edge_live.NOTICE)
    return "\n".join(lines)


def format_journal_ping(r, s):
    """A strict setup for YOUR journal. Not a proven signal: the coded rules lost money in
    the 2-year test. You decide; replying /took or /skip measures whether your judgement adds
    an edge (my_journal.py)."""
    sid = my_journal.setup_id({"strategy": s.get("strategy", "A"), "symbol": r["symbol"],
                               "direction": s["direction"], "entry": s["entry"], "stop": s["stop"]})
    strat = s.get("strategy", "A")
    lines = [f"📓 JOURNAL SETUP · ID {sid}",
             f"{'🔴 SELL' if s['direction'] == 'SELL' else '🟢 BUY'} {r['symbol']}  ·  "
             + (f"score {s['score']}/8" if strat == "A" else STRATEGY_NAMES.get(strat, strat)),
             (f"Entry zone {s['entry_zone'][0]} - {s['entry_zone'][1]}  (limit at {s['entry']})"
              if s.get("entry_zone") else f"Entry  {s['entry']}  (limit order)"),
             f"Stop   {s['stop']}",
             (f"TP1    {s['tp1']}  (1:1, close half, stop to entry)" if s.get("tp1") is not None else None),
             f"TP2    {s['target']}  ·  48h time limit",
             f"Why: {s.get('why', '')}",
             f"Price now {r.get('price')} · data {r.get('as_of')}",
             "",
             "NOT a proven signal: the coded rules lost money in the 2-year test.",
             "Check your chart, decide, then reply BEFORE the entry fills:",
             f"/took {sid} your reason",
             f"/skip {sid} your reason",
             edge_live.NOTICE]
    return "\n".join(x for x in lines if x is not None)


def swift_levels(s):
    """The signal format shown to users: entry zone, TP1 at 1:1 (half off, stop to
    break-even), TP2 at the target, closed after 48 hours. Tracked the same way
    (outcomes.py "swift")."""
    def decimals(x):
        t = repr(float(x))
        return len(t.split(".")[1]) if "." in t and "e" not in t else 8
    dp = min(max([decimals(s[k]) for k in ("entry", "stop", "target")] + [5 if abs(s["entry"]) < 10 else 2]), 8)
    risk = s["entry"] - s["stop"]
    s["tp1"] = round(s["entry"] + risk, dp)
    if s.get("zone_far") is not None:
        lo, hi = sorted((s["entry"], round(s["zone_far"], dp)))
        s["entry_zone"] = [lo, hi]
    s["time_limit_hours"] = 48
    return s


def candle_rows(df, n):
    """Last n finished candles as [unix_seconds, open, high, low, close] for the site charts."""
    if df is None or df.empty:
        return []
    tail = df.tail(n)
    secs = (tail.index.as_unit("ns").asi8 // 1_000_000_000).tolist()
    cols = [tail[c].round(6).tolist() for c in ("Open", "High", "Low", "Close")]
    return [[t, *vals] for t, *vals in zip(secs, *cols)]


def candles_payload(frames_by_sym, now):
    """15m (2 days) and 1h (7 days) candles per market, written next to latest.json."""
    out = {"generated": now.isoformat(timespec="seconds"), "markets": {}}
    for sym, (d1, h1, m15) in frames_by_sym.items():
        out["markets"][sym] = {"15m": candle_rows(m15, 192), "1h": candle_rows(h1, 168)}
    return out


def load_sent():
    try:
        with open(SENT_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def strict_enough(s, min_score=MIN_SCORE):
    """High-quality only: score high enough AND (if required) the 1H sweep happened."""
    if s["score"] < min_score:
        return False
    if REQUIRE_SWEEP and s.get("score_parts", {}).get("sweep", 0) < 2:
        return False
    return True


def new_signals(results, sent, min_score=MIN_SCORE, with_setup=False):
    """Pick the Strategy A setups worth sending: strict enough and not sent before."""
    out = []
    for r in results:
        if "error" in r:
            continue                      # stale/no data: never send a guess
        for s in r["setups"]:
            key = setup_key(r["symbol"], s)
            if strict_enough(s, min_score) and key not in sent:
                item = (key, format_signal(r, s))
                out.append(item + ((r["symbol"], s),) if with_setup else item)
    return out


def load_backtest():
    try:
        with open(BACKTEST_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def load_contest():
    try:
        with open(CONTEST_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def valid_contest(ct):
    """A contest result we can trust enough to act on."""
    if not isinstance(ct, dict) or ct.get("passes") is not True or not isinstance(ct.get("chosen"), str):
        return False
    p = ct["chosen"].split("/")
    return (len(p) == 3 and p[0] in ("A", "B", "C") and p[1] in ("E1", "E2", "E3", "E4")
            and p[2] in ("all", "ldn_ny"))


def contest_field(ct):
    return "r_jaybe" if ct["chosen"].split("/")[1] == "E4" else "r_hold"


def allowed_strategies(e, j):
    """Which Edge Search versions may send Telegram alerts, and why (plain words)."""
    return edge_live.allowed(e, j)


def backtest_brief(bt):
    """The few numbers the website shows from the backtest."""
    if bt is None:
        return None
    out = {"generated": bt.get("generated"), "data_from": bt.get("data_from"),
           "data_to": bt.get("data_to"), "costs_are_estimates": bt.get("costs_are_estimates"),
           "trend_rule": bt.get("trend_rule_baseline"), "alerts_from": bt.get("alerts_from"),
           "source": bt.get("source"), "markets": bt.get("markets"),
           "dev_days_from": bt.get("dev_days_from"), "dev_days_to": bt.get("dev_days_to"),
           "strategies": {}}
    for name, e in bt.get("strategies", {}).items():
        v = e.get("verdict", {})
        m = v.get("best_management", "hold")
        out["strategies"][name] = {"setups_found": e.get("setups_found"), "verdict": v,
                                   "fair_test": e.get(m, {}).get("fair_test"),
                                   "dev_days": e.get(m, {}).get("dev_days"),
                                   "by_market": e.get(m, {}).get("by_market"),
                                   "by_quarter": e.get(m, {}).get("by_quarter"),
                                   "random": e.get("random_baseline")}
    return out


def refine_brief():
    """The Strategy A refinement result, for the website (refine.py)."""
    try:
        with open(REFINE_FILE) as f:
            r = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    ch = r.get("chosen") or {}
    return {"generated": r.get("generated"), "dev_until": r.get("dev_until"),
            "data_from": r.get("data_from"), "data_to": r.get("data_to"),
            "versions_tested": len(r.get("versions", {})), "chosen": ch.get("version"),
            "chosen_dev": ch.get("dev"), "chosen_holdout": ch.get("holdout"),
            "chosen_random": ch.get("random_holdout_avg_r"),
            "today_dev": (r.get("today_rules") or {}).get("dev"),
            "trend_holdout": r.get("trend_holdout"), "verdict": r.get("verdict")}


def contest_brief(ct):
    if not ct:
        return None
    return {k: ct.get(k) for k in ("generated", "markets", "periods", "costs_are_estimates",
                                   "win_goal", "min_trades", "chosen", "win_rate_goal_met",
                                   "checks", "passes", "test_detail", "why")} | {
        "versions": {n: v.get("pick") for n, v in (ct.get("versions") or {}).items()}}


def scan_once():
    now = pd.Timestamp.now(tz="UTC")
    results, b_results, m15_by_sym, frames_by_sym = [], [], {}, {}
    for sym in scanner.MARKETS:
        try:
            d1, h1, m15 = scanner.fetch_frames(sym)
            if d1.empty or h1.empty or m15.empty:
                raise RuntimeError("no data right now")
            m15_by_sym[sym] = m15
            old = scanner.stale_minutes(sym, m15.index[-1])
            if old:
                r = {"error": (f"{sym}: STALE DATA. The latest candle is {old} minutes old "
                               f"({m15.index[-1]}), so no setups are shown.")}
                rb = {"symbol": sym, "strategy": "B", "setups": [], "error": r["error"]}
            else:
                frames_by_sym[sym] = (d1, h1, m15)
                r = scanner.analyze(sym, d1, h1, m15)
                rb = jaybe.analyze(sym, h1, m15)
                rb["price"], rb["as_of"], rb["note"] = r["price"], r["as_of"], r["note"]
        except Exception as e:            # one bad market must not stop the rest
            r = {"error": f"{sym}: scan failed ({e})"}
            rb = {"symbol": sym, "strategy": "B", "setups": [], "error": r["error"]}
        r.setdefault("symbol", sym)
        results.append(r)
        b_results.append(rb)

    for r in results + b_results:
        for s_ in r.get("setups", []) or []:
            swift_levels(s_)

    # Paper-track everything both strategies found (nobody trades these)
    j = journal.load()
    new_for_journal = []                 # (result, setup) seen for the first time
    for r in results:
        for s in r.get("setups", []):
            strict = strict_enough(s)
            if journal.add(j, r["symbol"], s, now, strict, alerted=False) and strict:
                new_for_journal.append((r, s))
    for rb in b_results:
        for s in rb.get("setups", []):
            if journal.add(j, rb["symbol"], s, now, True, alerted=False):
                new_for_journal.append((rb, s))
    journal.update(j, m15_by_sym)
    if JOURNAL_PINGS:
        for r, s in new_for_journal:
            try:
                send(format_journal_ping(r, s))
            except Exception as err:     # a failed ping must never stop the scan
                print(f"journal ping skipped ({err})")

    bt = load_backtest()
    ct = load_contest()
    e = edge_live.load_edge()
    allowed, why = allowed_strategies(e, j)
    sent = load_sent()
    picks, edge_signals = [], []
    open_trades = any(x.get("r") is None for x in j.get("edge_trades", []))
    if allowed or open_trades:
        edge_bars = {}
        for sym in edge_live.ed.MARKETS:     # Edge Search's own markets only (its tests)
            try:
                edge_bars[sym] = edge_live.live_bars(sym, scanner.fetch)
            except Exception as err:
                print(f"edge bars {sym}: skipped ({err})")
        edge_live.track(j, edge_bars, now)
        if allowed:
            edge_signals = edge_live.live_signals(edge_bars, e, allowed, now)
            for s in edge_signals:
                k = f"edge|{s['version']}|{s['symbol']}|{s['direction']}|{s['signal_time']}"
                if k not in sent:
                    picks.append((k, edge_live.format_signal(s), (s["symbol"], s)))

    if j.get("gate") != allowed and j.get("gate") is not None:
        names = ", ".join(allowed) or "none"
        send(f"ℹ️ Prop Scout alert settings changed.\nAlerts now come from: {names}.\nWhy: {why}.\n"
             + edge_live.NOTICE)
    j["gate"], j["gate_why"] = allowed, why

    delivered = 0
    for key, text, (sym, s) in picks:
        if send(text):                    # only remember setups that really arrived
            sent[key] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            edge_live.record(j, s)
            delivered += 1
    latest = {"scanned_at": now.isoformat(timespec="seconds"),
              "results": results, "jaybe": b_results,
              "alerts_from": allowed, "alerts_why": why,
              "costs_are_estimates": costs.COSTS_ARE_ESTIMATES,
              "track_record": journal.summary(j),
              "backtest": backtest_brief(bt),
              "refine": refine_brief(),
              "contest": contest_brief(ct),
              "edge": edge_live.brief(e),
              "edge_signals": edge_signals,
              "ledger": journal.ledger(j),
              "my_journal": my_journal.summary(j["entries"], my_journal.load_marks()),
              "notice": edge_live.NOTICE}
    tg_commands.handle(TOKEN, CHAT_ID, json.loads(json.dumps(latest, default=str)), j, send)
    journal.save(j)
    with open(SENT_FILE, "w") as f:
        json.dump(sent, f, indent=1)
    with open(LATEST_FILE, "w") as f:
        json.dump(latest, f, indent=1, default=str)
    try:
        with open(CANDLES_FILE, "w") as f:
            json.dump(candles_payload(frames_by_sym, now), f, separators=(",", ":"))
    except Exception as err:                    # charts are a nice-to-have, never stop the scan
        print(f"candles.json skipped ({err})")
    stamp = datetime.now().strftime("%H:%M")
    errors = [r["error"] for r in results if "error" in r]
    print(f"[{stamp}] scanned {len(results)} markets, sent {delivered} new signal(s), "
          f"alerts from {allowed or 'none'}"
          + (f"; skipped: {'; '.join(errors)}" if errors else ""))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "loop"
    if mode == "test":
        if not send("✅ Prop Scout is connected. Your setups will arrive here."):
            raise SystemExit("Test message NOT sent: add the TELEGRAM_BOT_TOKEN and "
                             "TELEGRAM_CHAT_ID secrets first.")
        print("Test message sent. Check Telegram.")
    elif mode == "once":
        scan_once()
    else:
        print(f"Scanning every {EVERY_MINUTES} minutes. Leave this window open. "
              f"To stop, click the red circle on this window.")
        while True:
            try:
                scan_once()
            except Exception as e:
                print(f"Scan failed, will retry next round: {e}")
            time.sleep(EVERY_MINUTES * 60)
