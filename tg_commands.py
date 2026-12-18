"""
tg_commands.py - the "agent room" commands you can send the Telegram bot.

Normally answered instantly by the Vercel webhook (docs/api/telegram.js). This 15-minute
poll is the fallback: it only runs when no webhook is set (Telegram answers 409 otherwise).
Only messages from YOUR chat ID are answered; everything else is ignored.
Answers come straight from the scanner's numbers (no AI writing the numbers).

  /status        alert route, last scan, markets live
  /ask EURUSD    what each strategy sees on that market right now, and why
  /open          paper trades waiting or open
  /closed        the last 10 finished paper trades
  /performance   results per strategy vs their random twins
  /help          this list
"""
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

import certifi

import edge_live
import scanner

HELP = ("Prop Scout agent room (paper only, replies within 15 min):\n"
        "/status - alert route and last scan\n/ask EURUSD - what the scanner sees on a market\n"
        "/open - paper trades waiting or open\n/closed - last 10 finished paper trades\n"
        "/performance - results vs random twins\n/help - this list")
NAMES = {"A": "Strategy A (Varis)", "B": "Strategy B (Jaybe FX)", "c": "Contest winner"}


def fetch_updates(token, offset):
    q = urllib.parse.urlencode({"offset": offset, "timeout": 0, "allowed_updates": json.dumps(["message"])})
    ctx = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates?{q}", timeout=20, context=ctx) as r:
        data = json.load(r)
    return data.get("result", []) if data.get("ok") else []


def _fmt_r(x):
    return "–" if x is None else f"{x:+.2f}R"


def _perf_line(label, rs, twins):
    rs = [x for x in rs if x is not None]
    tw = [x for x in twins if x is not None]
    if not rs:
        return f"{label}: no finished trades yet"
    win = sum(1 for x in rs if x > 0) / len(rs)
    line = f"{label}: {len(rs)} trades, {win:.0%} wins, avg {_fmt_r(sum(rs) / len(rs))}, total {_fmt_r(sum(rs))}"
    if tw:
        line += f" | random twins avg {_fmt_r(sum(tw) / len(tw))}"
    return line


