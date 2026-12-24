"""10/30 EMA pullback with a new Heikin Ashi candle, in the 4-hour trend, hourly candles, long and short, stop at the swing
and a 2R target (Trader DNA's video, as Trader's Second Brain restates it).

What it does: goes long when the 10 EMA is above the 30 EMA on both the hourly and the 4-hour chart, the candle's low
touched the 10 EMA while the close stayed above the 30 EMA, and the Heikin Ashi candle turned green after a red one.
Short is the mirror. The stop is the lowest low (highest high) of the last 10 candles, the target 2 times the risk.

Source: https://traderssecondbrain.com/strategies/ema-heiken-ashi-pullback-trend by Trader DNA (YouTube), restated by Trader's Second Brain
(page read 2026-12-24): the restatement's 3-year test on Micro Nasdaq futures made money (40% of about 1,743 trades won).
Written by TradingAgentStack on 2026-12-24 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 4-hour as the higher timeframe and hourly as the trading one; the bounce as a touch of the 10 EMA
with a close above the 30 EMA (below for shorts); the swing as the last 10 candles; the 2R target is the restatement's,
not the video's. 1x leverage, the Lab's sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, informative, stoploss_from_absolute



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


class TASEmaHeikinAshiPullbackLS1h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    R_TARGET = 2.0
    TARGET_TAG = "target_2r"
    minimal_roi = {"0": 100.0}  # the target is in custom_exit
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 400

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    @informative("4h")
    def populate_indicators_4h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        c = dataframe["close"]
        dataframe["up"] = (c.ewm(span=10, adjust=False).mean() > c.ewm(span=30, adjust=False).mean()).astype(int)
        return dataframe

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        o, h, l, c = df["open"], df["high"], df["low"], df["close"]
        e10 = c.ewm(span=10, adjust=False).mean()
        e30 = c.ewm(span=30, adjust=False).mean()
        ha_c = (o + h + l + c) / 4
        hc = ha_c.to_numpy(dtype=float, copy=True)
        ho = hc.copy()
        ov = o.to_numpy(dtype=float)
        cv = c.to_numpy(dtype=float)
        ho[0] = (ov[0] + cv[0]) / 2
        for i in range(1, len(ho)):
            ho[i] = (ho[i - 1] + hc[i - 1]) / 2
        green = Series(hc > ho, index=df.index)
        red = Series(hc < ho, index=df.index)
        up4 = df["up_4h"].fillna(-1)
        df["sig_long"] = (e10 > e30) & (up4 == 1) & (l <= e10) & (c > e30) & green & red.shift(1, fill_value=False)
        df["sig_short"] = (e10 < e30) & (up4 == 0) & (h >= e10) & (c < e30) & red & green.shift(1, fill_value=False)
        df["sl_long"] = l.rolling(10).min()
        df["sl_short"] = h.rolling(10).max()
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
