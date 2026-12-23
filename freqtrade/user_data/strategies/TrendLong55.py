"""
TrendLong55 - Prop Scout's best Edge Search candidate, rebuilt in Freqtrade as an
independent second opinion (edge_families.py "trend_long/1d/55").

Rules (fixed 18 Dec 2026, before any result was seen):
  * Daily candles, crypto only, buys only.
  * Enter when the daily close breaks above the highest high of the previous 55 days
    (only the first day of a new break counts). Entry at the next candle's open.
  * Stop: 2 x ATR(20) below the entry, fixed at entry (ATR = 20-day average true range).
  * Exit when the daily close falls below the lowest low of the previous 27 days,
    or after 60 days, whichever comes first.

Differences from Prop Scout's own engine, on purpose not hidden:
  * Freqtrade exits on the NEXT candle's open after the exit signal (Prop Scout: at that close).
  * Freqtrade charges the exchange's fee (0.1% a side on Binance spot), higher than
    Prop Scout's estimate.

Research tool, not financial advice. In Prop Scout's tests this rule did NOT pass: it
broke the 20R losing-run limit and the overall luck checks. This exists to re-check it,
and to paper-trade it, never to trade real money.
"""
from datetime import datetime

import pandas as pd
from pandas import DataFrame

from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy, stoploss_from_absolute


class TrendLong55(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False

    minimal_roi = {"0": 100.0}          # no take-profit: exits come from the rules below
    stoploss = -0.99                    # real stop is set per trade in custom_stoploss
    use_custom_stoploss = True
    trailing_stop = False
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = True
    process_only_new_candles = True
    startup_candle_count = 80

    BREAKOUT_N = 55
    EXIT_N = 27
    ATR_N = 20
    STOP_ATR = 2.0
    MAX_HOLD_DAYS = 60

    order_types = {"entry": "market", "exit": "market", "stoploss": "market",
                   "stoploss_on_exchange": False}

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        prev_close = dataframe["close"].shift(1)
        tr = pd.concat([dataframe["high"] - dataframe["low"],
                        (dataframe["high"] - prev_close).abs(),
                        (dataframe["low"] - prev_close).abs()], axis=1).max(axis=1)
        dataframe["atr"] = tr.rolling(self.ATR_N).mean()
        dataframe["prior_high"] = dataframe["high"].rolling(self.BREAKOUT_N).max().shift(1)
        dataframe["prior_low"] = dataframe["low"].rolling(self.EXIT_N).min().shift(1)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        brk = dataframe["close"] > dataframe["prior_high"]
        fresh = brk & ~brk.shift(1, fill_value=False)
        dataframe.loc[fresh & (dataframe["atr"] > 0) & (dataframe["volume"] > 0), ["enter_long", "enter_tag"]] = (1, "break55")
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[(dataframe["close"] < dataframe["prior_low"]) & (dataframe["volume"] > 0),
                      ["exit_long", "exit_tag"]] = (1, "below27")
        return dataframe

    def _stop_abs(self, pair: str, trade: Trade) -> float | None:
        stop = trade.get_custom_data("stop_abs")
        if stop is not None:
            return float(stop)
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if df is None or df.empty:
            return None
        before = df[df["date"] < trade.open_date_utc]        # the signal candle closed before entry
        if before.empty or pd.isna(before["atr"].iloc[-1]):
            return None
        stop = float(trade.open_rate - self.STOP_ATR * before["atr"].iloc[-1])
        trade.set_custom_data("stop_abs", stop)
        trade.set_custom_data("risk_per_unit", float(trade.open_rate - stop))
        return stop

    def custom_stoploss(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                        current_profit: float, after_fill: bool, **kwargs) -> float | None:
        stop = self._stop_abs(pair, trade)
        if stop is None or stop <= 0:
            return None
        return stoploss_from_absolute(stop, current_rate, is_short=False, leverage=trade.leverage)

    def custom_exit(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                    current_profit: float, **kwargs):
        if (current_time - trade.open_date_utc).days >= self.MAX_HOLD_DAYS:
            return "max_hold_60d"
        return None
