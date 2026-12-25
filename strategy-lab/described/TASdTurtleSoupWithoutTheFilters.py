"""Turtle Soup without the filters: buy a reclaimed 20-candle low on 4-hour candles, hold four candles, long only.

What it does: on each closed 4-hour candle, it takes the lowest low and the highest high of the 20 completed candles
before it. A long signal is a candle that trades strictly below that old low and closes strictly above it, when none of
the three candles just before it touched that low. The signal is skipped when the same candle is also a short signal: it
trades strictly above the old high and closes strictly below it, and none of the three candles before it touched that
high. The bot buys at the next candle's open and sells at the close of the fourth candle after the signal (four full
candles held). No profit target, no trailing stop, and no working stop (the -99% stop below is only Freqtrade's required
setting). While it holds a coin it ignores new signals on that coin.

Spot, long only, no leverage, the Lab's 20 coins, sizing and fees.

Source: described by FibAlgo (fibalgo.com) on 2026-12-24; the signal is turtle_soup() in smc_backtest.py,
https://github.com/FibAlgo/smart-money-concepts-backtest (MIT). They asked for a free public test and would publish a negative
result too. This spot version is an adaptation of theirs, written by TradingAgentStack; any difference from it is ours.
Assumptions, ours: a touch is a low equal to or below the old low (for the high, equal to or above it); at most 5 open trades
at once, so a signal that comes while 5 coins are held is skipped; no stop, because they asked for none if possible.
Corrected on 2026-12-25 before its first day: the first draft's timed exit was switched off, so it bought and never sold.
FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
Paper money in the TradingAgentStack Strategy Lab. Not advice.
"""
from datetime import timedelta

from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASdTurtleSoupWithoutTheFilters(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no working stop; Freqtrade needs a value
    trailing_stop = False
    use_exit_signal = True      # Freqtrade runs the timed exit below only while this is on
    process_only_new_candles = True
    startup_candle_count = 30

    LOOKBACK = 20      # completed candles before the signal candle
    RECENT = 3         # the candles just before the signal that must not have touched the level
    HOLD_CANDLES = 4   # full candles held after the signal candle

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        low, high, close = df["low"], df["high"], df["close"]
        old_low = low.shift(1).rolling(self.LOOKBACK).min()
        old_high = high.shift(1).rolling(self.LOOKBACK).max()
        recent_low = low.shift(1).rolling(self.RECENT).min()
        recent_high = high.shift(1).rolling(self.RECENT).max()
        low_touched = recent_low <= old_low
        high_touched = recent_high >= old_high
        df["sig_long"] = (low < old_low) & (close > old_low) & ~low_touched
        df["sig_short"] = (high > old_high) & (close < old_high) & ~high_touched
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        go = dataframe["sig_long"].fillna(False) & ~dataframe["sig_short"].fillna(False)
        dataframe.loc[go, ["enter_long", "enter_tag"]] = (1, "turtle_soup_long")
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        # Entry is at the open of the candle after the signal; four full 4-hour candles later is the close of the
        # fourth candle after the signal.
        if current_time >= trade.open_date_utc + timedelta(hours=4 * self.HOLD_CANDLES):
            return "four_candles"
        return None
