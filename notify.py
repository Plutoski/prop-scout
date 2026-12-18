"""
notify.py - sends your setups to Telegram.

    python notify.py test     send one test message (check the bot works)
    python notify.py once     scan all markets once and send any NEW setups
    python notify.py          keep running: scan every 15 minutes, send NEW setups

Signals come straight from scanner.py (no AI in between), so every number is
the scanner's number. It only messages YOUR chat ID, and never sends the same
setup twice. It finds and reports: you decide and place every trade.
"""
import json, os, ssl, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

import certifi
import scanner

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
HERE = os.path.dirname(os.path.abspath(__file__))
SENT_FILE = os.path.join(HERE, "sent.json")      # setups already sent
LATEST_FILE = os.path.join(HERE, "latest.json")  # last full scan (for the website)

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
    """Same market + direction + entry = same setup (so it is only sent once)."""
    return f"{sym}|{s['direction']}|{s['entry']}"


def format_signal(r, s):
    lines = [
        f"{'🔴 SELL' if s['direction'] == 'SELL' else '🟢 BUY'} {r['symbol']}  ·  score {s['score']}/8",
        f"Entry  {s['entry']}",
        f"Stop   {s['stop']}",
        f"Target {s['target']}   (RR {s['rr']})",
        f"Why: {s['why']}",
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


def new_signals(results, sent, min_score=MIN_SCORE):
    """Pick the setups worth sending: strict enough and not sent before."""
    out = []
    for r in results:
        if "error" in r:
            continue                      # stale/no data: never send a guess
        for s in r["setups"]:
            key = setup_key(r["symbol"], s)
            if strict_enough(s, min_score) and key not in sent:
                out.append((key, format_signal(r, s)))
    return out


def scan_once():
    results = []
    for sym in scanner.MARKETS:
        try:
            r = scanner.scan(sym)
        except Exception as e:            # one bad market must not stop the rest
            r = {"error": f"{sym}: scan failed ({e})"}
        r.setdefault("symbol", sym)
        results.append(r)
    with open(LATEST_FILE, "w") as f:
        json.dump({"scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "results": results}, f, indent=1, default=str)
    sent = load_sent()
    picks = new_signals(results, sent)
    delivered = 0
    for key, text in picks:
        if send(text):                    # only remember setups that really arrived
            sent[key] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            delivered += 1
    with open(SENT_FILE, "w") as f:
        json.dump(sent, f, indent=1)
    stamp = datetime.now().strftime("%H:%M")
    errors = [r["error"] for r in results if "error" in r]
    print(f"[{stamp}] scanned {len(results)} markets, sent {delivered} new signal(s)"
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
