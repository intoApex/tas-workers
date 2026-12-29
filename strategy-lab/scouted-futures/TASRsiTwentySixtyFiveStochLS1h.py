"""RSI 20/65 mean reversion with a Stochastic check and a 200 EMA side filter, long and short, fixed 4% stop and 6% target
(malli_007's "Optimized BTC Mean Reversion (RSI 20/65)" on TradingView, restated).

What it does: buys when RSI(14) is under 20 and the Stochastic is under 25 while price is above the 200 EMA; sells short
when RSI(14) is over 65 and the Stochastic is over 75 while price is under the 200 EMA. Every trade has a 4% stop and a
6% target, set at entry. Nothing else closes it.

Source: https://in.tradingview.com/script/pIrgsDpT-Optimized-BTC-Mean-Reversion-RSI-20-65 by malli_007 (Dec 13, 2025):
pitched as a BTC mean-reversion system for intraday and swing trading, adaptable to other liquid coins.
Written by TradingAgentStack on 2026-12-29 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Stochastic %K 14 smoothed over 3 (the usual values; the page gives only the 25/75
levels); 1-hour candles (the page says all timeframes); price strictly on the right side of the 200 EMA (the page allows
"a controlled deviation" it doesn't size); the same 4% and 6% for shorts; 1x leverage; the Lab's 20 coin perpetuals.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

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


class TASRsiTwentySixtyFiveStochLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 0.06}
    stoploss = -0.04
    use_exit_signal = False
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 400

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["rsi"] = _rsi(df["close"], 14)
        ll = df["low"].rolling(14).min()
        hh = df["high"].rolling(14).max()
        k = 100 * (df["close"] - ll) / (hh - ll)
        df["stoch"] = k.rolling(3).mean()
        df["e200"] = df["close"].ewm(span=200, adjust=False).mean()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        v = df["volume"] > 0
        df["enter_long"] = ((df["rsi"] < 20) & (df["stoch"] < 25) & (df["close"] > df["e200"]) & v).astype(int)
        df["enter_short"] = ((df["rsi"] > 65) & (df["stoch"] > 75) & (df["close"] < df["e200"]) & v).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe
