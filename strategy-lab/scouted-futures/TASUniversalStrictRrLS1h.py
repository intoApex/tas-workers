"""Trend pullback to the 21 EMA with a strict reward-to-risk check, hourly candles, long and short (the "Crypto 1H
[Universal - Strict + R:R]" script on TradingView, restated).

What it does: trades only with the 50 EMA (price on its side and the EMA sloping that way). After price touches the 21 EMA,
it waits up to 3 candles for a candle that closes back past the 21 EMA in the trend's direction, with a body of at least
0.15% of price, during the London and New York hours. The stop goes under the lowest low of the last 5 candles (over the
highest high for shorts) with a small ATR buffer; the target is the highest high of the last 24 candles (lowest low for
shorts). A setup whose target is less than 2 times the risk is skipped.

Source: https://in.tradingview.com/script/eKD9Xxl1-Crypto-1H-Universal-Strict-R-R by ObiWan-Satoshi (TradingView, Jan 13):
a 1h trend-pullback system that filters out setups below 1:2 reward to risk; no results claimed.
Written by TradingAgentStack on 2026-12-30 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): "sloping" is the 50 EMA above (below) its value 3 candles earlier; the trigger candle
closes past the 21 EMA in the trend's direction and is green for longs, red for shorts (the page names "candle shape" without a
rule); the touch counts on the trigger candle or any of the 3 before it; London and New York hours read as 07:00 to 21:00 UTC;
the ATR buffer is 0.2 ATR(14). 1x leverage, the Lab's 20 coins and sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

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



class TASUniversalStrictRrLS1h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 200

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c, o, h, l = df["close"], df["open"], df["high"], df["low"]
        e50 = c.ewm(span=50, adjust=False).mean()
        e21 = c.ewm(span=21, adjust=False).mean()
        a = _atr(df, 14)
        up = (c > e50) & (e50 > e50.shift(3))
        dn = (c < e50) & (e50 < e50.shift(3))
        touch_l = (l <= e21).astype(int).rolling(4).max() > 0
        touch_h = (h >= e21).astype(int).rolling(4).max() > 0
        body = (c - o).abs() >= 0.0015 * c
        hour = df["date"].dt.hour
        session = (hour >= 7) & (hour <= 20)
        sl_l = l.rolling(5).min() - 0.2 * a
        sl_s = h.rolling(5).max() + 0.2 * a
        tp_l = h.rolling(24).max()
        tp_s = l.rolling(24).min()
        rr_l = (tp_l - c) >= 2.0 * (c - sl_l)
        rr_s = (c - tp_s) >= 2.0 * (sl_s - c)
        df["sig_long"] = up & touch_l & (c > e21) & (c > o) & body & session & rr_l & (c > sl_l)
        df["sig_short"] = dn & touch_h & (c < e21) & (c < o) & body & session & rr_s & (c < sl_s)
        df["sl_long"], df["sl_short"] = sl_l, sl_s
        df["tp_long"], df["tp_short"] = tp_l, tp_s
        return df

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        r = super().custom_exit(pair, trade, current_time, current_rate, current_profit, **kwargs)
        if r:
            return r
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        sig = df.loc[df["date"] == trade.open_date_utc - timedelta(hours=1)]
        if len(sig) == 0:
            return None
        tp = float(sig["tp_short" if trade.is_short else "tp_long"].iloc[0])
        if trade.is_short and current_rate <= tp:
            return "target"
        if not trade.is_short and current_rate >= tp:
            return "target"
        return None

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
