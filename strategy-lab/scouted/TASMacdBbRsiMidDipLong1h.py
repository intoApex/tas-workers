"""MACD cross under the Bollinger middle band with RSI under 50, out at RSI 70 or a close over the upper band, hourly
candles, long only (alorse's "MACD + BB + RSI Strategy" on TradingView, restated).

What it does: buys when the MACD line (12/26/9) crosses above its signal line while RSI(14) is under 50 and price is below
the Bollinger (20, 2) middle band. Sells when RSI(14) goes over 70 or price closes over the upper band. The stop sits 2
ATR(14) under the signal close and never moves.

Source: https://www.tradingview.com/script/6xo9yMmT-MACD-BB-RSI-Strategy-Alorse by alorse (TradingView, Sep 15, 2021):
long entries on a MACD cross in the lower half of the bands; no results claimed.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): MACD 12/26/9, Bollinger 20 and 2, RSI length 14, hourly candles, and a stop 2 ATR(14)
under the signal close (the page leaves the stop to the user).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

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



class TASMacdBbRsiMidDipLong1h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 200

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
        sig = macd.ewm(span=9, adjust=False).mean()
        df["macd_x"] = (macd > sig) & (macd.shift(1) <= sig.shift(1))
        mid = c.rolling(20).mean()
        sd = c.rolling(20).std(ddof=0)
        df["bb_mid"], df["bb_up"] = mid, mid + 2.0 * sd
        df["rsi"] = _rsi(c, 14)
        df["sl_long"] = c - 2.0 * _atr(df, 14)
        df["sl_short"] = 0.0
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["macd_x"] & (df["rsi"] < 50) & (df["close"] < df["bb_mid"]) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = ((df["rsi"] > 70) | (df["close"] > df["bb_up"])).astype(int)
        return df
