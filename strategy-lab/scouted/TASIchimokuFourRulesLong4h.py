"""Ichimoku cloud long with all four confirmations, 4-hour candles, long only (csuranto's "Ichimoku 4H crypto strategy
-- LONG ONLY", restated).

What it does: buys when the close is above the cloud, the cloud ahead is green, the conversion line is above the base
line and the lagging span is above both the price and the cloud of 26 candles ago. It sells when the lagging span falls
below that price or cloud, when the close is back inside the cloud, or when it falls below the base line.

Source: https://in.tradingview.com/script/no9I8a7J-Ichimoku-4H-crypto-strategy-LONG-ONLY by csuranto (TradingView, open-source script)
(Mar 1, 2022): a 4-hour crypto trend rule; no results claimed.
Written by TradingAgentStack on 2026-12-24 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): standard Ichimoku periods 9/26/52 with a 26-candle shift (the page lists none); a stop 2 ATR(14)
below the signal close (the page states none). Long only, 1x, the Lab's sizing.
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


class TASIchimokuFourRulesLong4h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 200

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        h, l, c = df["high"], df["low"], df["close"]
        conv = (h.rolling(9).max() + l.rolling(9).min()) / 2
        base = (h.rolling(26).max() + l.rolling(26).min()) / 2
        a_raw = (conv + base) / 2
        b_raw = (h.rolling(52).max() + l.rolling(52).min()) / 2
        a, b = a_raw.shift(26), b_raw.shift(26)          # the cloud drawn under today's candle
        top = concat([a, b], axis=1).max(axis=1)
        bot = concat([a, b], axis=1).min(axis=1)
        lag_ok = (c > c.shift(26)) & (c > top.shift(26))  # the lagging span (today's close drawn 26 back)
        df["sig_long"] = (c > top) & (a_raw > b_raw) & (conv > base) & lag_ok
        df["out"] = (~lag_ok) | (c < top) | (c < base)
        df["sl_long"] = c - 2 * _atr(df, 14)
        df["sl_short"] = 0.0
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_long"] = (dataframe["sig_long"] & (dataframe["volume"] > 0)).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out"].astype(int)
        return dataframe
