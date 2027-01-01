"""
test_scanner.py - every bug we find becomes a test, so it can never come back.
(Section 06 of the guide: "When it fails, save that exact input as a test first.")

Run:  python test_scanner.py
"""
import pandas as pd
import scanner


def candles(rows, start="2026-12-01", freq="1h"):
    idx = pd.date_range(start, periods=len(rows), freq=freq, tz="UTC")
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


def test_breakout_is_not_a_sweep():
    # Bug found 18 Dec on ETHUSD: a wick above 1407 closed back below,
    # then price broke out to 1463. That must NOT count as a sweep of the high.
    older = [(1400, 1401, 1399, 1400)] * 10
    older[5] = (1400, 1407.68, 1399, 1400)            # swing high at 1407.68
    recent = [(1400, 1401, 1399, 1400)] * 24
    recent[3] = (1400, 1409, 1399, 1405)               # wick above, close below
    h1 = candles(older + recent)
    assert scanner.sweep_1h(h1, price=1463.7) is None, "breakout counted as a sweep"
    # ...but if price is still below the level, it IS a real sweep
    assert scanner.sweep_1h(h1, price=1404)["type"] == "swept_high"


def test_far_zone_is_ignored():
    # Bug found 18 Dec on BTCUSD: a supply zone at 50,697 with price at 45,447
    # was suggested with RR 21. With a ~1,500-point average daily range,
    # 5,250 points away is far too far.
    assert scanner.too_far(50697, price=45447, adr=1500), "far-away zone was suggested"
    # ...while a zone 1,000 points away is still in play
    assert not scanner.too_far(46447, price=45447, adr=1500)


def test_small_bounce_does_not_hide_downtrend():
    # Bug found 18 Dec on ETHUSD: a clear daily downtrend (lower highs, lower lows,
    # -40% in 3 months) was labelled "range" because of a small 3-day bounce,
    # which let a BUY through against the trend.
    closes = []
    for top, bottom in [(2500, 2200), (2350, 1900), (2050, 1600)]:   # lower highs, lower lows
        closes += list(range(bottom + 300, top, 30)) + list(range(top, bottom, -30))
    # final leg: drop to 1300, then a small choppy bounce with a slightly higher low
    closes += [1560, 1500, 1440, 1380, 1300, 1330, 1360, 1340, 1315, 1335, 1355, 1350, 1345, 1352]
    rows = [(c, c + 15, c - 15, c) for c in closes]
    d1 = candles(rows, freq="1D")
    assert scanner.daily_trend(d1) == "down", "downtrend hidden by a small bounce"


def _m15(rows):
    return candles(rows, freq="15min")


def test_big_candle_is_not_part_of_the_base():
    # Bug found 18 Dec on GBPUSD: at 22:45 a 22:00 drop candle was counted as
    # "base" because it was smaller than half the huge move, giving a 39-pip zone.
    rows = [(1.2800, 1.2802, 1.2799, 1.2800 + 0.0001 * (k % 2)) for k in range(25)]  # quiet market
    rows += [(1.2801, 1.2802, 1.2792, 1.2793)]                      # big drop candle
    rows += [(1.2793, 1.2795, 1.2792, 1.2794), (1.2794, 1.2795, 1.2793, 1.2793)]  # real base
    rows += [(1.2793, 1.2793, 1.2772, 1.2773)]                      # huge move down
    rows += [(1.2770, 1.2771, 1.2760, 1.2761)] * 10                 # stays away
    zone, reason = scanner.check_move(_m15(rows), 28)
    assert zone, f"zone should be kept, got: {reason}"
    assert zone["top"] - zone["bottom"] < 0.0005, "big candle was swallowed into the zone"


