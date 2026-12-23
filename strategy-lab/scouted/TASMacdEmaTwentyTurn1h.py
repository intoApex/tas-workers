"""MACD cross with a close over the 20 EMA, for the turn of a trend, hourly candles, long only.

What it does: buys when the MACD line crosses above its signal line on a candle that closes above the 20 EMA. It sells
when the MACD line crosses back below its signal line or a candle closes below the 20 EMA. The stop is 2 ATR below the
signal candle's close.

Source: GeekOnDaily (YouTube), restated at https://traderssecondbrain.com/strategies/macd-20-ema-bitcoin-trend-reversal
(date not given): a MACD cross confirmed by a close over the 20 EMA marks a Bitcoin trend reversal.
Written by TradingAgentStack on 2026-12-23 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's; Ahsen asked on 2026-12-23 for the usual values): MACD 12/26/9; hourly candles; the
exit is the opposite MACD cross or a close below the 20 EMA; the stop is 2 ATR (14) below the signal candle's close. Long
only on spot, the Lab's 20 coins and sizing. The source page was not re-read this run; the rule is from our 2026-12-22
notes.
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


class TASMacdEmaTwentyTurn1h(_SignalExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no target
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 100

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        line, sig = _macd(df["close"])
        e20 = _ema(df["close"], 20)
        df["x_up"] = (line > sig) & (line.shift(1) <= sig.shift(1))
        df["x_dn"] = (line < sig) & (line.shift(1) >= sig.shift(1))
        df["above"] = df["close"] > e20
        df["sl_long"] = df["close"] - 2 * _atr(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["x_up"] & df["above"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = (df["x_dn"] | ~df["above"]).astype(int)
        return df
