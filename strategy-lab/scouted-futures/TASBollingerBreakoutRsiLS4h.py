"""Bollinger breakout with an RSI side check, 4-hour candles, long and short, 2% stop and 4% target.

What it does: goes long when a 4-hour candle closes above the upper Bollinger Band (20, 2, SMA basis) with RSI(14) above
50, and short when one closes below the lower band with RSI below 50. Each trade ends at a 2% stop or at a target twice
the stop (4%); there is no other exit.

Source: https://in.tradingview.com/script/7hTZJcdY-Bollinger-Breakout-Strategy-with-Direction-Control-4H-crypto by
herrieherrie (TradingView, open-source, 2024-12-03): a band breakout for 4H crypto; no results claimed.
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions: "Both" directions (the script's switch); 1x leverage and the Lab's sizing. Every setting is the author's.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy


def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()


def _rma(s: Series, n: int) -> Series:
    """Wilder's moving average."""
    return s.ewm(alpha=1 / n, adjust=False).mean()


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return _rma(tr, n)


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = _rma(ch.clip(lower=0), n)
    dn = _rma(-ch.clip(upper=0), n)
    return 100 - 100 / (1 + up / dn)


class TASBollingerBreakoutRsiLS4h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 0.04}   # target: 2 times the 2% stop
    stoploss = -0.02
    use_exit_signal = False
    process_only_new_candles = True
    startup_candle_count = 100

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mid = c.rolling(20).mean()
        sd = c.rolling(20).std(ddof=0)
        r = _rsi(c, 14)
        df["sig_long"] = (c > mid + 2 * sd) & (r > 50)
        df["sig_short"] = (c < mid - 2 * sd) & (r < 50)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
