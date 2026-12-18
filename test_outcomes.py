"""test_outcomes.py - the outcome engine must never flatter a strategy.
Run: python test_outcomes.py"""
import pandas as pd
import costs
import outcomes as o

T0 = pd.Timestamp("2026-12-01 00:00", tz="UTC")


def candles(rows):
    idx = [T0 + pd.Timedelta(minutes=15 * i) for i in range(len(rows))]
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


def buy(entry=1.1000, stop=1.0990, target=1.1020, sym="EURUSD"):
    return {"symbol": sym, "direction": "BUY", "entry": entry, "stop": stop,
            "target": target, "created": T0}


C = costs.cost_in_r("EURUSD", 1.1000, 1.0990)   # 1 pip cost on a 10-pip stop = 0.1R


def test_clean_win_pays_rr_minus_cost():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0999, 1.1002],    # fills
                                  [1.1002, 1.1021, 1.1001, 1.1019]]))  # target
    assert r["status"] == "win" and abs(r["r"] - (2.0 - C)) < 1e-9, r


def test_clean_loss_costs_one_r_plus_cost():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0999, 1.1002],
                                  [1.1002, 1.1003, 1.0989, 1.0990]]))
    assert r["status"] == "loss" and abs(r["r"] - (-1.0 - C)) < 1e-9, r


def test_stop_and_target_same_candle_is_a_loss():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0999, 1.1002],
                                  [1.1002, 1.1025, 1.0985, 1.1000]]))
    assert r["status"] == "loss", r


def test_target_on_fill_candle_is_not_a_win():
    r = o.resolve(buy(), candles([[1.1005, 1.1025, 1.0999, 1.1020]]))
    assert r["status"] == "open", r


def test_stop_on_fill_candle_is_a_loss():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0985, 1.0990]]))
    assert r["status"] == "loss", r


def test_target_before_fill_cancels():
    r = o.resolve(buy(), candles([[1.1005, 1.1021, 1.1003, 1.1019]]))
    assert r["status"] == "cancelled" and r["r"] is None, r


def test_unfilled_order_expires():
    rows = [[1.1005, 1.1008, 1.1003, 1.1005]] * (4 * 25)
    assert o.resolve(buy(), candles(rows))["status"] == "expired"


def test_jaybe_partial_then_breakeven():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0999, 1.1002],   # fill
                                  [1.1002, 1.1011, 1.1001, 1.1009],   # +1R: half off, stop to entry
                                  [1.1009, 1.1009, 1.0999, 1.1000]]),  # back to entry
                  management="jaybe")
    assert r["status"] == "half_win" and abs(r["r"] - (0.5 - C)) < 1e-9, r


def test_jaybe_partial_then_target():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0999, 1.1002],
                                  [1.1002, 1.1011, 1.1001, 1.1009],
                                  [1.1009, 1.1021, 1.1005, 1.1020]]),
                  management="jaybe")
    assert r["status"] == "win" and abs(r["r"] - (0.5 + 0.5 * 2.0 - C)) < 1e-9, r


def test_sell_mirror():
    s = {"symbol": "EURUSD", "direction": "SELL", "entry": 1.1000, "stop": 1.1010,
         "target": 1.0980, "created": T0}
    r = o.resolve(s, candles([[1.0995, 1.1001, 1.0994, 1.0998],
                              [1.0998, 1.0999, 1.0979, 1.0981]]))
    assert r["status"] == "win", r


def test_summary_counts_only_closed_trades():
    s = o.summarize([{"status": "win", "r": 1.9}, {"status": "loss", "r": -1.1},
                     {"status": "cancelled", "r": None}])
    assert s["trades"] == 2 and s["win_rate"] == 0.5 and s["signals_not_filled"] == 1, s


def test_break_even_formula():
    # 1:1 with 0.1% cost each side example from the kocer guide: 55%
    p = (0.01 + 0.001) / (0.01 + 0.01)
    assert abs(p - 0.55) < 1e-9
    assert abs(costs.break_even_hit_rate("EURUSD", 1.1, 1.099, 1.102) - (0.0011 / 0.003)) < 1e-9


def test_swift_half_at_tp1_then_breakeven():
    r = o.resolve(buy(), candles([[1.1005, 1.1006, 1.0999, 1.1002],    # fills
                                  [1.1002, 1.1011, 1.1001, 1.1009],    # TP1 (1R)
                                  [1.1009, 1.1010, 1.0999, 1.1000]]), "swift")   # back to entry
    assert r["status"] == "half_win" and abs(r["r"] - (0.5 - C)) < 1e-9, r


def test_swift_closes_after_48_hours():
    rows = [[1.1005, 1.1006, 1.0999, 1.1002]] + [[1.1003, 1.1004, 1.1002, 1.1003]] * 200
    r = o.resolve(buy(), candles(rows), "swift")
    assert r["status"] == "timeout", r
    closed = pd.Timestamp(r["closed_at"]); filled = pd.Timestamp(r["filled_at"])
    assert pd.Timedelta(hours=48) < closed - filled <= pd.Timedelta(hours=48, minutes=15)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("All outcome tests passed.")
