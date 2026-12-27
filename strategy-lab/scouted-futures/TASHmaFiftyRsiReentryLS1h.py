"""HMA 50 trend with RSI 30/70 re-entries, 1-hour candles, long and short, stop 2 ATR from the signal candle.

What it does: goes long when the close is above the 50-period Hull moving average and RSI(14) crosses back above 30;
goes short when the close is below the HMA and RSI crosses back below 70. A long ends when RSI crosses below 70 or the
close drops below the HMA; a short ends when RSI crosses above 30 or the close rises above the HMA.

Source: https://in.tradingview.com/script/3CWWKnqx-HMA-RSI-Owl-of-Profit by Owl of Profit (TradingView, open-source,
date not shown): an HMA trend filter with RSI 30/70 entries and exits; no results claimed.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's; the page gives no stop and no timeframe): 1-hour candles; a stop 2 x ATR(14) beyond
the close of the signal candle. HMA 50, RSI 14 and the 30/70 levels are the author's. 1x leverage, the Lab's sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


def _wma(s: Series, n: int) -> Series:
    w = np.arange(1, n + 1, dtype=float)
    d = n * (n + 1) / 2.0
    return s.rolling(n).apply(lambda x: float(np.dot(x, w)) / d, raw=True)


def _hma(s: Series, n: int) -> Series:
    """Hull moving average: WMA(2*WMA(n/2) - WMA(n), sqrt(n))."""
    return _wma(2 * _wma(s, n // 2) - _wma(s, n), int(np.sqrt(n)))


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _cross_up(a: Series, level: float) -> Series:
    return (a > level) & (a.shift(1) <= level)


def _cross_dn(a: Series, level: float) -> Series:
    return (a < level) & (a.shift(1) >= level)


class TASHmaFiftyRsiReentryLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # no target: the exits are the signals and the stop
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 120

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        h = _hma(c, 50)
        r = _rsi(c, 14)
        a = _atr(df, 14)
        df["sig_long"] = (c > h) & _cross_up(r, 30)
        df["sig_short"] = (c < h) & _cross_dn(r, 70)
        df["out_long"] = _cross_dn(r, 70) | (c < h)
        df["out_short"] = _cross_up(r, 30) | (c > h)
        df["sl_long"] = c - 2 * a
        df["sl_short"] = c + 2 * a
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out_long"].astype(int)
        dataframe["exit_short"] = dataframe["out_short"].astype(int)
        return dataframe

    def _stop(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._sl_at:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if len(df) == 0:
                return None
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(minutes=timeframe_to_minutes(self.timeframe))]
            if len(sig) == 0:
                return None
            v = float(sig["sl_short" if trade.is_short else "sl_long"].iloc[0])
            if not v > 0:
                return None
            self._sl_at[key] = v
        return self._sl_at[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        s = self._stop(pair, trade)
        if s is None:
            return None
        return stoploss_from_absolute(s, current_rate, is_short=trade.is_short, leverage=trade.leverage)
