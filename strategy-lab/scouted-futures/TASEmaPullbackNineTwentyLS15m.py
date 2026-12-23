"""9/20 EMA pullback in the EMA trend, long and short, 15-minute candles, stop at the swing low (high), 3R target.

What it does: in an uptrend (9 EMA above the 20 EMA and the close above the 20 EMA) it waits for a candle whose low dips to
the 9 EMA while its close stays above the 20 EMA, then goes long when the next candle closes green above the 9 EMA. The
short side is the mirror. The stop is the lowest low (highest high) of the last 5 candles at the signal, the target 3
times the risk.

Source: Pushkar Raj Thakur (YouTube), restated at https://traderssecondbrain.com/strategies/9-20-ema-pullback-crypto
(date not given): a 9/20 EMA pullback with a swing stop and a 3R target.
Written by TradingAgentStack on 2026-12-23 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's; Ahsen asked on 2026-12-23 for the usual values): the pullback is a candle whose low
reaches the 9 EMA with its close at or above the 20 EMA; the trigger is the next candle closing green above the 9 EMA (red
below it for shorts); the swing low is the lowest low of the last 5 candles; 15-minute candles. 1x leverage with the Lab's
sizing. A trade whose stop ends up on the wrong side of its entry price is closed at once. The source page was not
re-read this run; the rule is from our 2026-12-22 notes.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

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


class TASEmaPullbackNineTwentyLS15m(_SignalExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = True
    R_TARGET = 3.0
    TARGET_TAG = "target_3r"
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 100

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        e9 = _ema(df["close"], 9)
        e20 = _ema(df["close"], 20)
        up = (e9 > e20) & (df["close"] > e20)
        dn = (e9 < e20) & (df["close"] < e20)
        pull_up = up & (df["low"] <= e9) & (df["close"] >= e20)
        pull_dn = dn & (df["high"] >= e9) & (df["close"] <= e20)
        df["sig_long"] = pull_up.shift(1, fill_value=False) & up & (df["close"] > df["open"]) & (df["close"] > e9)
        df["sig_short"] = pull_dn.shift(1, fill_value=False) & dn & (df["close"] < df["open"]) & (df["close"] < e9)
        df["sl_long"] = df["low"].rolling(5).min()
        df["sl_short"] = df["high"].rolling(5).max()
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
