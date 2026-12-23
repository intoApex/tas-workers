"""Donchian 20/10 close breakout above the 200 EMA with an 8% close-based trailing stop, 4-hour candles, long only.

What it does: buys when a candle closes above the highest close of the 20 candles before it and above the 200 EMA. It
sells when the close is the lowest of the last 10 candles, or when the close falls 8% below the highest close since entry.

Source: https://github.com/Ousnik-Pradhan/btc-donchian-breakout-strategy (original_strategy.txt) by Ousnik-Pradhan (Nov 2026), who reports
313% from 2020 to Nov 2026 on BTC with a 22.6% worst drop and 262 trades in their own sandbox run.
Written by TradingAgentStack on 2026-12-23 from that public description; any difference from theirs is ours.
Assumptions: the Lab's 20 coins and sizing (5 open trades, equal stakes) instead of 1% ATR risk sizing; the 15% equity
circuit breaker is left out (it works on one account, not one coin of 20); fills at the next candle's open, as the Lab
fills every bot, instead of at the signal close; the 8% trail is the only stop, as in the source (a -99% placeholder).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy


def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()


class TASDonchianCloseTrail4h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = False
    TRAIL = 0.92
    minimal_roi = {"0": 100.0}  # no take profit
    stoploss = -0.99            # the 8% close-based trail in custom_exit is the stop
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 400

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        c = dataframe["close"]
        dataframe["sig_long"] = (c > c.shift(1).rolling(20).max()) & (c > _ema(c, 200))
        dataframe["out"] = c <= c.rolling(10).min()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_long"] = (dataframe["sig_long"] & (dataframe["volume"] > 0)).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out"].astype(int)
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        closes = df.loc[df["date"] >= trade.open_date_utc, "close"].to_numpy()
        if len(closes) == 0:
            return None
        peak = max(float(trade.open_rate), float(closes.max()))
        if float(closes[-1]) <= self.TRAIL * peak:
            return "trail_8pct_close"
        return None
