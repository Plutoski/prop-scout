"""
test_notify.py - checks the Telegram signals without sending anything.
Run: python test_notify.py
"""
import notify

GBP = {"symbol": "GBPUSD", "price": 1.27923, "as_of": "2026-12-18 00:00", "note": "",
       "setups": [{"direction": "SELL", "entry": 1.28112, "stop": 1.28173, "target": 1.27288,
                   "rr": 13.62, "score": 8, "why": "daily trend down; 1H liquidity swept",
                   "score_parts": {"trend": 2, "sweep": 2, "zone": 3, "rr": 1}},
                  {"direction": "SELL", "entry": 1.28556, "stop": 1.28583, "target": 1.27288,
                   "rr": 46.11, "score": 5, "why": "weak",
                   "score_parts": {"trend": 2, "sweep": 0, "zone": 2, "rr": 1}}]}


def test_message_has_the_scanner_numbers():
    text = notify.format_signal(GBP, GBP["setups"][0])
    for part in ("SELL GBPUSD", "8/8", "1.28112", "1.28173", "1.27288", "13.62"):
        assert part in text, part


def test_only_new_and_high_enough_setups_are_sent():
    picks = notify.new_signals([GBP], sent={})
    assert len(picks) == 1, "score 5 setup should not be sent (minimum is 7)"
    key = picks[0][0]
    assert notify.new_signals([GBP], sent={key: "earlier"}) == [], "same setup sent twice"


def test_stale_market_is_never_sent():
    stale = {"symbol": "ETHUSD", "error": "ETHUSD: STALE DATA ..."}
    assert notify.new_signals([stale], sent={}) == []


def test_strict_mode_needs_seven_and_a_sweep():
    # Your rule, 18 Dec: only high-quality trades. 7/8 without a 1H sweep is NOT sent.
    no_sweep = {"score": 7, "score_parts": {"trend": 2, "sweep": 0, "zone": 3, "rr": 1}}
    six = {"score": 6, "score_parts": {"trend": 2, "sweep": 2, "zone": 1, "rr": 1}}
    good = {"score": 7, "score_parts": {"trend": 2, "sweep": 2, "zone": 2, "rr": 1}}
    assert not notify.strict_enough(no_sweep) and not notify.strict_enough(six)
    assert notify.strict_enough(good)


def test_alerts_follow_the_backtest():
    import journal
    j = {"entries": []}
    assert notify.allowed_strategies(None, j)[0] == ["A_strict"]        # before any backtest
    assert notify.allowed_strategies({"alerts_from": []}, j)[0] == []   # nobody beat baselines
    assert notify.allowed_strategies({"alerts_from": ["B"]}, j)[0] == ["B"]


def test_day_one_kill_switch():
    import journal
    losers = [{"strategy": "B", "symbol": "EURUSD", "direction": "BUY", "entry": i,
               "stop": 0, "alerted": True, "r_hold": -1.1} for i in range(journal.KILL_AFTER)]
    j = {"entries": losers}
    assert journal.killed(j, "B")
    assert notify.allowed_strategies({"alerts_from": ["B"]}, j)[0] == []
    j["entries"] = losers[:-1]
    assert not journal.killed(j, "B"), "needs the full sample before judging"


def test_strategy_b_has_its_own_key_and_label():
    s = dict(GBP["setups"][0], strategy="B")
    assert notify.setup_key("GBPUSD", s).startswith("B|")
    assert notify.setup_key("GBPUSD", GBP["setups"][0]) == "GBPUSD|SELL|1.28112"
    assert "Jaybe" in notify.format_signal(GBP, s)


def test_journal_writes_each_setup_once():
    import journal
    j = {"entries": []}
    s = dict(GBP["setups"][0], strategy="A")
    assert journal.add(j, "GBPUSD", s, "2026-12-18T00:00:00+00:00", True, False)
    assert not journal.add(j, "GBPUSD", s, "2026-12-18T00:15:00+00:00", True, False)
    assert len(j["entries"]) == 1