def test_slow_staircase_is_not_a_strong_move():
    # Bug found 18 Dec on GBPUSD: the 1.28324 zone was followed by a slow
    # step-by-step decline, not a sharp move away. Varis zones start sharp moves.
    rows = [(1.2836, 1.2838, 1.2835, 1.2836 + 0.0001 * (k % 2)) for k in range(25)]
    rows += [(1.2836, 1.2839, 1.2834, 1.2835), (1.2835, 1.2838, 1.2833, 1.2836)]  # base
    rows += [(1.2834, 1.2834, 1.2831, 1.28315)]                                  # small push
    rows += [(1.2832, 1.2832, 1.2830, 1.2831)] * 3                               # stalls
    rows += [(1.2830 - k * 0.0002, 1.2830 - k * 0.0002, 1.2828 - k * 0.0002,
              1.2828 - k * 0.0002) for k in range(10)]                           # slow drift
    zone, reason = scanner.check_move(_m15(rows), 27)
    assert zone is None and "weak move away" in reason, f"staircase was accepted: {reason}"


def test_gap_between_candles_counts_as_a_move():
    # Bug found 18 Dec on GBPUSD (real Yahoo candles, 16 Dec): the 06:45 candle
    # closed at 1.28138 but the 07:00 candle OPENED at 1.27953. Measuring only
    # open-to-close hid a 22-pip drop, so the 1.28112-1.28167 zone was never found.
    rows = [(1.2815 + 0.00025 * ((k + 1) % 2), 1.2818, 1.2813, 1.2815 + 0.00025 * (k % 2))
            for k in range(25)]                       # normal market: 2.5-pip candles
    rows += [(1.28156, 1.28167, 1.28146, 1.28151),    # 06:15  base
             (1.28148, 1.28148, 1.28136, 1.28146),    # 06:30  base
             (1.28146, 1.28148, 1.28112, 1.28138),    # 06:45  base
             (1.27953, 1.28097, 1.27915, 1.27915),    # 07:00  opens 18 pips lower: the drop
             (1.27934, 1.28008, 1.27895, 1.27895),    # 07:15
             (1.27858, 1.27917, 1.27840, 1.27867),    # 07:30
             (1.27835, 1.27858, 1.27778, 1.27813),    # 07:45
             (1.27840, 1.27840, 1.27696, 1.27696)]    # 08:00
    rows += [(1.2775, 1.2790, 1.2760, 1.2775)] * 10   # never back above 1.2801
    zone, reason = scanner.check_move(_m15(rows), 28)
    assert zone, f"the gap drop zone was missed: {reason}"
    assert (zone["bottom"], zone["top"]) == (1.28112, 1.28167), zone


def test_stronger_move_ranks_higher():
    # Your rule, 18 Dec on GBPUSD: the 1.28112 zone (10.8x move, 3 base candles)
    # must outrank the 1.28324 zone (4.3x move, 2 base candles).
    assert scanner.zone_points(10.8) > scanner.zone_points(4.3), "weaker move ranked higher"
    assert scanner.zone_points(2.0) == 1 and scanner.zone_points(3.4) == 2


def test_stale_data_is_refused():
    # Bug found 18 Dec: Yahoo returned ETHUSD candles ending at 21:45 when it was
    # 23:55 UTC, and the scanner treated 1488 as the live price (real: ~1440).
    now = pd.Timestamp("2026-12-17 23:55", tz="UTC")       # a Thursday
    assert scanner.stale_minutes("ETHUSD", "2026-12-17 21:45+00:00", now) == 130
    assert scanner.stale_minutes("ETHUSD", "2026-12-17 23:45+00:00", now) is None
    assert scanner.stale_minutes("GBPUSD", "2026-12-17 21:00+00:00", now) == 175
    # ...but forex data from Friday night is fine on a Saturday (market closed)
    sat = pd.Timestamp("2026-12-19 12:00", tz="UTC")
    assert scanner.stale_minutes("GBPUSD", "2026-12-18 21:45+00:00", sat) is None


def test_no_setup_reason_comes_from_the_scanner():
    # Bug found 18 Dec on XAUUSD: with 3 fresh zones and no setups, the agent
    # invented "no zone was fresh enough". The scanner must state the real reason.
    msg = scanner.describe_dropped(3, {"against the daily trend": 2, "too far from price": 0,
                                       "no 4H target beyond it": 0, "risk/reward below 1:2": 1})
    assert msg == "of the fresh 15m zones: 2 against the daily trend, 1 risk/reward below 1:2", msg
    assert scanner.describe_dropped(0, {}) == "no fresh 15m zones right now"


