"""
test_guard.py - the prop rules must never be wrong. Run: python test_guard.py
Example account: $10,000, 3% daily (=$300), 6% static max drawdown (floor $9,400).
"""
import guard

TODAY = "2026-12-18"


def acct(day_start, now, size=10000, updated=TODAY):
    return {"account_size": size, "day_start_balance": day_start,
            "current_balance": now, "updated": updated}


def test_fresh_day_room():
    r = guard.check(acct(10000, 10000), today=TODAY)
    assert r["daily_floor"] == 9700 and r["overall_floor"] == 9400
    assert r["biggest_loss_allowed_now"] == 300 and r["closest_limit"] == "daily loss limit"


def test_overall_floor_takes_over_when_account_is_down():
    # down to $9,500: daily room $300 (floor 9,200) but overall room only $100
    r = guard.check(acct(9500, 9500), today=TODAY)
    assert r["biggest_loss_allowed_now"] == 100 and r["closest_limit"] == "max drawdown"


def test_trade_that_breaks_the_daily_limit_is_blocked():
    # already lost $200 today, so $100 left; a 1% trade risks $100 -> BLOCK
    r = guard.check(acct(10000, 9800), risk_pct=1.0, today=TODAY)
    assert r["status"] == "BLOCK", r


def test_big_share_of_room_warns_small_is_ok():
    assert guard.check(acct(10000, 10000), risk_pct=2.0, today=TODAY)["status"] == "WARN"
    assert guard.check(acct(10000, 10000), risk_pct=0.5, today=TODAY)["status"] == "OK"


def test_limit_already_hit_means_stop():
    r = guard.check(acct(10000, 9690), risk_pct=0.25, today=TODAY)
    assert r["status"] == "STOP", r


def test_old_balances_are_flagged_and_missing_setup_is_an_error():
    assert "warning" in guard.check(acct(10000, 10000, updated="2026-12-17"), today=TODAY)
    assert "error" in guard.check(None)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All guard tests passed.")
