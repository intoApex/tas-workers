"""Hull moving average turn above the 130 SMA, 4-hour candles, long only, out on the Hull's turn down or a 5% trailing
stop (Trading_Alpha01's "BTC_Hull Suite Strategy").

What it does: the Hull line is HMA(55) of the close, compared with itself two candles earlier. Buys when the Hull line
turns up through its two-candle-old value while the close is above the 130 SMA. Sells when it turns back down, or when
price falls 5% from the highest point since entry.

Source: https://in.tradingview.com/script/EkJU4wdn-BTC-Hull-Suite-Strategy by Trading_Alpha01 (TradingView, open-source
script) (Aug 31, 2025): HMA 55, SMA 130 and a 5% trail stated; the author says it works best on daily or 4H. No results claimed.
Written by TradingAgentStack on 2026-12-25 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 4-hour candles (one of the two the author names); the turn read on the closed candle
and bought at the next open (the script waits one candle more); the trail measured from the highest price, not the highest
close; one trade per coin, the Lab's sizing (no pyramiding). Long only, 1x.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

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



def _wma(s: Series, n: int) -> Series:
    w = np.arange(1, n + 1, dtype=float)
    tot = n * (n + 1) / 2.0
    return s.rolling(n).apply(lambda x: float(np.dot(x, w)) / tot, raw=True)


def _hma(s: Series, n: int) -> Series:
    """Hull moving average: WMA(2*WMA(n/2) - WMA(n), sqrt(n))."""
    return _wma(2 * _wma(s, n // 2) - _wma(s, n), int(round(n ** 0.5)))


class TASHullTurnSma130Trail4h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.05
    trailing_stop = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 300

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        h = _hma(df["close"], 55)
        h3 = h.shift(2)
        df["turn_up"] = (h > h3) & (h.shift(1) <= h3.shift(1))
        df["turn_dn"] = (h < h3) & (h.shift(1) >= h3.shift(1))
        df["sma130"] = df["close"].rolling(130).mean()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        d = dataframe
        d["enter_long"] = ((d["volume"] > 0) & d["turn_up"] & (d["close"] > d["sma130"])).astype(int)
        return d

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["turn_dn"].astype(int)
        return dataframe
