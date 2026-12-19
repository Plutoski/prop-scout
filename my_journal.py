"""
my_journal.py - YOUR trading journal: which setups you took or skipped, and whether your
choices beat the scanner's setups.

Why: the coded Varis rules lost money over 2 years (backtest.json, contest.json). You trade by
eye, so you may filter setups in ways the code can't. This measures that, honestly.

How it works
  * Every setup the scanner writes down gets a short ID (6 letters/digits), e.g. "a3f9c1".
  * Strict setups are sent to your Telegram as JOURNAL setups (not proven signals).
  * You reply:  /took a3f9c1 clean sweep at London open
                /skip a3f9c1 zone already tested
                /result a3f9c1 1.5       (optional: what you really made, in R)
                /mine                    (your picks vs the ones you skipped)
  * Each reply is saved as its own small file in marks/ on the data branch, so two saves can
    never overwrite each other. The latest took/skip for an ID wins (you can change your mind
    until the entry fills).

Honesty rules (so the result can be trusted)
  * A took/skip only counts if you sent it BEFORE the entry filled. Marks sent after the fill
    are kept but shown as "late": with hindsight anyone picks winners.
  * Every pick is scored by the same rules as the paper track record (outcomes.py "swift":
    TP1 at 1:1, then break-even, TP2 at target, closed after 48h, after estimated costs), so
    your picks and your skips are compared like for like.
  * No verdict before MIN_PICKS counted picks. After that, "edge" needs your picks to beat the
    setups you skipped by a clear margin (Welch t >= 2), not just a lucky streak.

    python my_journal.py save      (GitHub workflow) save one mark from the dispatch payload
"""
import glob
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
MARKS_DIR = os.path.join(HERE, "marks")
MIN_PICKS = 30
ACTIONS = ("took", "skip", "result")
ID_RE = re.compile(r"^[0-9a-f]{6}$")
MAX_REASON = 200


def setup_id(e):
    """Short, stable ID for a journal entry (same key journal.py uses)."""
    k = f"{e['strategy']}|{e['symbol']}|{e['direction']}|{e['entry']}|{e['stop']}"
    return hashlib.sha1(k.encode()).hexdigest()[:6]


def clean(action, sid, text="", at=None):
    """Validate one mark. Returns a dict, or raises ValueError with a plain reason."""
    action = str(action or "").lower().lstrip("/")
    if action not in ACTIONS:
        raise ValueError(f"unknown action '{action}'")
    sid = str(sid or "").lower().strip()
    if not ID_RE.match(sid):
        raise ValueError("the ID should be 6 letters/digits, like a3f9c1")
    at = pd.Timestamp(at) if at else pd.Timestamp.now(tz="UTC")
    at = at.tz_localize("UTC") if at.tzinfo is None else at.tz_convert("UTC")
    at = min(at, pd.Timestamp.now(tz="UTC"))          # never a time in the future
    mark ={"id": sid, "action": action, "at": at.isoformat(timespec="seconds")}
    text = " ".join(str(text or "").split())[:MAX_REASON]
    if action == "result":
        try:
            r = float(text.split()[0].replace("R", "").replace("r", ""))
        except (ValueError, IndexError):
            raise ValueError("send the result in R, e.g. /result a3f9c1 1.5 or /result a3f9c1 -1")
        if not -20 <= r <= 50 or math.isnan(r):
            raise ValueError("that result looks wrong (expected between -20R and 50R)")
        mark["r"] = round(r, 2)
    else:
        mark["reason"] = text
    return mark


def write(mark, folder=MARKS_DIR):
    """Save one mark as its own file (never edits another file)."""
    os.makedirs(folder, exist_ok=True)
    stamp = mark["at"].replace(":", "").replace("-", "").replace("+0000", "Z")[:15]
    path = os.path.join(folder, f"{stamp}-{mark['id']}-{mark['action']}.json")
    n = 1
    while os.path.exists(path):
        path = path.replace(".json", f"-{n}.json")
        n += 1
    with open(path, "w") as f:
        json.dump(mark, f)
    return path


def load_marks(folder=MARKS_DIR):
    out = []
    for p in sorted(glob.glob(os.path.join(folder, "*.json"))):
        try:
            with open(p) as f:
                m = json.load(f)
            out.append(clean(m["action"], m["id"], m.get("reason") or m.get("r", ""), m["at"]))
        except Exception:
            continue                      # a broken file must never break the scan
    return sorted(out, key=lambda m: m["at"])


