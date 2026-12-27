"""EMA 8/21 trend with MACD and RSI under 70, 15-minute candles, long only, 3% stop, 1% trail, stepped targets.

What it does: buys whenever the 8 EMA is above the 21 EMA, the MACD line (12/26) is above its 9-period signal and RSI(14)
is under 70. It sells at a 3% loss, through a 1% trailing stop once the trade is in profit, or at the targets: 5% at
once, 2.5% after 30 minutes, 1% after 60 minutes.

Source: https://dev.to/trendrider/how-i-built-a-profitable-crypto-trading-bot-with-freqtrade-and-bybit-5g6a by Gennady
(trendrider, dev.to, March 31, 2026): a Freqtrade bot on BTC, ETH and SOL; they report a 67.9% win rate in a 2025 backtest.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 15-minute candles (the post gives no timeframe); the trail as Freqtrade reads the
post's settings (1% behind the best price once in profit). The entry rule, the 3% stop and the target table are theirs.
There is no exit signal in the post, so none here. 1x on spot, the Lab's sizing and 20 coins.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy


def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class TASTrendRiderEmaMacd15m(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = False
    minimal_roi = {"0": 0.05, "30": 0.025, "60": 0.01}
    stoploss = -0.03
    trailing_stop = True
    trailing_stop_positive = 0.01
    use_exit_signal = False
    process_only_new_candles = True
    startup_candle_count = 100

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        line = _ema(c, 12) - _ema(c, 26)
        sig = line.ewm(span=9, adjust=False).mean()
        df["sig_long"] = (_ema(c, 8) > _ema(c, 21)) & (_rsi(c, 14) < 70) & (line > sig)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        return dataframe
