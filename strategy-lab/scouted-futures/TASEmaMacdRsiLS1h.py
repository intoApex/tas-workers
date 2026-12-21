"""Trend, MACD cross and RSI band together, 1h, long and short, with a 3% target and a 1.5% stop.

What it does: goes long when EMA 50 is above EMA 200, the MACD line (12, 26, 9) crosses above its signal line and RSI(14)
is between 45 and 70; goes short when EMA 50 is below EMA 200, the MACD line crosses below its signal line and RSI(14) is
between 30 and 55. Each trade ends at +3% (take-profit) or -1.5% (stop) from the entry price. No exit signal.

Source: https://www.tradingview.com/script/YUB9WqZQ-1EMA-1MACD-1RSI-Crypto-Strategy-AB-092/ by abbhardwaj092 (Jul 31,
2025), an open-source TradingView strategy that suggests 1H for BTC, ETH and SOL; the description makes no performance
claim. Its defaults: 3% take-profit, 1.5% stop.
Written by TradingAgentStack on 2026-12-21 from that public description, not from its code; any difference from theirs
is ours.
Assumptions: 1x (the script states no leverage); the Lab's 20 coins on 1h, not only the three it names; the RSI bands
include their ends (45 and 70, 30 and 55).
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class TASEmaMacdRsiLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 0.03}   # the script's 3% take-profit (1x, so price and profit move together)
    stoploss = -0.015           # the script's 1.5% stop
    trailing_stop = False
    use_exit_signal = False
    process_only_new_candles = True
    startup_candle_count = 500  # EMA 200 settles within a few hundred hourly candles

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return 1.0

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        c = dataframe["close"]
        dataframe["ema50"] = c.ewm(span=50, adjust=False).mean()
        dataframe["ema200"] = c.ewm(span=200, adjust=False).mean()
        macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
        dataframe["macd"] = macd
        dataframe["signal"] = macd.ewm(span=9, adjust=False).mean()
        dataframe["rsi"] = _rsi(c, 14)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        m, s, r = df["macd"], df["signal"], df["rsi"]
        cross_up = (m > s) & (m.shift(1) <= s.shift(1))
        cross_dn = (m < s) & (m.shift(1) >= s.shift(1))
        live = df["volume"] > 0
        df["enter_long"] = ((df["ema50"] > df["ema200"]) & cross_up & (r >= 45) & (r <= 70) & live).astype(int)
        df["enter_short"] = ((df["ema50"] < df["ema200"]) & cross_dn & (r >= 30) & (r <= 55) & live).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
