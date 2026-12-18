"""
notify.py - sends your setups to Telegram.

    python notify.py test     send one test message (check the bot works)
    python notify.py once     scan all markets once and send any NEW setups
    python notify.py          keep running: scan every 15 minutes, send NEW setups

Signals come straight from the strategy code (no AI in between), so every number
is the code's number. It only messages YOUR chat ID, and never sends the same
setup twice. It finds and reports: you decide and place every trade.

Two strategies run side by side (your choice, 18 Dec):
  A = your Varis rules (scanner.py)      B = Jaybe FX's 8 steps (jaybe.py)
Both are paper-tracked on every scan (journal.py). Telegram alerts only come from
the strategy the backtest says beats the dumb baselines after costs
(backtest.json "alerts_from"). Before the first backtest exists, strict A alerts
are sent as before.
"""
import json, os, ssl, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

import certifi
import pandas as pd

import contest
import costs
import jaybe
import journal
import scanner
import seiden

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
HERE = os.path.dirname(os.path.abspath(__file__))
SENT_FILE = os.path.join(HERE, "sent.json")      # setups already sent
LATEST_FILE = os.path.join(HERE, "latest.json")  # last full scan (for the website)
BACKTEST_FILE = os.path.join(HERE, "backtest.json")
REFINE_FILE = os.path.join(HERE, "refine.json")
CONTEST_FILE = os.path.join(HERE, "contest.json")

MIN_SCORE = 7          # STRICT: only setups scoring 7/8 or more
REQUIRE_SWEEP = True   # STRICT: the 1H liquidity sweep must have happened
EVERY_MINUTES = 15     # how often to scan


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
        f"Entry  {s['entry']}  (limit order)",
        f"Stop   {s['stop']}",
        f"Target {s['target']}   (RR {s['rr']} after est. costs)",
    ]
    if s.get("break_even_win_rate") is not None:
        lines.append(f"Break-even win rate {s['break_even_win_rate']:.0%}")
    lines += [
        f"Why: {s.get('why', '')}",
        f"Price now {r['price']} · data {r['as_of']}",
    ]
    if r.get("note"):
        lines.append(f"Note: {r['note']}")
    lines.append("Check the zone on your chart before you enter.")
    return "\n".join(lines)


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


def allowed_strategies(bt, j, ct=None):
    """Which strategies may send Telegram alerts, and why (plain words).
    A contest winner that passed all six checks replaces everything else, until the
    day-one rule (journal.killed) stops it."""
    if valid_contest(ct):
        if not journal.killed(j, "c", contest_field(ct)):
            return ["contest"], (f"contest winner {ct['chosen']} passed all six checks on "
                                 f"2021-2024 data it was never tuned on")
        return [], (f"contest winner {ct['chosen']} stopped by the day-one rule (live average "
                    f"below 0 after {journal.KILL_AFTER} alerts)")
    if bt is None:
        allowed, why = ["A_strict"], "no backtest yet, so strict Strategy A alerts are sent as before"
    else:
        allowed = list(bt.get("alerts_from", []))
        why = ("backtest: beat both baselines after costs" if allowed else
               "backtest: no strategy beat the dumb baselines after costs, so alerts are "
               "paused while both strategies keep being paper-tracked")
    for name, strat in (("A_strict", "A"), ("B", "B")):
        if name in allowed and journal.killed(j, strat):
            allowed.remove(name)
            why += f"; {name} stopped by the day-one rule (live average below 0 after {journal.KILL_AFTER} alerts)"
    return allowed, why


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


