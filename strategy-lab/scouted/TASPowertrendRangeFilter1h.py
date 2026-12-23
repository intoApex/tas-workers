"""Powertrend: a volume-adjusted range filter; buy a close above its upper band while the filter rises, hourly candles, long
only, 2R target.

What it does: builds a line that follows the close but may only rise when volume is higher than on the candle before and
only fall when it is lower, with bands one smoothed range above and below it. It buys when the close crosses above the
upper band while the line is rising. It sells when the close crosses below the lower band while the line is falling, at a
target of 2 times the risk, or at the stop: the lower band on the signal candle.

Source: https://github.com/alexkrg44/powertrend-strategy (powertrend.pine, MPL 2.0) by alexkrg44 (Karageorgos1, Dec 2026), a rewrite of
wbburgin's "Powertrend - Volume Range Filter".
Written by TradingAgentStack on 2026-12-23 from that public description; any difference from theirs is ours.
Assumptions: the script's defaults (length 200, range multiplier 3, all entry filters off, 2R target); the stop at the lower
band is on (the script has it off by default and recommends it for live trading); hourly candles (the README suggests 1h,
4h or 1d); the Lab's 20 coins and sizing (5 open trades, equal stakes) instead of 10% of equity per trade.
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


def _range_filter(close: Series, volume: Series, rng: Series) -> Series:
    """The volume-adjusted range filter: may rise only when volume rose, fall only when it fell."""
    c = close.to_numpy()
    v = volume.to_numpy()
    r = rng.to_numpy()
    out = np.full(len(c), np.nan)
    prev = np.nan
    for i in range(len(c)):
        if np.isnan(r[i]):
            continue
        p = c[i] if np.isnan(prev) else prev
        vprev = v[i - 1] if i > 0 else 0.0
        prev = max(c[i] - r[i], p) if v[i] > vprev else min(c[i] + r[i], p)
        out[i] = prev
    return Series(out, index=close.index)


class TASPowertrendRangeFilter1h(_SignalExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    R_TARGET = 2.0
    TARGET_TAG = "target_2r"
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 800

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        n = 200
        avrng = _ema((c - c.shift(1)).abs(), n)
        rng = _ema(avrng, n * 2 - 1) * 3
        filt = _range_filter(c, df["volume"], rng)
        hb = filt + rng
        lb = filt - rng
        rising = Series(np.where(filt > filt.shift(1), 1.0, np.where(filt < filt.shift(1), 0.0, np.nan)), index=df.index).ffill().fillna(0) > 0
        df["sig_long"] = rising & (c > hb) & (c.shift(1) <= hb.shift(1))
        df["out"] = ~rising & (c < lb) & (c.shift(1) >= lb.shift(1))
        df["sl_long"] = lb
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out"].astype(int)
        return dataframe
