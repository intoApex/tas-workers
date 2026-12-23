"""Pullback Rider: buy when RSI(3) turns back up through 15 in an uptrend, 4-hour candles, long only.

What it does: in an uptrend (close above the 200 EMA and the 50 EMA above the 200 EMA) it buys when RSI(3) crosses back
up through 15. It sells when RSI(3) goes above 70, or a candle closes above the 21 EMA plus half an ATR, or after 15
candles. The stop is 2 ATR (14) below the signal candle's close.

Source: https://github.com/LegendOnPrime/crypto-algo (strategies/pullback_rider.pine, MIT) by LegendOnPrime (Dec 2026), who says
this one lost money on BTC 4h in their own TradingView test.
Written by TradingAgentStack on 2026-12-23 from that public description; any difference from theirs is ours.
Assumptions: the Lab's 20 coins and sizing (5 open trades, equal stakes) instead of 1% risk sizing and the prop-firm
kill rules; the 2 ATR stop is measured from the signal candle's close (the Pine script measures it from the fill).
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


def _macd(close: Series):
    """MACD 12/26 and its 9-period signal line."""
    line = _ema(close, 12) - _ema(close, 26)
    return line, line.ewm(span=9, adjust=False).mean()


class _SignalExits:
    """Stop at the level fixed on the signal candle (columns sl_long / sl_short), an optional target R_TARGET times the
    risk from the entry price, and an optional time stop of MAX_BARS candles. Not a strategy itself (it doesn't inherit
    IStrategy)."""
    R_TARGET = None
    TARGET_TAG = "target"
    MAX_BARS = None

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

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

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if self.MAX_BARS and current_time - trade.open_date_utc >= timedelta(minutes=self.MAX_BARS * timeframe_to_minutes(self.timeframe)):
            return f"after_{self.MAX_BARS}_bars"
        s = self._stop(pair, trade)
        if s is None:
            return None
        e = trade.open_rate
        risk = (s - e) if trade.is_short else (e - s)
        if risk <= 0:
            return "stop_not_behind_entry"
        if self.R_TARGET:
            if trade.is_short and current_rate <= e - self.R_TARGET * risk:
                return self.TARGET_TAG
            if not trade.is_short and current_rate >= e + self.R_TARGET * risk:
                return self.TARGET_TAG
        return None


class TASPullbackRiderRsi3x4h(_SignalExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    MAX_BARS = 15
    minimal_roi = {"0": 100.0}  # exits are the signals below and the 15-candle limit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 400

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        e200 = _ema(c, 200)
        a = _atr(df, 14)
        r3 = _rsi(c, 3)
        regime = (c > e200) & (_ema(c, 50) > e200)
        df["sig_long"] = regime & (r3 > 15) & (r3.shift(1) <= 15)
        df["out"] = (r3 > 70) | (c > _ema(c, 21) + 0.5 * a)
        df["sl_long"] = c - 2 * a
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out"].astype(int)
        return dataframe
