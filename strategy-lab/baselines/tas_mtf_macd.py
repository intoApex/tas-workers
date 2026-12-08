"""Two-timeframe MACD on Bitcoin, restated from Quantpedia's walk-through.

Source: David Mesíček (Quantpedia), "How to Design a Simple Multi-Timeframe Trend Strategy on Bitcoin", Nov 13, 2025
(https://quantpedia.com/how-to-design-a-simple-multi-timeframe-trend-strategy-on-bitcoin/). The article starts from the
plain hourly MACD crossover on Bitcoin (2,262 trades, 4.6% a year, worst drop -23.9%), lets the daily MACD decide the
direction, and finally exits at the first hourly candle that closes lower than it opened. That last version is the one
it settles on (Sharpe 1.07, Calmar 0.87, Gemini data from December 2018). Holding Bitcoin over the same years returned
over 60% a year with a drop of nearly 80%.

The rule, as restated here:
  * MACD 12/26 with a 9-period signal line, the standard settings the article names, on daily and hourly closes.
  * Daily trend is up when the last closed daily candle has its MACD line above its signal line.
  * Buy Bitcoin when the hourly MACD line crosses above its signal line while the daily trend is up. Long only.
  * Sell at the first hourly candle that closes below its open. No other stop or target.
  * The whole wallet, Bitcoin only.
The article gives no costs or position size; here Binance spot fees apply. Our own code, written from the article; not
affiliated with or endorsed by Quantpedia.

Spot only, long only, no leverage. Indicators are written out in pandas so the file needs nothing but Freqtrade.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from datetime import timedelta

from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy

PAIR = "BTC/USDT"


def _macd(close: Series):
    """MACD 12/26 and its 9-period signal line."""
    line = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    return line, line.ewm(span=9, adjust=False).mean()


class TASMtfMacd1h(IStrategy):
    """Buy Bitcoin when the hourly MACD crosses above its signal line while the daily MACD is above its own; sell at the
    first hourly candle that closes red. Whole wallet."""
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the first red hour ends the trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 120

    def informative_pairs(self):
        return [(PAIR, "1d")]

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        line, sig = _macd(df["close"])
        df["h_cross_up"] = (line > sig) & (line.shift(1) <= sig.shift(1))
        d = self.dp.get_pair_dataframe(PAIR, "1d") if metadata["pair"] == PAIR else None
        if d is None or not len(d):
            df["d_up"] = False
            return df
        dl, ds = _macd(d["close"])
        # a daily candle dated D closes at 00:00 on D+1: its state applies to the hours of D+1
        known = dict(zip(d["date"] + timedelta(days=1), (dl > ds).to_numpy()))
        df["d_up"] = df["date"].dt.floor("D").map(known).fillna(False).astype(bool)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == PAIR)
        dataframe["enter_long"] = (dataframe["h_cross_up"] & dataframe["d_up"] & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] < dataframe["open"]).astype(int)
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
