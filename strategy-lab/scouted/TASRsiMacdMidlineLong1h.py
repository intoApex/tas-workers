"""RSI and MACD agreeing around the RSI midline, 1-hour candles, long only, 3% target and 1.5% stop (agrothe's
TradingView "RSI + MACD Long-Only Strategy", restated).

What it does: buys when RSI(14) crosses above 50 while the MACD line is above its signal line, or when the MACD line
crosses above its signal line while RSI(14) is at or above 50. Sells when RSI crosses back below 50, or when the MACD
line crosses below its signal line with the histogram at or below zero. A 3% target and a 1.5% stop from the entry.

Source: https://www.tradingview.com/script/m99D8MgQ-RSI-MACD-Long-Only-Strategy by agrothe (Aug 8, 2025): an
open-source long-only script evaluated on closed bars; no results claimed ("varies by symbol/timeframe").
Written by TradingAgentStack on 2026-12-28 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): RSI 14 with Wilder's smoothing and MACD 12/26/9 (the usual values; the page lists
the inputs without their defaults); the optional filters (MACD above zero, EMA trend, oversold context) left off; 1-hour
candles (the page names no timeframe). The midline 50, the 3% target and the 1.5% stop are the page's defaults. The Lab's
20 coins and sizing (5 open trades, equal stakes).
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class TASRsiMacdMidlineLong1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 0.03}
    stoploss = -0.015
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 200

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        df["rsi"] = _rsi(c, 14)
        df["macd"] = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
        df["macd_sig"] = df["macd"].ewm(span=9, adjust=False).mean()
        df["hist"] = df["macd"] - df["macd_sig"]
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        rsi_up = (df["rsi"] > 50) & (df["rsi"].shift(1) <= 50)
        macd_up = (df["macd"] > df["macd_sig"]) & (df["macd"].shift(1) <= df["macd_sig"].shift(1))
        a = rsi_up & (df["macd"] > df["macd_sig"])
        b = macd_up & (df["rsi"] >= 50)
        df["enter_long"] = ((a | b) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        rsi_dn = (df["rsi"] < 50) & (df["rsi"].shift(1) >= 50)
        macd_dn = (df["macd"] < df["macd_sig"]) & (df["macd"].shift(1) >= df["macd_sig"].shift(1)) & (df["hist"] <= 0)
        df["exit_long"] = (rsi_dn | macd_dn).astype(int)
        return df