def answer(text, latest, j):
    """Reply text for one command (None = not a command we know)."""
    parts = (text or "").strip().split()
    if not parts or not parts[0].startswith("/"):
        return None
    cmd = parts[0].split("@")[0].lower()
    if cmd in ("/help", "/start"):
        return HELP
    if cmd == "/status":
        res = latest.get("results", [])
        live = sum(1 for r in res if "error" not in r)
        route = ", ".join(latest.get("alerts_from") or []) or "none (alerts off)"
        when = str(latest.get("scanned_at", "?")).replace("T", " ")[:16]
        return (f"Last scan: {when} UTC\nMarkets live: {live} of {len(res)}\n"
                f"Telegram alerts from: {route}\nWhy: {latest.get('alerts_why', '')}\n\n{edge_live.NOTICE}")
    if cmd == "/ask":
        if len(parts) < 2:
            return "Send /ask and a market, e.g. /ask EURUSD"
        sym = scanner.normalize(parts[1]) if hasattr(scanner, "normalize") else parts[1].upper()
        r = next((x for x in latest.get("results", []) if x.get("symbol") == sym), None)
        if r is None:
            return f"I don't scan {parts[1]}. Markets: {', '.join(scanner.MARKETS)}"
        if "error" in r:
            return f"{sym}: {r['error']}"
        lines = [f"{sym} at {r.get('price')} (data {r.get('as_of')})",
                 f"Daily trend: {r.get('daily_trend')}; 1H sweep: {r.get('1h_sweep') or 'none'}"]
        if r.get("setups"):
            for s in r["setups"][:3]:
                lines.append(f"A: {s['direction']} entry {s['entry']} stop {s['stop']} TP1 {s.get('tp1')} "
                             f"TP2 {s['target']} (score {s.get('score')}/8). Why: {s.get('why', '')}")
        else:
            lines.append(f"A: no setup. {r.get('zones_dropped') or 'Nothing passes the rules right now.'}")
        b = next((x for x in latest.get("jaybe", []) if x.get("symbol") == sym), {})
        if b.get("setups"):
            s = b["setups"][0]
            lines.append(f"B: {s['direction']} entry {s['entry']} stop {s['stop']} TP2 {s['target']}")
        elif b:
            lines.append(f"B: step {b.get('step')} of 8. {b.get('reason', '')}")
        edge = [s for s in latest.get("edge_signals", []) if s.get("symbol") == sym]
        for s in edge:
            lines.append(f"Edge {s['version']}: {s['direction']} about {s['entry']}, stop {s['stop']}, "
                         f"win chance {s['win_chance']:.0%} ({s['win_low']:.0%}-{s['win_high']:.0%}, {s['chance_n']} past trades)")
        lines.append("A and B are tracked only (they have not passed the tests). " + edge_live.NOTICE)
        return "\n".join(lines)
    if cmd == "/open":
        es = [e for e in j.get("entries", []) if e.get("status") in ("pending", "open")]
        es += [x for x in j.get("edge_trades", []) if x.get("r") is None]
        if not es:
            return "No paper trades waiting or open."
        out = [f"{len(es)} paper trades waiting or open:"]
        for e in es[-15:]:
            if "version" in e:
                out.append(f"Edge {e['version']} {e['direction']} {e['symbol']} since {e['signal_time'][:16]}")
            else:
                out.append(f"{NAMES.get(e['strategy'], e['strategy'])} {e['direction']} {e['symbol']} "
                           f"entry {e['entry']} stop {e['stop']} ({e['status']})")
        return "\n".join(out)
    if cmd == "/closed":
        es = [e for e in j.get("entries", []) if e.get("r_swift") is not None]
        es = sorted(es, key=lambda e: str(e.get("closed_at") or e.get("created")))[-10:]
        if not es:
            return "No finished paper trades yet."
        return "Last finished paper trades (TP1/TP2/48h rules, after est. costs):\n" + "\n".join(
            f"{NAMES.get(e['strategy'], e['strategy'])} {e['direction']} {e['symbol']}: {_fmt_r(e['r_swift'])} "
            f"(random twin {_fmt_r(e.get('r_twin'))})" for e in es)
    if cmd == "/performance":
        lines = ["Paper results since tracking began (after est. costs):"]
        for k, label in NAMES.items():
            es = [e for e in j.get("entries", []) if e.get("strategy") == k]
            if es:
                lines.append(_perf_line(label, [e.get("r_swift") for e in es], [e.get("r_twin") for e in es]))
        et = [x["r"] for x in j.get("edge_trades", []) if x.get("r") is not None]
        if et:
            lines.append(_perf_line("Edge Search", et, []))
        lines.append("Full ledger: https://prop-scout-docs.vercel.app/ledger/")
        return "\n".join(lines)
    return "Unknown command. " + HELP


def handle(token, chat_id, latest, j, send):
    """Answer new commands from the owner's chat. Returns how many were answered."""
    if not token or not chat_id:
        return 0
    try:
        updates = fetch_updates(token, int(j.get("tg_offset", 0)))
    except urllib.error.HTTPError as err:
        if err.code == 409:                      # webhook active: Vercel answers instantly instead
            return 0
        print(f"telegram commands skipped ({err})")
        return 0
    except Exception as err:                     # never let commands break the scan
        print(f"telegram commands skipped ({err})")
        return 0
    answered = 0
    for u in updates:
        j["tg_offset"] = int(u["update_id"]) + 1
        msg = u.get("message") or {}
        if str((msg.get("chat") or {}).get("id")) != str(chat_id):
            continue                             # only your chat
        try:
            reply = answer(msg.get("text", ""), latest, j)
        except Exception as err:
            reply = f"Sorry, that command failed ({err})."
        if reply and send(reply):
            answered += 1
    return answered
