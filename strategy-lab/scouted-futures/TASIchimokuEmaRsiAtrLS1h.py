"""Ichimoku TK cross with a 200 EMA, the cloud, Chikou and RSI 55/45, 1-hour candles, long and short, 2 ATR trail, 3 ATR target.

What it does: goes long when the Tenkan (9) crosses above the Kijun (26) while the close is above the 200 EMA and above
the cloud, RSI(14) is over 55 and the close is above the close of 26 candles back (the Chikou check); short is the
mirror with RSI under 45. A long ends when the close falls below the cloud, the Tenkan crosses back below the Kijun, price
reaches 3 ATR(14) above entry, or a stop 2 ATR behind the best price since entry is hit. Shorts the mirror.

Source: https://de.tradingview.com/script/jmEkrmaT-Ichimoku-EMA-RSI-Enhanced/ (TradingView, open-source, author and date
not shown on the page as read): an Ichimoku, EMA 200 and RSI system for 1H to daily; no results claimed.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the 2 ATR trail measured from the best price since entry, with the ATR of the
signal candle (the page doesn't say); its 3-candle gap between trades is left out; 1h of the page's 1H, 4H and daily.
Ichimoku 9/26/52/26, EMA 200, RSI 14 at 55/45, ATR 14 and the 2/3 multipliers are the author's. 1x leverage, the Lab's sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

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


def _mid(df: DataFrame, n: int) -> Series:
    return (df["high"].rolling(n).max() + df["low"].rolling(n).min()) / 2


class TASIchimokuEmaRsiAtrLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # the 3 ATR target is in custom_exit
    stoploss = -0.99            # the working stop is the 2 ATR trail in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 400

    def bot_start(self, **kwargs) -> None:
        self._atr_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        tenkan = _mid(df, 9)
        kijun = _mid(df, 26)
        span_a = ((tenkan + kijun) / 2).shift(26)   # the cloud drawn at this candle, computed 26 candles ago
        span_b = _mid(df, 52).shift(26)
        top = concat([span_a, span_b], axis=1).max(axis=1)
        bot = concat([span_a, span_b], axis=1).min(axis=1)
        e200 = _ema(c, 200)
        r = _rsi(c, 14)
        tk_up = (tenkan > kijun) & (tenkan.shift(1) <= kijun.shift(1))
        tk_dn = (tenkan < kijun) & (tenkan.shift(1) >= kijun.shift(1))
        df["sig_long"] = tk_up & (c > e200) & (c > top) & (r > 55) & (c > c.shift(26))
        df["sig_short"] = tk_dn & (c < e200) & (c < bot) & (r < 45) & (c < c.shift(26))
        df["out_long"] = (c < bot) | tk_dn
        df["out_short"] = (c > top) | tk_up
        df["atr"] = _atr(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out_long"].astype(int)
        dataframe["exit_short"] = dataframe["out_short"].astype(int)
        return dataframe

    def _atr_of(self, pair, trade):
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
        a = self._atr_of(pair, trade)
        if a is None:
            return None
        if trade.is_short:
            s = (trade.min_rate or trade.open_rate) + 2 * a
        else:
            s = (trade.max_rate or trade.open_rate) - 2 * a
        return stoploss_from_absolute(s, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        a = self._atr_of(pair, trade)
        if a is None:
            return None
        if trade.is_short and current_rate <= trade.open_rate - 3 * a:
            return "target_3atr"
        if not trade.is_short and current_rate >= trade.open_rate + 3 * a:
            return "target_3atr"
        return None
