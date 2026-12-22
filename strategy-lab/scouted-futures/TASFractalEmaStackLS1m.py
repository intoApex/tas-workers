"""Williams fractal pullback inside a 20/50/100 EMA stack on 1-minute candles, long and short (Trade Pro's "easy 1 minute
scalping strategy", restated).

What it does: in an uptrend stack (EMA 20 above EMA 50 above EMA 100), a confirmed down fractal (a low lower than the two
candles on each side) whose candle pulled back to the 20 EMA without reaching the 100 EMA goes long. The stop is the 50 EMA,
or the 100 EMA if that pullback went below the 50; the target is 1.5 times the risk. Short is the mirror image.

Source: the YouTube video "Easy 1 Minute Scalping Trading Strategy | Simple But Effective" by Trade Pro (date not shown),
rules as restated at https://traderssecondbrain.com/strategies/williams-fractal-ema-1-minute-bitcoin (Trader's Second
Brain), whose replay on Bitcoin spot lost almost everything; the video calls it simple but effective.
Written by TradingAgentStack on 2026-12-22 from that public description; any difference from theirs is ours.
Assumptions: the standard 5-candle Williams fractal (2 candles each side), acted on when it is confirmed, 2 candles later;
"pulled back" means the fractal candle's low reached the 20 EMA while staying above the 100 EMA (mirror for shorts); the stop
level is read on the signal candle. 1x leverage with the Lab's sizing (5 open trades, equal stakes). A trade whose stop ends
up on the wrong side of its entry price is closed at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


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


class TASFractalEmaStackLS1m(_RangeExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1m"
    can_short = True
    R_TARGET = 1.5
    TARGET_TAG = "target_1_5r"
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 300

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        lo = df["low"]
        hi = df["high"]
        e20 = c.ewm(span=20, adjust=False).mean()
        e50 = c.ewm(span=50, adjust=False).mean()
        e100 = c.ewm(span=100, adjust=False).mean()
        l2, h2 = lo.shift(2), hi.shift(2)
        down_fractal = (l2 < lo.shift(4)) & (l2 < lo.shift(3)) & (l2 < lo.shift(1)) & (l2 < lo)
        up_fractal = (h2 > hi.shift(4)) & (h2 > hi.shift(3)) & (h2 > hi.shift(1)) & (h2 > hi)
        stack_up = (e20 > e50) & (e50 > e100)
        stack_dn = (e20 < e50) & (e50 < e100)
        pull_l = (l2 <= e20.shift(2)) & (l2 > e100.shift(2))
        pull_s = (h2 >= e20.shift(2)) & (h2 < e100.shift(2))
        df["sig_long"] = stack_up & down_fractal & pull_l
        df["sig_short"] = stack_dn & up_fractal & pull_s
        df["sl_long"] = e50.where(l2 >= e50.shift(2), e100)
        df["sl_short"] = e50.where(h2 <= e50.shift(2), e100)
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
