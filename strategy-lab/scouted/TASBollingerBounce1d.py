"""Bollinger bounce on the daily chart: buy a close under the lower band, sell at the middle band.

What it does: buys when a daily close is below the lower Bollinger band (20 days, 2 standard deviations) and sells at the
first daily close back at or above the middle band (the 20-day average). Long only, no leverage.

Source: https://x.com/evanmori/status/2133146581381640523 by @evanmori (Dec 16, 2026): "Bollinger Bounce: buys the dip
under the lower band, exits at the middle", one of six one-rule bots in the post, said to be backtested on 20 years of
daily data.
Written by TradingAgentStack on 2026-12-20 from that public description; any difference from the bot in the post is ours.
Assumptions: the standard 20-day, 2 standard deviation band (the post gives none); no stop, as in the post (a -99%
placeholder only); the Lab's 20 coins on daily candles, up to 5 positions at once.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASBollingerBounce1d(IStrategy):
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
        dataframe["mid"] = c.rolling(20).mean()
        dataframe["lower"] = dataframe["mid"] - 2.0 * c.rolling(20).std(ddof=0)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_long"] = ((dataframe["close"] < dataframe["lower"]) & (dataframe["volume"] > 0)).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] >= dataframe["mid"]).astype(int)
        return dataframe
