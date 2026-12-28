"""One-week time-series momentum: hold a coin only while its last 7 days' return is positive, daily candles, long only
(F1DevBin's Crypto-Research-Labs hypothesis H-014, restated).

What it does: buys a coin when its close is above its close 7 days earlier, and sells when it is not. A 15% stop.

Source: https://github.com/f1devbin/Crypto-Research-Labs (hypotheses/H-014.yaml, MIT) by F1DevBin (registered Oct 14, 2026):
a pre-registered test of Liu and Tsyvinski's short-horizon crypto momentum on BTC, ETH and SOL, which the repo marks "weak".
Written by TradingAgentStack on 2026-12-28 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the Lab's 20 coins instead of three; a 15% stop (the hypothesis has none); a strict
"above" for a positive return. The 7-day lookback, daily checks and long-or-flat mode are the author's. The Lab's sizing
(5 open trades, equal stakes) and fees instead of the repo's 0.1%.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASTsmomSevenDayLong1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.15
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 30

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ret7"] = dataframe["close"] / dataframe["close"].shift(7) - 1
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = ((df["ret7"] > 0) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["ret7"] <= 0).astype(int)
        return dataframe
