"""Squeeze momentum (LazyBear's linear-regression momentum) crossing zero on the side of the 50 SMA, out when the
histogram changes colour, hourly candles, long and short (PickMyTrade's "Squeeze Momentum Strategy" on TradingView,
restated).

What it does: momentum is the 20-candle linear regression of the close minus the mean of the 20-candle midrange and the
20 SMA. A long opens when momentum crosses above zero with price over the 50 SMA; a short when it crosses below zero with
price under it. A long closes when momentum stops rising (the histogram turns from bright to dark), a short when it stops
falling. The stop sits 2 ATR(14) beyond the signal close.

Source: https://cn.tradingview.com/script/wudBLdSF-Squeeze-Momentum-Strategy-PickMyTrade by the PickMyTrade team
(TradingView): John Carter's squeeze with a 50 MA filter, BB 20/2, KC 20/1.5; no results claimed.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): hourly candles (one of the four the page recommends); the exit is the page's "when the
histogram changes colour"; a stop 2 ATR(14) from the signal close (the page leaves stop values to the user); 1x
leverage. The squeeze itself (BB inside KC) is not an entry condition on the page, so it isn't here either.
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


class _SignalStop:
    """Stop at the level fixed on the signal candle (columns sl_long and sl_short). Not a strategy itself (it doesn't
    inherit IStrategy)."""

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


def _linreg_end(s: Series, n: int) -> Series:
    """The end point of the least-squares line through the last n values (TradingView's linreg(s, n, 0))."""
    x = np.arange(n, dtype=float)
    xm = (n - 1) / 2.0
    w = (x - xm) / float(np.dot(x - xm, x - xm))

    def f(y):
        b = float(np.dot(w, y))
        return float(np.dot(np.ones(n), y)) / n + b * (n - 1 - xm)

    return s.rolling(n).apply(f, raw=True)



class TASSqueezeMomentumMa50LS1h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 150

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mid = (df["high"].rolling(20).max() + df["low"].rolling(20).min()) / 2
        val = _linreg_end(c - (mid + c.rolling(20).mean()) / 2, 20)
        df["mom"] = val
        df["sma50"] = c.rolling(50).mean()
        a = _atr(df, 14)
        df["sl_long"] = c - 2.0 * a
        df["sl_short"] = c + 2.0 * a
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        m, c = df["mom"], df["close"]
        df["enter_long"] = ((m > 0) & (m.shift(1) <= 0) & (c > df["sma50"]) & (df["volume"] > 0)).astype(int)
        df["enter_short"] = ((m < 0) & (m.shift(1) >= 0) & (c < df["sma50"]) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        m = df["mom"]
        df["exit_long"] = (m < m.shift(1)).astype(int)
        df["exit_short"] = (m > m.shift(1)).astype(int)
        return df
