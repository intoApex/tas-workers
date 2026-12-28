"""Buy above the day's VWAP after a dip under the lower Bollinger band, only while the 50 EMA is above the 200 EMA,
1-hour candles, long only, 1% stop (SoftKill21's TradingView "Long only strategy VWAP with BB and Golden Cross", restated).

What it does: buys when the 50 EMA is above the 200 EMA, the close is above the day's VWAP, and the low went under the
lower Bollinger band (20, 2) on any of the last 10 candles. Sells when a candle closes above the upper band. Stop 1%
under the entry.

Source: https://www.tradingview.com/script/6pBOpP3o-Long-only-strategy-VWAP-with-BB-and-Golden-Cross-EMA50-200 by SoftKill21
(Nov 1, 2020): open-source, "mainly designed for stock markets", for 1h and up; no results claimed.
Written by TradingAgentStack on 2026-12-28 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Bollinger 20 and 2 (the page gives no values); the VWAP restarts each UTC day
(crypto has no session; the page doesn't say); a dip means the candle's low under the lower band; 1-hour candles (the
page says 1h and up). The 1% stop is the page's default. The Lab's 20 coins and sizing (5 open trades, equal stakes).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASVwapBbDipGoldenCrossLong1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.01
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 400

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        df["ema50"] = c.ewm(span=50, adjust=False).mean()
        df["ema200"] = c.ewm(span=200, adjust=False).mean()
        mid = c.rolling(20).mean()
        sd = c.rolling(20).std(ddof=0)
        df["bb_up"] = mid + 2 * sd
        df["bb_lo"] = mid - 2 * sd
        day = df["date"].dt.floor("D")
        tp = (df["high"] + df["low"] + df["close"]) / 3
        pv = (tp * df["volume"]).groupby(day).cumsum()
        vv = df["volume"].groupby(day).cumsum()
        df["vwap"] = pv / vv
        df["dip10"] = (df["low"] < df["bb_lo"]).astype(float).rolling(10).max()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        cond = (df["ema50"] > df["ema200"]) & (df["close"] > df["vwap"]) & (df["dip10"] > 0)
        df["enter_long"] = (cond & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] > dataframe["bb_up"]).astype(int)
        return dataframe
