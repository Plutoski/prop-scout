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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All notify tests passed.")
