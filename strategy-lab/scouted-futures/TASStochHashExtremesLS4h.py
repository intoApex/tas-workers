"""Stochastic turns at the extremes, 4-hour candles, long and short, 2.2% stop, 7% target, out at the opposite extreme.

What it does: a slow stochastic (length 10, %K smoothed 7, %D 3). Goes long when %K crosses above %D while %K is under 25,
and short when %K crosses below %D while %K is over 70. A long closes when %K reaches 70 and a short when it reaches 25,
or at a 2.2% stop or a 7% target.

Source: https://www.tradingview.com/script/A5WfhJfe-Stochastic-Hash-Strat-Hash-Capital-Research/ by Hash_Capital
(TradingView, open-source, 2025-11-24): stochastic reversals with a 3.18 to 1 reward to risk; it "aims for 45% win rate".
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): length 10, the page's own suggestion for crypto 4H (its default is 16); "crosses up
below oversold" read as %K crossing %D under 25; the 3-bar cooldown after a trade is left out (the Lab sets no
cooldowns); 1x leverage, the Lab's sizing.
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


class TASStochHashExtremesLS4h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 0.07}
    stoploss = -0.022
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 60

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        lo = df["low"].rolling(10).min()
        hi = df["high"].rolling(10).max()
        raw = 100 * (df["close"] - lo) / (hi - lo).where(hi > lo)
        k = raw.rolling(7).mean()
        d = k.rolling(3).mean()
        df["k"] = k
        df["sig_long"] = (k > d) & (k.shift(1) <= d.shift(1)) & (k < 25)
        df["sig_short"] = (k < d) & (k.shift(1) >= d.shift(1)) & (k > 70)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["k"] >= 70).astype(int)
        dataframe["exit_short"] = (dataframe["k"] <= 25).astype(int)
        return dataframe
