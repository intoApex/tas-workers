"""False break of the first 4-hour candle of the New York day, traded on 5-minute candles, long and short (Data Trader's
"5 minute scalping strategy", restated).

What it does: marks the high and low of the first 4 hours of the New York day (00:00 to 04:00 New York time). After that,
when a 5-minute candle closes outside the range and the next one closes back inside, it trades the other way: short after
a false break of the high, long after a false break of the low. The stop is the extreme of the breakout move, the target 2
times the risk. Signals only on the day of the range.

Source: the YouTube video "The BEST 5 Minute Scalping Strategy Ever (Simple and Proven)" by Data Trader (date not shown),
rules as restated at https://traderssecondbrain.com/strategies/first-4-hour-candle-false-break-5-minute (Trader's Second
Brain), whose own replay on Bitcoin spot lost money (profit factor 0.59 over 3 years); the video calls it simple and proven.
Written by TradingAgentStack on 2026-12-22 from that public description; any difference from theirs is ours.
Assumptions: the New York day starts at midnight New York time; the breakout extreme is the highest high (lowest low) since
the range closed, up to the signal candle; 1x leverage with the Lab's sizing (5 open trades, equal stakes). A trade whose
stop ends up on the wrong side of its entry price is closed at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute

NY = "America/New_York"


class _RangeExits:
    """Stop at the level fixed on the signal candle, target R_TARGET times the risk from the entry price. Not a strategy
    itself (it doesn't inherit IStrategy)."""
    R_TARGET = 2.0
    TARGET_TAG = "target_2r"

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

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
        if trade.is_short and current_rate <= e - self.R_TARGET * risk:
            return self.TARGET_TAG
        if not trade.is_short and current_rate >= e + self.R_TARGET * risk:
            return self.TARGET_TAG
        return None


class TASFirstCandleFalseBreakLS5m(_RangeExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    R_TARGET = 2.0
    TARGET_TAG = "target_2r"
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 400

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        t = df["date"].dt.tz_convert(NY)
        day = t.dt.normalize()
        in_range = t.dt.hour < 4
        after = ~in_range
        df["r_hi"] = df["high"].where(in_range).groupby(day).cummax().groupby(day).ffill()
        df["r_lo"] = df["low"].where(in_range).groupby(day).cummin().groupby(day).ffill()
        ext_hi = df["high"].where(after).groupby(day).cummax()
        ext_lo = df["low"].where(after).groupby(day).cummin()
        same = (day == day.shift(1)) & after.shift(1, fill_value=False) & after
        inside = (df["close"] <= df["r_hi"]) & (df["close"] >= df["r_lo"])
        df["sig_short"] = same & (df["close"].shift(1) > df["r_hi"].shift(1)) & inside
        df["sig_long"] = same & (df["close"].shift(1) < df["r_lo"].shift(1)) & inside
        df["sl_short"] = ext_hi
        df["sl_long"] = ext_lo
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
