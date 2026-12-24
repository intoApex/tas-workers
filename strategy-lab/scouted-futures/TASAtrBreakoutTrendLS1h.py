"""20-candle channel breakout in the 200 SMA's direction, 2 ATR stop, out on a close through the opposite 20-candle channel,
hourly candles, long and short (Harshal_choudhari's "ATR Breakout Trend Strategy", restated).

What it does: goes long when the close crosses above the highest high of the 20 candles before it while above the 200
SMA, short on the mirror rule below the 200 SMA. The stop is 2 ATR(20, a simple average of true range) from the signal
close. A long exits on a close below the prior 20-candle low or on a short signal, and the mirror for shorts.

Source: https://www.tradingview.com/script/ANmKXWWJ/ by Harshal_choudhari (TradingView, open-source script)
(Sep 27 (year not shown)): developed on crypto perpetuals, 1-hour chart; no profit target by design.
Written by TradingAgentStack on 2026-12-24 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 1x leverage and the Lab's sizing (5 open trades, equal stakes) instead of 1% risk per trade; the
optional ATR trail is left off (its settings aren't stated); fills at the next candle's open.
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


class TASAtrBreakoutTrendLS1h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 400

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        h, l, c = df["high"], df["low"], df["close"]
        hh = h.shift(1).rolling(20).max()
        ll = l.shift(1).rolling(20).min()
        sma = c.rolling(200).mean()
        pc = c.shift(1)
        tr = concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
        atr = tr.rolling(20).mean()
        df["sig_long"] = (c > hh) & (pc <= hh.shift(1)) & (c > sma)
        df["sig_short"] = (c < ll) & (pc >= ll.shift(1)) & (c < sma)
        df["out_long"] = (c < ll) | df["sig_short"]
        df["out_short"] = (c > hh) | df["sig_long"]
        df["sl_long"] = c - 2 * atr
        df["sl_short"] = c + 2 * atr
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
