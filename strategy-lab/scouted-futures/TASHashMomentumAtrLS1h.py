"""Momentum bigger than 2.25 ATR and still growing, on the side of the 28 EMA, hourly, long and short, 2.2% stop, 2.5R target.

What it does: momentum is the close minus the close 13 hours earlier. Goes long when momentum is above 2.25 times ATR(14),
is larger than an hour before, and the close is over the 28 EMA; short on the mirror image under the 28 EMA. A trade ends at
a 2.2% stop or at a target 2.5 times that (5.5%).

Source: https://www.tradingview.com/script/L6VNlhiV/ ("Hash Momentum Strategy") by Hash_Capital (TradingView, open-source,
2025-11-20): "typical" 35-45% win rate, profit factor 1.5-2.0, 8-15 trades a month on 1H.
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): ATR length 14 (not given); one exit of the whole trade at 2.5R instead of the
script's 50%/40%/10% partial targets at 2R and 2.5R; the 6-bar cooldown is left out (the Lab sets no cooldowns); 1x
leverage, the Lab's sizing. Sessions and the weekend switch are off, as in the script's defaults.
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


class TASHashMomentumAtrLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 0.055}  # 2.5 times the 2.2% stop
    stoploss = -0.022
    use_exit_signal = False
    process_only_new_candles = True
    startup_candle_count = 120

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mom = c - c.shift(13)
        a = _atr(df, 14)
        e = _ema(c, 28)
        acc = mom - mom.shift(1)
        df["sig_long"] = (mom > 2.25 * a) & (acc > 0) & (c > e)
        df["sig_short"] = (mom < -2.25 * a) & (acc < 0) & (c < e)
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
