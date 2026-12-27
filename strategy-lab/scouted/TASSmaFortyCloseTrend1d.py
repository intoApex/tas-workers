"""Daily close above the 40-day SMA: hold; close below it: out. Long only, daily candles, with a 2 ATR stop of ours.

What it does: buys when the daily close crosses above its 40-day simple moving average and sells when a daily close
crosses back below it (filled at the next day's open, as the author does). The stop, 2 ATR(14) under the signal close,
is ours: the source has none.

Source: https://notp1ssed.github.io/portfolio/assets/docs/002_TrendFollowing_Strategy_bitcoin.html by Rui Carvalho
Caseiro (March 17, 2026): a BTCUSDT daily moving-average trend filter; out of sample (2023 to Feb 2026, 0.2% costs) they
report 56.8% a year against 55.9% for holding, with half the drawdown, over 36 trades.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the 2 ATR(14) stop from the signal close; 20 coins instead of Bitcoin alone; the
Lab's sizing (5 open trades) instead of the whole account. The 40-day length is the author's own pick.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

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


class _SignalStop:
    """Stop at the level fixed on the signal candle (column sl_long). Not a strategy itself."""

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
            v = float(sig["sl_long"].iloc[0])
            if not v > 0:
                return None
            self._sl_at[key] = v
        return self._sl_at[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        s = self._stop(pair, trade)
        if s is None:
            return None
        return stoploss_from_absolute(s, current_rate, is_short=trade.is_short, leverage=trade.leverage)


class TASSmaFortyCloseTrend1d(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no target: the exit is the close back under the SMA
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 80

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        sma = c.rolling(40).mean()
        above = c > sma
        df["sig_long"] = above & ~above.shift(1, fill_value=True)
        df["out_long"] = ~above & above.shift(1, fill_value=False)
        df["sl_long"] = c - 2 * _atr(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out_long"].astype(int)
        return dataframe
