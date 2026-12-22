"""Buy a 20-day closing high, sell when that high is five days old, daily candles, long only (dima's "deliberately dumb"
breakout, restated).

What it does: buys a coin whose daily close is the highest close of the last 20 days (today and the 19 before). It holds
while the latest such high is under five days old; a new 20-day closing high resets the count. It sells at the first daily
close five days after the last one. No stop and no target, as in the source. Long only, no leverage.

Source: https://dimaquant.substack.com/p/do-breakouts-work-in-crypto-research by dima (Aug 11, 2026), a test on Binance
perpetuals 2021 to 2025 that reports a net Sharpe of about 1.3 for the long side after costs.
Written by TradingAgentStack on 2026-12-22 from that public description; any difference from theirs is ours.
Assumptions: the Lab's 20 coins and sizing (5 open trades, equal stakes) instead of the monthly top 40 at 2.5% each; no
stop, as in the source (a -99% placeholder only); spot candles instead of perpetuals.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASTwentyDayCloseHigh1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 40

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        c = dataframe["close"]
        is_high = c >= c.rolling(20).max()
        dataframe["is_high"] = is_high
        grp = is_high.astype(int).cumsum()
        dataframe["age"] = is_high.groupby(grp).cumcount()  # days since the latest 20-day closing high
        dataframe["seen"] = grp > 0
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_long"] = (dataframe["is_high"] & (dataframe["volume"] > 0)).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["seen"] & (dataframe["age"] >= 5)).astype(int)
        return dataframe
