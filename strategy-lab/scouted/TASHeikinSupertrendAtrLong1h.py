"""Heikin Ashi turn with Supertrend agreement, long only, 1.5 ATR stop and 3 ATR target (the "Heiken Ashi + Super Trend
Reversal" strategy on TradingView, restated).

What it does: buys when the Heikin Ashi candle turns green (the one before was red) while the Supertrend is in an
uptrend. The stop is 1.5 ATR under the entry and the target 3 ATR over it; it also sells when the Heikin Ashi candle is red
and the Supertrend has turned down.

Source: https://in.tradingview.com/script/7D57WD1f-Heiken-Ashi-ATR-Strategy (author not shown on the page): a Heikin
Ashi and Supertrend reversal system for 1h, 4h and daily charts with a 1:2 risk-to-reward.
Written by TradingAgentStack on 2026-12-29 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): ATR(14) with Wilder's smoothing for the stop and target, taken on the signal candle;
Supertrend ATR 10 x3 on hl2 (the usual values); 1-hour candles (the first of the three suggested); entry on the candle
that turns green while the Supertrend is already up or turns up; the Lab's 20 coins on spot.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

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


def _supertrend_dir(df: DataFrame, n: int = 10, mult: float = 3.0) -> Series:
    """Supertrend direction as TradingView draws it: 1 in an uptrend, -1 in a downtrend."""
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
    return Series(d, index=df.index)


def _heikin_green(df: DataFrame) -> Series:
    """True where the Heikin Ashi candle is green (its close above its open)."""
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    hc = (o + h + l + c) / 4
    ho = np.empty(len(c))
    if len(c):
        ho[0] = (o[0] + c[0]) / 2
    for i in range(1, len(c)):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2
    return Series(hc > ho, index=df.index)


class TASHeikinSupertrendAtrLong1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the real stop is custom_stoploss: 1.5 ATR under the entry
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 150

    def bot_start(self, **kwargs) -> None:
        self._atr_at = {}

    def _a(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._atr_at:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if len(df) == 0:
                return None
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(minutes=timeframe_to_minutes(self.timeframe))]
            if len(sig) == 0:
                return None
            v = float(sig["atr"].iloc[0])
            if not v > 0:
                return None
            self._atr_at[key] = v
        return self._atr_at[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        a = self._a(pair, trade)
        if a is None:
            return None
        return stoploss_from_absolute(trade.open_rate - 1.5 * a, current_rate, is_short=False, leverage=trade.leverage)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        a = self._a(pair, trade)
        if a is not None and current_rate >= trade.open_rate + 3 * a:
            return "target_3atr"
        return None

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        g = _heikin_green(df)
        d = _supertrend_dir(df, 10, 3.0)
        df["atr"] = _atr(df, 14)
        df["ha_turn_green"] = g & ~g.shift(1, fill_value=True)
        df["ha_red"] = ~g
        df["st_up"] = d == 1
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["ha_turn_green"] & df["st_up"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = (df["ha_red"] & ~df["st_up"]).astype(int)
        return df