def contest_live(frames_by_sym, ct, now, first_seen):
    """Live setups for the contest winner, built exactly like the backtest: closed
    candles only, its strategy's signals, its exit, and its session rule applied to
    the FIRST time each zone signalled (first_seen is updated in place).
    Returns [(symbol, setup)]."""
    strat, exit_, session = ct["chosen"].split("/")
    out = []
    for sym, (d1, h1, m15) in frames_by_sym.items():
        try:
            m15c, h1c = m15.iloc[:-1], h1.iloc[:-1]        # drop the candle still forming
            if len(m15c) < 100 or len(h1c) < 100:
                continue
            if strat == "A":
                raw = [x for x in scanner.analyze(sym, d1, h1c, m15c)["setups"] if contest.is_strict_a(x)]
            elif strat == "B":
                raw = jaybe.analyze(sym, h1c, m15c)["setups"]
            else:
                raw = seiden.analyze(sym, d1, h1c, m15c)["setups"]
            if not raw:
                continue
            ctx = contest.exit_context(h1c, float(m15c["Close"].iloc[-1]))
            for x in raw:
                key = f"{strat}|{sym}|{x['direction']}|{x['zone_formed']}"
                first = first_seen.setdefault(key, now.isoformat())
                if not contest.in_session(first, session):
                    continue
                e = contest.apply_exit(dict(x, symbol=sym), exit_, ctx)
                if e:
                    e["version"] = ct["chosen"]
                    e["rr"] = round(costs.rr_after_costs(sym, e["entry"], e["stop"], e["target"]), 2)
                    out.append((sym, e))
        except Exception as err:                # one market must not stop the scan
            print(f"contest_live {sym}: skipped ({err})")
    return out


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

    # Paper-track everything both strategies found (nobody trades these)
    j = journal.load()
    for r in results:
        for s in r.get("setups", []):
            journal.add(j, r["symbol"], s, now, strict_enough(s), alerted=False)
    for rb in b_results:
        for s in rb.get("setups", []):
            journal.add(j, rb["symbol"], s, now, True, alerted=False)
    journal.update(j, m15_by_sym)

    bt = load_backtest()
    ct = load_contest()
    allowed, why = allowed_strategies(bt, j, ct)
    first_seen = j.setdefault("contest_first_seen", {})
    cutoff = (now - pd.Timedelta(days=3)).isoformat()
    for k in [k for k, v in first_seen.items() if v < cutoff]:
        del first_seen[k]
    sent = load_sent()
    picks = []
    contest_signals = []
    if "A_strict" in allowed:
        picks += [(k, t, r_s) for k, t, r_s in new_signals(results, sent, with_setup=True)]
    if "contest" in allowed:
        price_of = {r["symbol"]: r for r in results if "error" not in r}
        for sym, s in contest_live(frames_by_sym, ct, now, first_seen):
            s = dict(s, strategy_label=s["strategy"])
            journal.add(j, sym, dict(s, strategy="c"), now, True, alerted=False)
            contest_signals.append(dict(s, symbol=sym))
            k = f"contest|{s['version']}|{sym}|{s['direction']}|{s['entry']}"
            if k not in sent and sym in price_of:
                picks.append((k, format_signal(price_of[sym], s), (sym, s)))
    if "B" in allowed:
        for rb in b_results:
            for s in rb.get("setups", []):
                k = setup_key(rb["symbol"], s)
                if k not in sent:
                    picks.append((k, format_signal(rb, s), (rb["symbol"], s)))

    if j.get("gate") != allowed and (j.get("gate") is not None or bt is not None):
        names = ", ".join("Contest winner " + ct["chosen"] if a == "contest" else STRATEGY_NAMES[a[0]]
                          for a in allowed) or "none"
        send(f"ℹ️ Prop Scout alert settings changed.\nAlerts now come from: {names}.\nWhy: {why}.")
    j["gate"], j["gate_why"] = allowed, why

    delivered = 0
    for key, text, (sym, s) in picks:
        if send(text):                    # only remember setups that really arrived
            sent[key] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            journal.mark_alerted(j, sym, dict(s, strategy="c") if s.get("version") else s)
            delivered += 1
    journal.save(j)
    with open(SENT_FILE, "w") as f:
        json.dump(sent, f, indent=1)
    with open(LATEST_FILE, "w") as f:
        json.dump({"scanned_at": now.isoformat(timespec="seconds"),
                   "results": results, "jaybe": b_results,
                   "alerts_from": allowed, "alerts_why": why,
                   "costs_are_estimates": costs.COSTS_ARE_ESTIMATES,
                   "track_record": journal.summary(j),
                   "backtest": backtest_brief(bt),
                   "refine": refine_brief(),
                   "contest": contest_brief(ct),
                   "contest_signals": contest_signals}, f, indent=1, default=str)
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
