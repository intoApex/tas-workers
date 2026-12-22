"""RSI breakout above 70 (below 30) in the Supertrend's direction, 15-minute candles, long and short, stop on the Supertrend
line and a 1.5R target (Trading Rush's "RSI + Supertrend tested 100 times", restated).

What it does: when RSI crosses above 70 while Supertrend shows an uptrend it goes long; when RSI crosses below 30 while
Supertrend shows a downtrend it goes short. The stop is the Supertrend line on the signal candle, the target 1.5 times
the risk.

Source: https://tradingrush.net/i-tested-rsi-supertrend-trading-strategy-100-times-so-you-dont-have-to/ by Trading Rush
(Feb 14, 2021; also a YouTube video), about a 45% win rate over 100 trades at 1.5 to 1.
Written by TradingAgentStack on 2026-12-22 from that public description; any difference from theirs is ours.
Assumptions: RSI 14 with Wilder's smoothing; Supertrend ATR 10 and multiplier 3 (TradingView's defaults); 15-minute candles
(the page names no timeframe). 1x leverage with the Lab's sizing (5 open trades, equal stakes). A trade whose stop ends up on
the wrong side of its entry price is closed at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _supertrend(df: DataFrame, n: int = 10, mult: float = 3.0):
    """Supertrend as TradingView draws it: (line, direction) with direction 1 in an uptrend and -1 in a downtrend."""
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
    line = np.where(d == 1, fl, fu)
    return Series(line, index=df.index), Series(d, index=df.index)


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class _RangeExits:
    """Stop at the level fixed on the signal candle, target R_TARGET times the risk from the entry price. Not a strategy
    itself (it doesn't inherit IStrategy)."""
    R_TARGET = 2.0
    TARGET_TAG = "target_2r"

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
        s = self._stop(pair, trade)
        if s is None:
            return None
        e = trade.open_rate
        risk = (s - e) if trade.is_short else (e - s)
        if risk <= 0:
            return "stop_not_behind_entry"
        if trade.is_short and current_rate <= e - self.R_TARGET * risk:
            return self.TARGET_TAG
        if not trade.is_short and current_rate >= e + self.R_TARGET * risk:
            return self.TARGET_TAG
        return None


class TASRsiSupertrendLS15m(_RangeExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = True
    R_TARGET = 1.5
    TARGET_TAG = "target_1_5r"
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 300

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        line, d = _supertrend(df, 10, 3.0)
        r = _rsi(df["close"], 14)
        df["sig_long"] = (r > 70) & (r.shift(1) <= 70) & (d == 1)
        df["sig_short"] = (r < 30) & (r.shift(1) >= 30) & (d == -1)
        df["sl_long"] = line
        df["sl_short"] = line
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
