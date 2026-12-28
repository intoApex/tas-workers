"""Hold a coin overnight only on Friday, Monday and Tuesday nights, and only when it is at its 10-day high at the US
stock market close, 1-hour candles, long only (Quantpedia's "consolidated MAX(10)" Bitcoin overnight rule, restated).

What it does: on Friday, Monday and Tuesday, at the 21:00 UTC close (4 pm New York in winter), buys a coin whose close is
its highest close of the last 10 days (240 hourly candles). Sells at 15:00 UTC (10 am New York in winter) on the next
weekday: Monday for a Friday buy, Tuesday for a Monday buy, Wednesday for a Tuesday buy. A 5% stop.

Source: https://quantpedia.com/how-to-profitably-trade-bitcoins-overnight-sessions/ by Cyril Dujava (Quantpedia, Nov 12,
2024): out of sample the MAX(10) overnight rule made over 35% with about a -12% worst drop on Bitcoin.
Written by TradingAgentStack on 2026-12-28 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the Lab's 20 coins instead of Bitcoin alone; the 10-day high read as the hourly close
at its highest of the last 240 hourly closes (the page doesn't give the exact formula); fixed UTC times on the winter clock
(the page uses New York time, which moves an hour in summer); the exit at the next weekday's 10 am open (the page holds
"to the next session" without a clock time); a 5% stop (the page states none). The Lab's sizing (5 open trades, equal stakes).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASMaxTenThreeNightsLong1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.05
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 260

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["max240"] = df["close"].rolling(240).max()
        # a candle's date is its open: the 20:00 candle closes at 21:00 UTC, the 14:00 candle at 15:00 UTC
        df["hour"] = df["date"].dt.hour
        df["dow"] = df["date"].dt.dayofweek  # Monday 0 ... Sunday 6
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        night = (df["hour"] == 20) & df["dow"].isin([4, 0, 1])
        df["enter_long"] = (night & (df["close"] >= df["max240"]) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = ((df["hour"] == 14) & df["dow"].isin([0, 1, 2])).astype(int)
        return df
