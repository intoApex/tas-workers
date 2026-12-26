"""Ichimoku Tenkan/Kijun cross with the lagging span over the cloud, 4-hour candles, long only.

What it does: buys when the conversion line (Tenkan) crosses above the base line (Kijun) while the lagging span (today's
close, drawn 26 candles back) is above the cloud at that point. It sells when the Tenkan crosses back below the Kijun or
the lagging span falls below the cloud. A stop 2 ATR(14) under the signal close guards the trade.

Source: https://in.tradingview.com/script/xJZp0Pm1-Ichimoku-Cloud-Strategy-Long-Only-Bitduke by Bitduke (TradingView,
open-source, 2021-06-29): +150% on SOLUSDT in 2021 with an 8% worst drop; the author says it isn't very robust.
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the usual Ichimoku periods 9/26/52 with a 26-candle shift; 4-hour candles; the
2 ATR(14) stop (the script states none); long only on spot, the Lab's 20 coins and sizing.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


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


class _SignalLevels:
    """Stop (columns sl_long / sl_short) and, when the columns exist, a target (tp_long / tp_short) fixed on the signal
    candle; else, when R_TARGET is set, a target R_TARGET times the risk from the entry price. Not a strategy itself (it
    doesn't inherit IStrategy)."""
    R_TARGET = None
    TARGET_TAG = "target"

    def bot_start(self, **kwargs) -> None:
        self._lv = {}

    def _levels(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._lv:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if len(df) == 0:
                return None
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(minutes=timeframe_to_minutes(self.timeframe))]
            if len(sig) == 0:
                return None
            side = "short" if trade.is_short else "long"
            s = float(sig["sl_" + side].iloc[0])
            t = float(sig["tp_" + side].iloc[0]) if ("tp_" + side) in sig.columns else float("nan")
            if not s > 0:
                return None
            self._lv[key] = (s, t)
        return self._lv[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        lv = self._levels(pair, trade)
        if lv is None:
            return None
        return stoploss_from_absolute(lv[0], current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def _target_exit(self, pair, trade, current_rate):
        lv = self._levels(pair, trade)
        if lv is None:
            return None
        s, t = lv
        e = trade.open_rate
        risk = (s - e) if trade.is_short else (e - s)
        if risk <= 0:
            return "stop_not_behind_entry"
        if not t > 0 and self.R_TARGET:
            t = e - self.R_TARGET * risk if trade.is_short else e + self.R_TARGET * risk
        if t > 0:
            if trade.is_short and current_rate <= t:
                return self.TARGET_TAG
            if not trade.is_short and current_rate >= t:
                return self.TARGET_TAG
        return None

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        return self._target_exit(pair, trade, current_rate)


class TASIchimokuTkChikouLong4h(_SignalLevels, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no target
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 150

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        h, l, c = df["high"], df["low"], df["close"]
        tenkan = (h.rolling(9).max() + l.rolling(9).min()) / 2
        kijun = (h.rolling(26).max() + l.rolling(26).min()) / 2
        span_a = (tenkan + kijun) / 2
        span_b = (h.rolling(52).max() + l.rolling(52).min()) / 2
        # the lagging span is this close drawn 26 candles back; the cloud there was computed 52 candles ago
        top = np.maximum(span_a.shift(52), span_b.shift(52))
        bot = np.minimum(span_a.shift(52), span_b.shift(52))
        df["x_up"] = (tenkan > kijun) & (tenkan.shift(1) <= kijun.shift(1))
        df["x_dn"] = (tenkan < kijun) & (tenkan.shift(1) >= kijun.shift(1))
        df["chikou_over"] = c > top
        df["chikou_under"] = c < bot
        df["sl_long"] = c - 2 * _atr(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["x_up"] & df["chikou_over"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = (df["x_dn"] | df["chikou_under"]).astype(int)
        return df
