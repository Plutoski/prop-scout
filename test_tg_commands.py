"""test_tg_commands.py - agent-room commands. Run: python test_tg_commands.py"""
import notify
import tg_commands as tg

LATEST = {"scanned_at": "2026-12-18T15:00:00", "alerts_from": [], "alerts_why": "nothing passed",
          "results": [{"symbol": "EURUSD", "price": 1.07, "as_of": "x", "daily_trend": "down", "1h_sweep": None,
                       "setups": [], "zones_dropped": "1 too far from price"},
                      {"symbol": "GBPUSD", "error": "GBPUSD: STALE DATA"}],
          "jaybe": [{"symbol": "EURUSD", "step": 5, "reason": "waiting for price", "setups": []}],
          "edge_signals": []}
J = {"entries": [{"strategy": "A", "symbol": "EURUSD", "direction": "BUY", "entry": 1.1, "stop": 1.099,
                  "status": "loss", "r_swift": -1.1, "r_twin": 0.4, "closed_at": "2026-12-18"},
                 {"strategy": "A", "symbol": "BTCUSD", "direction": "SELL", "entry": 1, "stop": 2,
                  "status": "pending", "r_swift": None, "r_twin": None}]}


def test_status_and_help():
    out = tg.answer("/status", LATEST, J)
    assert "Markets live: 1 of 2" in out and "alerts off" in out and "not financial advice" in out
    assert tg.answer("/help", LATEST, J).startswith("Prop Scout agent room")
    assert tg.answer("hello", LATEST, J) is None


def test_ask_explains_market():
    out = tg.answer("/ask eurusd", LATEST, J)
    assert "EURUSD" in out and "1 too far from price" in out and "step 5 of 8" in out
    assert "STALE" in tg.answer("/ask GBPUSD", LATEST, J)
    assert "don't scan" in tg.answer("/ask TSLA", LATEST, J)


def test_open_closed_performance():
    assert "BTCUSD" in tg.answer("/open", LATEST, J)
    assert "-1.10R" in tg.answer("/closed", LATEST, J) and "+0.40R" in tg.answer("/closed", LATEST, J)
    perf = tg.answer("/performance", LATEST, J)
    assert "1 trades" in perf and "random twins avg +0.40R" in perf


def test_only_owner_chat_is_answered():
    sent = []
    real = tg.fetch_updates
    tg.fetch_updates = lambda token, offset: [
        {"update_id": 5, "message": {"chat": {"id": 999}, "text": "/status"}},
        {"update_id": 6, "message": {"chat": {"id": 123}, "text": "/status"}}]
    try:
        j = {}
        n = tg.handle("tok", "123", LATEST, j, lambda t: sent.append(t) or True)
    finally:
        tg.fetch_updates = real
    assert n == 1 and len(sent) == 1 and j["tg_offset"] == 7


def test_swift_levels():
    s = notify.swift_levels({"direction": "SELL", "entry": 1.2810, "stop": 1.2820, "target": 1.2700,
                             "zone_far": 1.2817})
    assert abs(s["tp1"] - 1.2800) < 1e-9 and s["entry_zone"] == [1.2810, 1.2817] and s["time_limit_hours"] == 48
    text = notify.format_signal({"symbol": "GBPUSD", "price": 1.28, "as_of": "x"},
                                dict(s, strategy="A", score=7, rr=10.0, why="test"))
    assert "Entry zone 1.281 - 1.2817" in text and "TP1" in text and "48h" in text and "not financial advice" in text


def test_menu_matches_the_commands():
    import tg_commands as t
    assert len(t.MENU) <= 100 and all(c.islower() and len(d) <= 256 for c, d in t.MENU)
    for c, _ in t.MENU:
        assert not (t.answer("/" + c, {"ledger": [], "results": []}, {"entries": []}) or "").startswith("Unknown"), c


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