def _stats(rs):
    rs = [x for x in rs if x is not None]
    n = len(rs)
    if not n:
        return {"n": 0}
    mean = sum(rs) / n
    var = sum((x - mean) ** 2 for x in rs) / (n - 1) if n > 1 else 0.0
    return {"n": n, "win_rate": round(sum(1 for x in rs if x > 0) / n, 3),
            "avg_r": round(mean, 3), "total_r": round(sum(rs), 2), "_var": var}


def _welch(a, b):
    if a.get("n", 0) < 2 or b.get("n", 0) < 2:
        return None
    se = math.sqrt(a["_var"] / a["n"] + b["_var"] / b["n"])
    return round((a["avg_r"] - b["avg_r"]) / se, 2) if se > 0 else None


def summary(entries, marks):
    """Your picks vs your skips vs every setup, plus the last marks with reasons."""
    by_id = {setup_id(e): e for e in entries}
    decision, actual, late, unknown, history = {}, {}, [], [], []
    for m in sorted(marks, key=lambda m: pd.Timestamp(m["at"])):
        e = by_id.get(m["id"])
        if e is None:
            unknown.append(m["id"])
            continue
        if m["action"] == "result":
            actual[m["id"]] = m["r"]
            continue
        filled = e.get("filled_at")
        if filled and pd.Timestamp(m["at"]) >= pd.Timestamp(filled):
            late.append(m["id"])
            continue
        decision[m["id"]] = m["action"]
        history.append({"id": m["id"], "action": m["action"], "reason": m.get("reason", ""),
                        "at": m["at"], "symbol": e["symbol"], "direction": e["direction"]})
    late = [i for i in dict.fromkeys(late) if i not in decision]

    def scored(ids):
        return [by_id[i].get("r_swift") for i in ids]

    took = [i for i, a in decision.items() if a == "took"]
    skip = [i for i, a in decision.items() if a == "skip"]
    marked_strat = {by_id[i]["strategy"] for i in decision}
    pool = [e for e in entries if e["strategy"] in (marked_strat or {"A"}) and e.get("strict")]
    t_s, s_s = _stats(scored(took)), _stats(scored(skip))
    all_s = _stats([e.get("r_swift") for e in pool])
    act_s = _stats([actual[i] for i in took if i in actual])
    t_vs_skip = _welch(t_s, s_s)
    n = t_s.get("n", 0)
    if n < MIN_PICKS:
        verdict = f"too early: {n} of {MIN_PICKS} finished picks needed"
    elif t_s["avg_r"] > 0 and t_vs_skip is not None and t_vs_skip >= 2 and t_s["avg_r"] > all_s.get("avg_r", 0):
        verdict = "your picks clearly beat the setups you skipped: evidence your judgement adds an edge"
    elif t_s["avg_r"] > s_s.get("avg_r", t_s["avg_r"]):
        verdict = "your picks are doing better than your skips, but not clearly enough yet to rule out luck"
    else:
        verdict = "your picks are not beating the setups you skipped yet"
    for s in (t_s, s_s, all_s, act_s):
        s.pop("_var", None)
    return {"took": t_s, "skipped": s_s, "all_strict_setups": all_s, "your_actual_results": act_s,
            "took_minus_skipped_t": t_vs_skip, "verdict": verdict, "min_picks": MIN_PICKS,
            "waiting": sum(1 for i in decision if by_id[i].get("r_swift") is None),
            "late_marks": len(late), "unknown_ids": len(set(unknown)),
            "recent": list(reversed(history))[:15]}


def _dispatch_save(event_path, folder):
    """Called by .github/workflows/my-journal.yml with the repository_dispatch event."""
    with open(event_path) as f:
        payload = (json.load(f).get("client_payload") or {})
    mark = clean(payload.get("action"), payload.get("id"), payload.get("text", ""),
                 payload.get("at") or datetime.now(timezone.utc).isoformat())
    print("saved", write(mark, folder))


if __name__ == "__main__":
    if sys.argv[1:2] == ["save"]:
        _dispatch_save(os.environ["GITHUB_EVENT_PATH"], sys.argv[2] if len(sys.argv) > 2 else MARKS_DIR)
