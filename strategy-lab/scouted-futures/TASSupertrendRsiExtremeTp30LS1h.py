"""Supertrend (ATR 14, factor 3.42) stop-and-reverse with a 30% take profit and an RSI(5) extreme exit, hourly candles,
long and short (felipemiransan's "Supertrend Strategy" on TradingView, restated).

What it does: goes long when price closes above the Supertrend line (the line turns up) and short when it closes below.
The Supertrend line is the stop: a flip closes the trade and opens the other side. A long also closes at +30% or when
RSI(5) reaches 95; a short at +30% or when RSI(5) falls to 5.

Source: https://tradingview.com/script/8QXGsO4U by felipemiransan (TradingView, Oct 25, 2024): Supertrend 3.42 x ATR 14 on
2h with a 30% target and RSI 5/95 exits; says it tested profitable after fees, with few trades.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): hourly candles, since the Lab has no 2h candles; RSI length 5 read on the chart's own
candles (the page lists "RSI timeframe 15 min" and "RSI length 5 min", which we can't read exactly); 1x leverage; the
Lab's 20 coins and sizing instead of 35% of equity.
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


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def _supertrend_dir(df: DataFrame, n: int, mult: float) -> Series:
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



class TASSupertrendRsiExtremeTp30LS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 0.30}
    stoploss = -0.99            # the Supertrend flip is the stop (exit signal)
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 150

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        d = _supertrend_dir(df, 14, 3.42)
        df["st_up"] = (d == 1) & (d.shift(1) == -1)
        df["st_dn"] = (d == -1) & (d.shift(1) == 1)
        df["rsi5"] = _rsi(df["close"], 5)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["st_up"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["st_dn"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = (df["st_dn"] | (df["rsi5"] >= 95)).astype(int)
        df["exit_short"] = (df["st_up"] | (df["rsi5"] <= 5)).astype(int)
        return df
