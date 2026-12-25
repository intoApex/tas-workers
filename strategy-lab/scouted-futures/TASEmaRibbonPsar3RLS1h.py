"""5/8/13 EMA ribbon cross confirmed by the Parabolic SAR, hourly candles, long and short, stop at the swing and a 3R
target (Trader DNA's YouTube scalping strategy, as Quant Factory backtested it).

What it does: goes long when, on this candle or the one before, the 5 EMA crossed above the 8 and 13 EMAs and the 8 EMA
crossed above the 13, the three are now stacked 5 > 8 > 13, and the Parabolic SAR is below the close. Short is the mirror.
The stop is the lowest low (highest high) of the last 10 candles, the target 3 times the risk.

Source: https://medium.com/quant-factory/backtesting-popular-strategies-from-youtube-2-90ec397bca29 by Radoslav
Haralampiev (Quant Factory, Oct 18, 2022), testing a Trader DNA (YouTube) video: they report +32% over a year of 1h BTC.
Written by TradingAgentStack on 2026-12-25 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Parabolic SAR 0.02 step, 0.2 maximum; the swing as the last 10 candles; "crossed"
read as within the current or previous candle (the article is inconsistent); the stack 5 > 8 > 13 required on the signal
candle. 1x leverage, the Lab's sizing.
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


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class _SignalStop:
    """Stop at the level fixed on the signal candle (columns sl_long and sl_short); when R_TARGET is above zero, a
    target R_TARGET times the risk from the entry price. Not a strategy itself (it doesn't inherit IStrategy)."""
    R_TARGET = 0.0
    TARGET_TAG = "target"

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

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
        if self.R_TARGET > 0:
            if trade.is_short and current_rate <= e - self.R_TARGET * risk:
                return self.TARGET_TAG
            if not trade.is_short and current_rate >= e + self.R_TARGET * risk:
                return self.TARGET_TAG
        return None

def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()

def _psar(df: DataFrame, step: float = 0.02, mx: float = 0.2) -> Series:
    """Parabolic SAR, computed forward candle by candle (each value uses only candles up to it)."""
    h = df["high"].to_numpy(); l = df["low"].to_numpy()
    n = len(h)
    sar = np.full(n, np.nan)
    if n < 2:
        return Series(sar, index=df.index)
    up = True
    af = step
    ep = h[0]
    s = l[0]
    sar[0] = s
    for i in range(1, n):
        s = s + af * (ep - s)
        if up:
            s = min(s, l[i - 1], l[i - 2] if i > 1 else l[i - 1])
            if l[i] < s:
                up, s, ep, af = False, ep, l[i], step
            elif h[i] > ep:
                ep, af = h[i], min(af + step, mx)
        else:
            s = max(s, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > s:
                up, s, ep, af = True, ep, h[i], step
            elif l[i] < ep:
                ep, af = l[i], min(af + step, mx)
        sar[i] = s
    return Series(sar, index=df.index)


class TASEmaRibbonPsar3RLS1h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    R_TARGET = 3.0
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the swing level in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True     # so custom_exit runs; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 200

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        e5, e8, e13 = _ema(c, 5), _ema(c, 8), _ema(c, 13)

        def xup(a, b):
            x = (a > b) & (a.shift(1) <= b.shift(1))
            return x | x.shift(1, fill_value=False)

        def xdn(a, b):
            x = (a < b) & (a.shift(1) >= b.shift(1))
            return x | x.shift(1, fill_value=False)

        sar = _psar(df, 0.02, 0.2)
        stack_up = (e5 > e8) & (e8 > e13)
        stack_dn = (e5 < e8) & (e8 < e13)
        df["sig_long"] = stack_up & xup(e5, e8) & xup(e5, e13) & xup(e8, e13) & (sar < c)
        df["sig_short"] = stack_dn & xdn(e5, e8) & xdn(e5, e13) & xdn(e8, e13) & (sar > c)
        df["sl_long"] = df["low"].rolling(10).min()
        df["sl_short"] = df["high"].rolling(10).max()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        d = dataframe
        ok = d["volume"] > 0
        d["enter_long"] = (ok & d["sig_long"]).astype(int)
        d["enter_short"] = (ok & d["sig_short"]).astype(int)
        return d

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
