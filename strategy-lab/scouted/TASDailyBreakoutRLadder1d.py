"""Daily trend breakout with an R-ladder trailing stop, long only (Algonney's "Daily Trend Breakout + R-Ladder Trail" on
TradingView, restated).

What it does: on daily candles, while the 50 EMA is above the 200 EMA, buys when the close is above the 50 EMA and above
the highest high of the 5 previous candles. The first stop is 1.5 ATR(14) under the entry (that distance is 1R). Once price
has gone 1R in its favour the stop moves to the entry, and each further 1R raises it by another 1R. Also sells on a daily
close under the 20 EMA. No fixed target.

Source: https://www.tradingview.com/script/rnYfjVk4-Daily-Trend-Breakout-R-Ladder-Trail/ by Algonney (Nov 12, 2026):
reported +75% net on BTC, ETH, SOL, BNB and XRP perpetuals at 1x, 313 trades, profit factor 1.37, after fees.
Written by TradingAgentStack on 2026-12-29 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the Lab's 20 coins on spot instead of five perpetuals at 1x; ATR(14) with Wilder's
smoothing, taken on the signal candle; the ladder counts whole R steps from the highest price reached since entry; the
20 EMA exit is read on the closed daily candle.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
import math
from datetime import timedelta

from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


class TASDailyBreakoutRLadder1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the real stop is custom_stoploss: 1.5 ATR, then the R ladder
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 260

    R_ATR = 1.5

    def bot_start(self, **kwargs) -> None:
        self._r_at = {}

    def _risk(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._r_at:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if len(df) == 0:
                return None
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(minutes=timeframe_to_minutes(self.timeframe))]
            if len(sig) == 0:
                return None
            a = float(sig["atr"].iloc[0])
            if not a > 0:
                return None
            self._r_at[key] = self.R_ATR * a
        return self._r_at[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        r = self._risk(pair, trade)
        if r is None:
            return None
        e = trade.open_rate
        best = max(float(trade.max_rate or e), e)
        k = math.floor((best - e) / r)
        level = e - r if k < 1 else e + (k - 1) * r
        return stoploss_from_absolute(level, current_rate, is_short=False, leverage=trade.leverage)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        df["e20"] = c.ewm(span=20, adjust=False).mean()
        df["e50"] = c.ewm(span=50, adjust=False).mean()
        df["e200"] = c.ewm(span=200, adjust=False).mean()
        df["hh5"] = df["high"].shift(1).rolling(5).max()
        df["atr"] = _atr(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = ((df["e50"] > df["e200"]) & (df["close"] > df["e50"]) & (df["close"] > df["hh5"])
                            & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = (df["close"] < df["e20"]).astype(int)
        return df
