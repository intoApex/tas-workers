"""HMA 5/20 crossover with RSI and Stochastic RSI filters, 1-hour candles, long and short, 5% trailing stop.

What it does: goes long when the 5-period Hull moving average crosses above the 20-period HMA while RSI(14) is under 45
and Stochastic RSI %K is under 39; goes short when the 5 HMA crosses below the 20 HMA while RSI is over 60 and %K is over
63. Each trade ends only at a stop that trails 5% behind the best price since entry.

Source: https://in.tradingview.com/script/rXKcOXbw-HMA-Crossover-1H-with-RSI-Stochastic-RSI-and-Trailing-Stop by
AplusCryptos (TradingView, open-source, 2024-06-25): an HMA cross on 1H filtered by RSI and Stoch RSI; no results claimed.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Stochastic RSI built on RSI(14) with a 14-candle stochastic and %K smoothed by a
3-period SMA (the page gives only the 3-period smoothing); the extra "100 points" trailing stop the page mentions for
shorts is left out, as points mean nothing across 20 coins. HMA 5/20, RSI 14, the 45/60 and 39/63 levels, the 5% trail
and 1H are the author's. 1x leverage, the Lab's sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
import numpy as np
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy


def _wma(s: Series, n: int) -> Series:
    w = np.arange(1, n + 1, dtype=float)
    d = n * (n + 1) / 2.0
    return s.rolling(n).apply(lambda x: float(np.dot(x, w)) / d, raw=True)


def _hma(s: Series, n: int) -> Series:
    """Hull moving average: WMA(2*WMA(n/2) - WMA(n), sqrt(n))."""
    return _wma(2 * _wma(s, max(n // 2, 1)) - _wma(s, n), max(int(np.sqrt(n)), 1))


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class TASHmaFiveTwentyRsiStochLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # no target: the trailing stop is the only exit
    stoploss = -0.05
    trailing_stop = True        # trails 5% behind the best price since entry
    use_exit_signal = False
    process_only_new_candles = True
    startup_candle_count = 100

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        f = _hma(c, 5)
        s = _hma(c, 20)
        r = _rsi(c, 14)
        lo = r.rolling(14).min()
        hi = r.rolling(14).max()
        k = (100 * (r - lo) / (hi - lo)).rolling(3).mean()
        up = (f > s) & (f.shift(1) <= s.shift(1))
        dn = (f < s) & (f.shift(1) >= s.shift(1))
        df["sig_long"] = up & (r < 45) & (k < 39)
        df["sig_short"] = dn & (r > 60) & (k > 63)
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