def test_live_scan_ignores_unfinished_candles():
    # Bug found 19 Dec (lookahead review): Yahoo's last candle is still forming, but the
    # backtest only sees finished candles. Live must match the backtest.
    m15 = candles([[1, 1, 1, 1]] * 4, start="2026-12-17 10:00", freq="15min")
    now = pd.Timestamp("2026-12-17 10:50", tz="UTC")         # the 10:45 candle is forming
    kept = scanner.closed_only(m15, "15m", now)
    assert str(kept.index[-1]) == "2026-12-17 10:30:00+00:00", kept.index[-1]
    assert len(scanner.closed_only(m15, "15m", pd.Timestamp("2026-12-17 11:00", tz="UTC"))) == 4
    # Daily candles in Yahoo's exchange time zone: today's candle is not finished yet
    d1 = pd.DataFrame([[1, 1, 1, 1]] * 2, columns=["Open", "High", "Low", "Close"],
                      index=pd.date_range("2026-12-16", periods=2, freq="1D", tz="Europe/London"))
    assert len(scanner.closed_only(d1, "1d", now)) == 1


def test_every_market_has_costs_and_history_and_locked_tests_stay_put():
    # Added 19 Dec with the extra crypto pairs: a market without a cost would crash the
    # scan; Edge Search and the contest must keep the markets they were tested on.
    import costs, history, contest, edge_data
    for sym in scanner.MARKETS:
        assert sym in costs.COST or sym in costs.PCT_COST, sym
        assert sym in history.BINANCE or sym in history.FXCM or sym in history.DUKAS, sym
    for sym in scanner.EXTRA_CRYPTO:
        assert sym in scanner.CRYPTO and sym not in edge_data.MARKETS, sym
    assert set(contest.EXPECTED_MARKETS) == set(scanner.CORE_MARKETS) - {"XAGUSD"}


def test_binance_backup_when_yahoo_crypto_is_stale():
    import scanner as sc
    now = pd.Timestamp("2027-01-01 00:10", tz="UTC")
    def yahoo(t, period, interval):                       # frozen at 22:00 like 31 Dec
        step = sc.BAR[interval]
        idx = pd.date_range(end=pd.Timestamp("2026-12-31 22:00", tz="UTC"), periods=50, freq=step)
        return pd.DataFrame({"Open": 1.0, "High": 1.1, "Low": 0.9, "Close": 1.0}, index=idx)
    calls = []
    def fake_get(url):
        calls.append(url)
        interval = url.split("interval=")[1].split("&")[0]
        n = int(url.split("limit=")[1].split("&")[0])
        step = int(sc.BAR[interval].total_seconds() * 1000)
        end = int(url.split("endTime=")[1]) if "endTime=" in url else int(now.timestamp() * 1000)
        start = end - n * step
        return [[start + i * step, "2", "2.2", "1.8", "2.1", "0"] for i in range(n)]
    real_fetch, real_get = sc.fetch, sc._get_json
    sc.fetch = yahoo
    sc.binance_klines.__defaults__ = (fake_get,)
    try:
        d1, h1, m15 = sc.fetch_frames("BTCUSD", now=now)
    finally:
        sc.fetch = real_fetch
        sc.binance_klines.__defaults__ = (real_get,)
    assert float(m15["Close"].iloc[-1]) == 2.1 and sc.stale_minutes("BTCUSD", m15.index[-1], now) is None
    assert len(h1) >= 24 * 59                              # 60 days of 1h needed 2 pages
    assert any("endTime=" in u for u in calls) and all("BTCUSDT" in u for u in calls)


def test_forex_holiday_is_not_stale():
    import scanner as sc
    now = pd.Timestamp("2027-01-01 00:10", tz="UTC")
    assert sc.market_holiday(now) and sc.stale_minutes("EURUSD", pd.Timestamp("2026-12-31 22:00", tz="UTC"), now) is None
    assert not sc.market_holiday(pd.Timestamp("2027-01-02 12:00", tz="UTC"))
    assert sc.stale_minutes("BTCUSD", pd.Timestamp("2026-12-31 22:00", tz="UTC"), now) is not None   # crypto never closes


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All tests passed.")
