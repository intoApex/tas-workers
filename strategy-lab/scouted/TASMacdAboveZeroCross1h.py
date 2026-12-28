"""MACD cross above the zero line, 1-hour candles, long only (asked for by quantpilotapp on Reddit).

What it does: buys when the MACD line (12, 26) crosses above its signal line (9) on a closed 1-hour candle while both lines
are above zero. Sells when the MACD line crosses back below its signal line, wherever the zero line is. No stop and no
profit target.

Why it runs: it is the plain MACD cross (TvMacd1h in baselines/tas_tradingview_builtins.py) with one rule added, the zero
line, so the difference between the two records is what that rule is worth. Same formulas, same settings, same fills.

Source: https://www.reddit.com/user/quantpilotapp/ (Dec 28, 2026), a comment under Ahsen's post on r/algotradingcrypto about eight
MACD bots; the post offered to run any MACD version posted with exact rules.
Written by TradingAgentStack on 2026-12-28 from that comment; any difference from what they meant is ours.
Assumptions (ours): both lines are read on the candle that crosses; the exit is the next cross down on a closed candle, as in
the plain version; no stop, since none was named. The Lab's 20 coins and sizing (5 open trades, equal stakes).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy


def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()


class TASMacdAboveZeroCross1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target: the cross down is the exit
    stoploss = -0.99            # no stop, for the same reason
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    startup_candle_count = 200

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["macd"] = _ema(df["close"], 12) - _ema(df["close"], 26)
        df["macd_signal"] = _ema(df["macd"], 9)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        up = (df["macd"] > df["macd_signal"]) & (df["macd"].shift(1) <= df["macd_signal"].shift(1))
        above = (df["macd"] > 0) & (df["macd_signal"] > 0)
        df["enter_long"] = (up & above & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        down = (df["macd"] < df["macd_signal"]) & (df["macd"].shift(1) >= df["macd_signal"].shift(1))
        df["exit_long"] = down.astype(int)
        return df
