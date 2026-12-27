"""RSI under 30 at the lower Bollinger Band, 1-hour candles, long only, out at RSI 70 or the upper band, 2% stop.

What it does: buys when RSI(14) is under 30 and the close is under the lower Bollinger Band (20, 2) plus 1%. It sells when
RSI goes over 70 or the close goes over the upper band, or at a 2% loss.

Source: https://dev.to/marketmastersai/algorithmic-trading-in-crypto-a-simple-python-mean-reversion-strategy-that-works-1bk5
by Market Masters (dev.to, March 29, year not shown): a BTC/USDT 1h mean-reversion rule; they report 187 trades and
+42% on BTC in 2025.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions: none of the settings are ours. We follow the article's prose, which also exits at the upper band; its code
sample exits only on RSI 70 or the stop. 1x on spot with the Lab's sizing and 20 coins instead of three.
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


class TASRsiThirtyBbLowerDip1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no fixed target: the exits are RSI 70 and the upper band
    stoploss = -0.02
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 100

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mid = c.rolling(20).mean()
        sd = c.rolling(20).std(ddof=0)
        r = _rsi(c, 14)
        df["sig_long"] = (r < 30) & (c < (mid - 2 * sd) * 1.01)
        df["out_long"] = (r > 70) | (c > mid + 2 * sd)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out_long"].astype(int)
        return dataframe
