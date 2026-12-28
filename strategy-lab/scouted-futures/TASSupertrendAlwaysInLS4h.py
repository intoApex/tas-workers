"""Supertrend (10, 3) always in the market, long and short, flip to flip, 4-hour candles (KivancOzbilgic's TradingView
"SuperTrend STRATEGY", as tested by Truong Pham on HackerNoon, restated).

What it does: goes long when the close crosses above the Supertrend line (the trend turns up) and short when it crosses
below (the trend turns down). Each flip closes the open trade and opens the other side. No stop or target besides the flip.

Source: https://hackernoon.com/the-truth-about-tradingviews-supertrend-strategy-after-67-years-of-backtesting by Truong Pham
(Oct 7, 2026), testing KivancOzbilgic's open-source script: on gold 4h, 267 trades, profit factor 1.97 after costs.
Written by TradingAgentStack on 2026-12-28 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the Lab's 20 coin perpetuals instead of gold and NZDUSD; 4-hour candles because they
were the best of the tested timeframes; 1x leverage (the article sizes by lot, not leverage); a -99% placeholder stop, as
the rule has none. ATR 10 with Wilder's smoothing, multiplier 3 and the midpoint (hl2) source are the script's defaults.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _supertrend_dir(df: DataFrame, n: int = 10, mult: float = 3.0) -> Series:
    """Supertrend direction as TradingView draws it: 1 in an uptrend, -1 in a downtrend."""
    hl2 = (df["high"] + df["low"]) / 2
    a = _atr(df, n)
    ub = (hl2 + mult * a).to_numpy()
    lb = (hl2 - mult * a).to_numpy()
    c = df["close"].to_numpy()
    fu = ub.copy()
    fl = lb.copy()
    d = np.ones(len(c))
    for i in range(1, len(c)):
        fu[i] = ub[i] if (ub[i] < fu[i - 1] or c[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (lb[i] > fl[i - 1] or c[i - 1] < fl[i - 1]) else fl[i - 1]
        if d[i - 1] == 1:
            d[i] = -1 if c[i] < fl[i] else 1
        else:
            d[i] = 1 if c[i] > fu[i] else -1
    return Series(d, index=df.index)


class TASSupertrendAlwaysInLS4h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # no stop in the rule: the opposite flip ends each trade
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 100

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        d = _supertrend_dir(df, 10, 3.0)
        df["st_up"] = (d == 1) & (d.shift(1) == -1)
        df["st_dn"] = (d == -1) & (d.shift(1) == 1)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["st_up"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["st_dn"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = df["st_dn"].astype(int)
        df["exit_short"] = df["st_up"].astype(int)
        return df
