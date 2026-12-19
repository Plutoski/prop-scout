"""
test_my_journal.py - your trading journal must score you honestly.

Run:  python test_my_journal.py
"""
import json
import os
import tempfile

import pandas as pd

import my_journal as mj
import tg_commands


def entry(sym, r, filled="2026-12-10 10:00+00:00", strict=True, entry_px=1.0):
    return {"strategy": "A", "symbol": sym, "direction": "BUY", "entry": entry_px, "stop": 0.9,
            "strict": strict, "filled_at": filled, "r_swift": r}


def test_ids_are_short_and_stable():
    e = entry("EURUSD", None)
    assert mj.setup_id(e) == mj.setup_id(dict(e)) and len(mj.setup_id(e)) == 6
    assert mj.setup_id(e) != mj.setup_id(entry("GBPUSD", None))


def test_bad_marks_are_refused():
    for args in (("buy", "abcdef"), ("took", "xyz"), ("took", "ABCDEFG"), ("result", "abcdef", "lots"),
                 ("result", "abcdef", "999")):
        try:
            mj.clean(*args)
        except ValueError:
            continue
        raise AssertionError(f"accepted {args}")
    assert mj.clean("result", "abcdef", "-1R")["r"] == -1.0
    assert len(mj.clean("took", "abcdef", "x" * 500)["reason"]) == mj.MAX_REASON


def test_future_time_is_not_allowed():
    m = mj.clean("took", "abcdef", "", "2099-01-01T00:00:00Z")
    assert pd.Timestamp(m["at"]) <= pd.Timestamp.now(tz="UTC")


def test_late_marks_do_not_count():
    # Hindsight: marking after the entry filled must not improve your score.
    win, loss = entry("EURUSD", 2.0), entry("GBPUSD", -1.0)
    marks = [mj.clean("took", mj.setup_id(win), "after it ran", "2026-12-10 12:00+00:00"),
             mj.clean("took", mj.setup_id(loss), "before", "2026-12-10 09:00+00:00")]
    s = mj.summary([win, loss], marks)
    assert s["took"]["n"] == 1 and s["took"]["avg_r"] == -1.0, s["took"]
    assert s["late_marks"] == 1


def test_latest_decision_wins_and_compares_with_skips():
    es = [entry("EURUSD", 1.5), entry("GBPUSD", -1.0), entry("AUDUSD", -1.0)]
    ids = [mj.setup_id(e) for e in es]
    marks = [mj.clean("skip", ids[0], "", "2026-12-10 08:00+00:00"),
             mj.clean("took", ids[0], "changed my mind", "2026-12-10 09:00+00:00"),
             mj.clean("skip", ids[1], "zone tested", "2026-12-10 08:30+00:00"),
             mj.clean("result", ids[0], "1.2", "2026-12-11 09:00+00:00")]
    s = mj.summary(es, marks)
    assert s["took"] == {"n": 1, "win_rate": 1.0, "avg_r": 1.5, "total_r": 1.5}
    assert s["skipped"]["avg_r"] == -1.0
    assert s["all_strict_setups"]["n"] == 3
    assert s["your_actual_results"]["avg_r"] == 1.2
    assert s["verdict"].startswith("too early")
    assert s["recent"][0]["reason"] == "changed my mind"


def test_verdict_needs_enough_picks_and_a_clear_gap():
    took = [entry(f"T{i}", 1.0 if i % 3 else -1.0, entry_px=1 + i) for i in range(40)]
    skip = [entry(f"S{i}", -1.0 if i % 3 else 0.5, entry_px=100 + i) for i in range(40)]
    marks = [mj.clean("took", mj.setup_id(e), "", "2026-12-10 09:00+00:00") for e in took]
    marks += [mj.clean("skip", mj.setup_id(e), "", "2026-12-10 09:00+00:00") for e in skip]
    s = mj.summary(took + skip, marks)
    assert s["verdict"].startswith("your picks clearly beat"), s
    s2 = mj.summary(took[:10] + skip, marks)
    assert s2["verdict"].startswith("too early")


def test_marks_are_separate_files_and_bad_files_are_ignored():
    with tempfile.TemporaryDirectory() as d:
        m = mj.clean("took", "abcdef", "a", "2026-12-10 09:00+00:00")
        p1, p2 = mj.write(m, d), mj.write(m, d)
        assert p1 != p2                                    # same second: still two files
        with open(os.path.join(d, "zz-broken.json"), "w") as f:
            f.write("{not json")
        assert len(mj.load_marks(d)) == 2


def test_telegram_took_checks_the_id_and_saves():
    e = entry("EURUSD", None, filled=None)
    sid = mj.setup_id(e)
    latest = {"ledger": [dict(e, id=sid)]}
    saved = []
    reply = tg_commands.journal_reply("/took", ["/took", sid, "clean", "sweep"], latest, saved.append)
    assert reply.startswith("Saved: took BUY EURUSD") and saved[0]["reason"] == "clean sweep"
    assert "can't find" in tg_commands.journal_reply("/skip", ["/skip", "000000"], latest, saved.append)
    late = dict(e, id=sid, filled_at="2026-12-10 10:00+00:00")
    assert "LATE" in tg_commands.journal_reply("/took", ["/took", sid], {"ledger": [late]}, saved.append)
    assert len(saved) == 2
    assert "none finished" in tg_commands.mine_text(mj.summary([e], []))


def test_dispatch_payload_is_saved_safely():
    with tempfile.TemporaryDirectory() as d:
        ev = os.path.join(d, "event.json")
        with open(ev, "w") as f:
            json.dump({"client_payload": {"action": "skip", "id": "abcdef",
                                          "text": "$(rm -rf /) `x`", "at": "2026-12-10T09:00:00Z"}}, f)
        mj._dispatch_save(ev, os.path.join(d, "marks"))
        [m] = mj.load_marks(os.path.join(d, "marks"))
        assert m["reason"] == "$(rm -rf /) `x`"           # stored as plain text, never run


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All my_journal tests passed.")
