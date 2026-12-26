"""Keltner Channel in two modes, hourly, long and short: fade a close beyond the bands back to the middle, or follow a 9/21
EMA cross on the side of the 50 EMA. Stop 1.5 ATR, target 2 ATR.

What it does: reversal mode goes long when the close crosses below the lower Keltner band and short when it crosses above
the upper band; it closes when the close crosses back over the middle line. Trend mode goes long when the 9 EMA crosses
above the 21 EMA with the close over the 50 EMA (short on the mirror) and closes on the opposite 9/21 cross. Every trade has
a stop 1.5 ATR and a target 2 ATR from the signal close.

Source: https://in.tradingview.com/script/OQGzolcI-Keltner-Channel-Strategy by adkhomepros (TradingView, open-source,
2025-03-20): both modes for 15m to daily charts; it says the strategy "has proven to be highly effective", no figures.
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Keltner middle line EMA 20 with bands 2 ATR(10) away (TradingView's own Keltner
defaults); ATR(14) for the stop and target; hourly candles (the page lists 15m, 1H, 4H and daily); levels measured from the
signal candle's close; 1x leverage, the Lab's sizing.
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


class TASKeltnerTwoModeLS1h(_SignalLevels, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # custom_exit needs it on; each mode's own exit is in custom_exit
    process_only_new_candles = True
    startup_candle_count = 150

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mid = _ema(c, 20)
        rng = _atr(df, 10)
        up, lo = mid + 2 * rng, mid - 2 * rng
        e9, e21, e50 = _ema(c, 9), _ema(c, 21), _ema(c, 50)
        df["rev_long"] = (c < lo) & (c.shift(1) >= lo.shift(1))
        df["rev_short"] = (c > up) & (c.shift(1) <= up.shift(1))
        df["mid_up"] = (c > mid) & (c.shift(1) <= mid.shift(1))
        df["mid_dn"] = (c < mid) & (c.shift(1) >= mid.shift(1))
        df["ema_up"] = (e9 > e21) & (e9.shift(1) <= e21.shift(1))
        df["ema_dn"] = (e9 < e21) & (e9.shift(1) >= e21.shift(1))
        df["trend_long"] = df["ema_up"] & (c > e50)
        df["trend_short"] = df["ema_dn"] & (c < e50)
        a = _atr(df, 14)
        df["sl_long"], df["tp_long"] = c - 1.5 * a, c + 2 * a
        df["sl_short"], df["tp_short"] = c + 1.5 * a, c - 2 * a
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        v = df["volume"] > 0
        df.loc[df["rev_long"] & v, ["enter_long", "enter_tag"]] = (1, "reversal")
        df.loc[df["trend_long"] & ~df["rev_long"] & v, ["enter_long", "enter_tag"]] = (1, "trend")
        df.loc[df["rev_short"] & v, ["enter_short", "enter_tag"]] = (1, "reversal")
        df.loc[df["trend_short"] & ~df["rev_short"] & v, ["enter_short", "enter_tag"]] = (1, "trend")
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        t = self._target_exit(pair, trade, current_rate)
        if t:
            return t
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        row = df.iloc[-1]
        if row["date"] < trade.open_date_utc:
            return None
        if trade.enter_tag == "reversal":
            if (not trade.is_short and row["mid_up"]) or (trade.is_short and row["mid_dn"]):
                return "back_to_middle"
        elif trade.enter_tag == "trend":
            if (not trade.is_short and row["ema_dn"]) or (trade.is_short and row["ema_up"]):
                return "ema_cross_back"
        return None
