"""Two-timeframe MACD on the Lab's 20 coins: buy an hourly MACD cross while the daily MACD is above its signal line, sell
at the first red hour (Quantpedia's walk-through, restated for 20 coins instead of Bitcoin alone).

What it does: when the hourly MACD line crosses above its signal line while the last closed daily candle has its MACD
line above its signal line, it buys. It sells at the first hourly candle that closes below its open. Long only, no
leverage, no other stop or target.

Source: https://quantpedia.com/?p=43320 by David Mesíček (Quantpedia), Nov 13, 2025, who reports a Sharpe of about 1.07 on
Bitcoin for this last version of the rule.
Written by TradingAgentStack on 2026-12-23 from that public description; any difference from theirs is ours.
Assumptions: the Lab's 20 coins and sizing (5 open trades, equal stakes) instead of Bitcoin with the whole wallet; MACD
12/26/9 on hourly and daily closes as the article names them; the first red hour is the only exit (a -99% placeholder
stop). The same rule on Bitcoin alone already runs as TASMtfMacd1h; this is a new test on 20 coins (Ahsen's pick,
2026-12-23).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy, informative


def _macd(close: Series):
    """MACD 12/26 and its 9-period signal line."""
    line = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    return line, line.ewm(span=9, adjust=False).mean()


class TASMtfMacdTwentyCoins1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the first red hour ends the trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 100

    @informative("1d")
    def populate_indicators_1d(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        line, sig = _macd(dataframe["close"])
        dataframe["up"] = (line > sig).astype(int)
        return dataframe

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        line, sig = _macd(dataframe["close"])
        dataframe["h_cross_up"] = (line > sig) & (line.shift(1) <= sig.shift(1))
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = dataframe["h_cross_up"] & (dataframe["up_1d"] == 1) & (dataframe["volume"] > 0)
        dataframe["enter_long"] = ok.astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] < dataframe["open"]).astype(int)
        return dataframe
