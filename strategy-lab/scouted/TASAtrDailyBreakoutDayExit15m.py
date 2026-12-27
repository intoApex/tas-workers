"""Intraday breakout over yesterday's close plus one daily ATR(5), out at the end of the UTC day, 15-minute candles, long only.

What it does: each UTC day the level is yesterday's daily close plus 1 x the 5-day average true range. When a 15-minute
close crosses above that level it buys at the next candle's open. Whatever is still open is sold at the day's close
(the exit signal comes on the 23:45 candle, so the fill is at 00:00 UTC). Stop 10% below the entry.

Source: https://en.cryptonomist.ch/2026/11/16/average-true-range-atr-on-bitcoin-how-to-use-it-in-a-trading-system/
by Amelia Tomasicchio (The Cryptonomist, Nov 16, 2026): a BTC/USDT ATR breakout run on 15-minute bars with daily levels,
2018 to Oct 2026; she reports a fairly steady curve before optimising and says ATR alone is not a full system.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): her buy-stop order is read as a 15-minute close crossing the level, filled at the
next open; no new entry on the day's last candle; her base settings (period 5, factor 1, a 10% stop) rather than the
optimised ones, which the text doesn't give; ATR as a simple 5-day average of true range; 20 coins instead of Bitcoin.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, concat

from freqtrade.strategy import IStrategy, informative


class TASAtrDailyBreakoutDayExit15m(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = False
    minimal_roi = {"0": 100.0}  # no target: the trade ends with the day
    stoploss = -0.10
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 900

    @informative("1d")
    def populate_indicators_1d(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        h, l, c = dataframe["high"], dataframe["low"], dataframe["close"]
        pc = c.shift(1)
        tr = concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
        dataframe["level"] = c + 1.0 * tr.rolling(5).mean()
        return dataframe

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        lv = df["level_1d"]
        last_bar = (df["date"].dt.hour == 23) & (df["date"].dt.minute == 45)
        df["sig_long"] = (c > lv) & (c.shift(1) <= lv) & ~last_bar
        df["out_long"] = last_bar
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out_long"].astype(int)
        return dataframe
