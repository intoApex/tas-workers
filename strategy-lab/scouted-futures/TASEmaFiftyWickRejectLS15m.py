"""50 EMA wick rejection in the 200 EMA trend, 15-minute candles, long and short, 1 ATR stop, 1.5R target.

What it does: with the close above the 200 EMA, a candle whose low pokes below the 50 EMA but closes above it, followed by a
candle that stays wholly above it, opens a long. With the close below the 200 EMA, a candle whose high pokes above the 50
EMA but closes below it, followed by one wholly below, opens a short. The stop is 1 ATR(14) from the signal close and the
target 1.5 times the risk.

Source: Trade Pro (YouTube), as tested by Quant Factory, https://medium.com/quant-factory/backtesting-popular-youtube-strategies-4-4afcc120b916
(date not shown): a 50 EMA wick-rejection rule on EURUSD 15m; their one-year test lost 5.2%.
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): exponential averages of 15-minute candles (the write-up's "day" labels are
unclear); "the next candle is above it" read as its low above the 50 EMA; the stop measured from the signal close; crypto
instead of EURUSD; 1x leverage, the Lab's sizing.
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


class TASEmaFiftyWickRejectLS15m(_SignalLevels, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = True
    R_TARGET = 1.5
    minimal_roi = {"0": 100.0}  # the 1.5R target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # custom_exit needs it on; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 400

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c, h, l = df["close"], df["high"], df["low"]
        e50, e200 = _ema(c, 50), _ema(c, 200)
        wick_up = (l.shift(1) < e50.shift(1)) & (c.shift(1) > e50.shift(1))
        wick_dn = (h.shift(1) > e50.shift(1)) & (c.shift(1) < e50.shift(1))
        df["sig_long"] = wick_up & (l > e50) & (c > e200)
        df["sig_short"] = wick_dn & (h < e50) & (c < e200)
        a = _atr(df, 14)
        df["sl_long"] = c - a
        df["sl_short"] = c + a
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
