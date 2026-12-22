"""Daily momentum with a weekly 20 EMA filter and a swing-high trailing stop, long only (ZenAndTheArtOfTrading's "Bitcoin
Momentum Strategy", restated).

What it does: buys when the close is above the weekly 20 EMA and the market is not in "caution". Caution means the drop
from the 7-day swing high to today's low is more than 1.5 ATR(5), or the daily close is under the daily 20 EMA. The exit is
a trailing stop 1 ATR(5) under the 7-day swing high (0.2 ATR while in caution), raised but never lowered while the trade is
open; a daily close under it sells at the next open. Long only, no leverage, no target.

Source: https://www.tradingview.com/script/Tce7SnL7-Bitcoin-Momentum-Strategy/ by ZenAndTheArtOfTrading (Mar 12, 2024,
updated Nov 9, 2024), an open-source Pine strategy; its author says its edge is a much smaller drawdown than holding.
Written by TradingAgentStack on 2026-12-22 from that public description; any difference from theirs is ours.
Assumptions: daily candles for the signal; the weekly 20 EMA built from the daily closes of finished weeks (Sunday's close
ends a Binance week), since the Lab has no weekly candles; the Lab's 20 coins and sizing (5 open trades, equal stakes)
instead of Bitcoin alone.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


class TASSwingTrailMomentum1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the trailing one in custom_exit, checked on daily closes
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 200  # 20 weeks of daily candles for the weekly EMA, plus room

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        week_end = df["date"].dt.dayofweek == 6
        wk = c.where(week_end).dropna().ewm(span=20, adjust=False).mean()
        df["w_ema"] = wk.reindex(df.index).ffill()
        df["d_ema"] = c.ewm(span=20, adjust=False).mean()
        a = _atr(df, 5)
        swing = df["high"].rolling(7).max()
        caution = ((swing - df["low"]) > 1.5 * a) | (c < df["d_ema"])
        df["caution"] = caution
        df["trail"] = swing - a.where(~caution, 0.2 * a)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = ((df["close"] > df["w_ema"]) & ~df["caution"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        held = df.loc[df["date"] >= trade.open_date_utc]  # daily candles closed since the entry (the entry day included)
        if len(held) == 0:
            return None
        stop = float(held["trail"].cummax().iloc[-1])  # raised, never lowered
        if float(held["close"].iloc[-1]) < stop:
            return "trailing_swing_stop"
        return None