def test_journal_scores_a_finished_trade():
    import journal, pandas as pd
    t0 = pd.Timestamp("2026-12-01 00:00", tz="UTC")
    m15 = pd.DataFrame([[1.1005, 1.1006, 1.0999, 1.1002], [1.1002, 1.1021, 1.1001, 1.1019]],
                       columns=["Open", "High", "Low", "Close"],
                       index=[t0, t0 + pd.Timedelta(minutes=15)])
    j = {"entries": []}
    s = {"strategy": "B", "direction": "BUY", "entry": 1.1, "stop": 1.099, "target": 1.102,
         "rr": 1.8, "score": 8}
    journal.add(j, "EURUSD", s, t0, True, True)
    journal.update(j, {"EURUSD": m15})
    e = j["entries"][0]
    assert e["status"] == "win" and e["r_hold"] > 1.8, e


def test_malformed_or_killed_contest_sends_nothing():
    import journal
    j = {"entries": []}
    for bad in ("x", [], {"passes": True, "chosen": "C/E3"}, {"passes": "yes", "chosen": "C/E3/all"},
                {"passes": True, "chosen": "Z/E9/all"}):
        assert notify.allowed_strategies({"alerts_from": []}, j, bad)[0] == []
    losers = [{"strategy": "c", "symbol": "EURUSD", "direction": "BUY", "entry": i, "stop": 0,
               "alerted": True, "r_hold": -1.1, "r_jaybe": -1.1} for i in range(journal.KILL_AFTER)]
    assert notify.allowed_strategies({"alerts_from": []}, {"entries": losers},
                                     {"passes": True, "chosen": "C/E3/all"})[0] == []


def test_no_contest_keeps_alerts_paused():
    j = {"entries": []}
    assert notify.allowed_strategies({"alerts_from": []}, j, None)[0] == []
    assert notify.allowed_strategies({"alerts_from": []}, j, {"passes": False, "chosen": "C/E3/all"})[0] == []


def test_passed_contest_alerts_chosen_version():
    import pandas as pd, seiden
    j = {"entries": []}
    ct = {"passes": True, "chosen": "C/E3/ldn_ny"}
    assert notify.allowed_strategies({"alerts_from": []}, j, ct)[0] == ["contest"]
    idx = pd.date_range("2026-12-01", periods=200, freq="1h", tz="UTC")
    h1 = pd.DataFrame({"Open": 1.1, "High": 1.1005, "Low": 1.0995, "Close": 1.1}, index=idx)
    frames = {"EURUSD": (h1, h1, h1)}
    fake = {"strategy": "C", "direction": "BUY", "entry": 1.1000, "stop": 1.0989, "target": 1.1040,
            "zone_far": 1.0990, "score": 9, "zone_formed": "x"}
    real = seiden.analyze
    seiden.analyze = lambda *a, **k: {"setups": [fake]}
    try:
        seen = {}
        assert notify.contest_live(frames, ct, pd.Timestamp("2026-12-18 03:00", tz="UTC"), seen) == []
        # first seen out of session: still not sent later (matches the backtest)
        assert notify.contest_live(frames, ct, pd.Timestamp("2026-12-18 10:00", tz="UTC"), seen) == []
        got = notify.contest_live(frames, ct, pd.Timestamp("2026-12-18 10:00", tz="UTC"), {})
    finally:
        seiden.analyze = real
    assert len(got) == 1 and got[0][1]["version"] == "C/E3/ldn_ny"
    s = got[0][1]
    assert s["stop"] < 1.0990 and abs((s["target"] - s["entry"]) - (s["entry"] - s["stop"])) < 1e-9
    assert "Seiden" in notify.format_signal({"symbol": "EURUSD", "price": 1.1, "as_of": "x"}, s)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All notify tests passed.")
