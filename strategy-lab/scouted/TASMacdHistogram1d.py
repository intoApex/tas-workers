"""MACD momentum on the daily chart: in while the histogram is above zero ("green"), out when it turns red.

What it does: buys when the daily MACD histogram (12, 26, 9) crosses above zero, and sells at the first daily close where
it is below zero again. Long only, no leverage.

Source: https://x.com/evanmori/status/2133146581381640523 by @evanmori (Dec 16, 2026): "MACD Momentum: rides the move
while the histogram stays green", one of six one-rule bots in the post, said to be backtested on 20 years of daily data.
Written by TradingAgentStack on 2026-12-20 from that public description; any difference from the bot in the post is ours.
Assumptions: the standard 12, 26, 9 settings (the post gives none); no stop, as in the post (a -99% placeholder only);
the Lab's 20 coins on daily candles, up to 5 positions at once.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASMacdHistogram1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 100

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        c = dataframe["close"]
        macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
        dataframe["hist"] = macd - macd.ewm(span=9, adjust=False).mean()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        h = dataframe["hist"]
        dataframe["enter_long"] = ((h > 0) & (h.shift(1) <= 0) & (dataframe["volume"] > 0)).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["hist"] < 0).astype(int)
        return dataframe
