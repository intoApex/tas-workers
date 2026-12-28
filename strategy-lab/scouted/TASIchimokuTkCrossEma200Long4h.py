"""Ichimoku Tenkan/Kijun bullish cross above the 200 EMA, 4-hour candles, long only (dukeofdolma's TradingView script,
restated, with our exit and stop).

What it does: buys when the Tenkan-sen (9) crosses above the Kijun-sen (26) while the close is above the 200 EMA. Sells
when the Tenkan-sen crosses back below the Kijun-sen. The stop is 2 ATR(14) under the close of the signal candle.

Source: https://www.tradingview.com/script/88TwdvFZ-Ichimoku-TK-Cross-EMA200-Crypto-Strategy by dukeofdolma (Jan 20, 2018):
an open-source crypto strategy that "enters trades on bullish tenkan-kijun crosses" above the 200 EMA; no results claimed.
Written by TradingAgentStack on 2026-12-28 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Ichimoku 9/26 (the standard settings; the page gives none); a 200-period EMA on the
same candles; the exit on the opposite (bearish) Tenkan/Kijun cross, since the page states no exit; a stop 2 ATR(14) under
the signal close, since the page states no stop; 4-hour candles, since the page names no timeframe. The Lab's 20 coins
and sizing (5 open trades, equal stakes).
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


def _mid(df: DataFrame, n: int) -> Series:
    """Midpoint of the highest high and lowest low of the last n candles (Ichimoku line)."""
    return (df["high"].rolling(n).max() + df["low"].rolling(n).min()) / 2


class _SignalStop:
    """Stop at the level fixed on the signal candle (column sl_long). Not a strategy itself (it doesn't inherit IStrategy)."""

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
            v = float(sig["sl_long"].iloc[0])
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
        if s is not None and s >= trade.open_rate:
            return "stop_not_behind_entry"
        return None


class TASIchimokuTkCrossEma200Long4h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 400

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["tenkan"] = _mid(df, 9)
        df["kijun"] = _mid(df, 26)
        df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
        df["sl_long"] = df["close"] - 2 * _atr(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        up = (df["tenkan"] > df["kijun"]) & (df["tenkan"].shift(1) <= df["kijun"].shift(1))
        df["enter_long"] = (up & (df["close"] > df["ema200"]) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        dn = (df["tenkan"] < df["kijun"]) & (df["tenkan"].shift(1) >= df["kijun"].shift(1))
        df["exit_long"] = dn.astype(int)
        return df
