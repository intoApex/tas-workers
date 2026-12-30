"""The first 5-minute candle of the New York stock session against the 12 EMA: long if it closes above, short if below, stop
trailed to each closed candle's low (high), out before the stock close, 5-minute candles (Saad Ferdi's re-test of a viral
short-video rule, restated for crypto perpetuals).

What it does: on the 09:30-09:35 New York candle, a close above the 12 EMA goes long at the next candle and a close below
goes short. The stop starts at the other end of that signal candle and then moves, after every closed candle, to that
candle's low (high for shorts), only ever in the trade's favour. Anything still open is closed after the 15:55 candle.
One trade a day per coin.

Source: https://www.mql5.com/en/blogs/post/780027 by Saad Ferdi (MQL5 blog, Nov 12, 2026): on Nasdaq futures, profit
factor 1.11 after costs for 2019-2026 but 0.88 for 2010-2018.
Written by TradingAgentStack on 2026-12-30 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the rule moved from Nasdaq futures to the Lab's 20 USDT perpetuals, which trade all day,
with New York stock-session times kept (daylight saving followed); weekends skipped as in the stock market; the exit fires
on the 15:55 candle's close; 1x leverage and the Lab's sizing instead of one contract. The 12 EMA, the stop and the trail
are as Saad Ferdi fixed them.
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



class TASNyFirstCandleEma12LS5m(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 100

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        done = df.loc[df["date"] <= current_time - timedelta(minutes=5)]
        if len(done) == 0:
            return None
        last = done.iloc[-1]
        level = float(last["high"] if trade.is_short else last["low"])
        if trade.is_short and level <= current_rate:
            return None
        if not trade.is_short and level >= current_rate:
            return None
        return stoploss_from_absolute(level, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        e12 = c.ewm(span=12, adjust=False).mean()
        ny = df["date"].dt.tz_convert("America/New_York")
        hm = ny.dt.hour * 60 + ny.dt.minute
        weekday = ny.dt.dayofweek < 5
        first = weekday & (hm == 9 * 60 + 30)
        df["sig_long"] = first & (c > e12)
        df["sig_short"] = first & (c < e12)
        df["day_end"] = weekday & (hm == 15 * 60 + 55)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["day_end"].astype(int)
        dataframe["exit_short"] = dataframe["day_end"].astype(int)
        return dataframe
