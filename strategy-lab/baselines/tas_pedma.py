"""Two of the strategies @pedma7 tested in public on X, in a 30-day series of "strategies I find online".

Source: pedma (@pedma7) on X, August 2023, a series that took one published strategy a day and backtested it on Bitcoin
and other coins, on daily candles with fees and slippage:
  * Day 2, "RSI Mean Reversion Strategy" (https://x.com/pedma7/status/1690694754672201728), moved from QQQ to crypto:
    enter at the next open when the 2-day RSI is below 10; exit at the open when yesterday's close is higher than the
    high of the day before it.
  * A breakout from the same series, taken from QuantifiedStrategies.com
    (https://x.com/pedma7/status/1691781994336997834): buy when the close sets a new 5-bar high and exit after holding
    for 20 bars, on BTC, ETH, XRP, LTC and BCH.

The rules, as restated here, on the five coins the series used (BTC, ETH, XRP, LTC, BCH), a fifth of the wallet each:
  * TASRsi2Pedma1d: RSI over 2 days (Wilder's smoothing) below 10 at the daily close: buy at the next open. Sell at the
    next open after a daily close above the previous day's high.
  * TASFiveBarHigh1d: a daily close above the highest close of the 4 days before (a new 5-day closing high): buy at the
    next open. Sell 20 days later. No stop in either.
Our own code, written from the posts; not affiliated with or endorsed by the author.

Spot only, long only, no leverage. Indicators are written out in pandas so the file needs nothing but Freqtrade.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from datetime import timedelta

from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy

COINS = ("BTC/USDT", "ETH/USDT", "XRP/USDT", "LTC/USDT", "BCH/USDT")


def _rsi(s: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    down = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / down.replace(0, 1e-12))


class _Pedma:
    """Shared settings. Not a strategy itself (it doesn't inherit IStrategy), so Freqtrade doesn't list it."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop, as in the posts
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 30

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return min(self.wallets.get_total_stake_amount() / len(COINS), max_stake)


class TASRsi2Pedma1d(_Pedma, IStrategy):
    """BTC, ETH, XRP, LTC or BCH: buy when the 2-day RSI closes below 10; sell after a close above the previous day's
    high. A fifth of the wallet each."""

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["rsi2"] = _rsi(dataframe["close"], 2)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] in COINS)
        dataframe["enter_long"] = ((dataframe["rsi2"] < 10) & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] > dataframe["high"].shift(1)).astype(int)
        return dataframe


class TASFiveBarHigh1d(_Pedma, IStrategy):
    """BTC, ETH, XRP, LTC or BCH: buy on a new 5-day closing high; sell 20 days later. A fifth of the wallet each."""
    use_exit_signal = False

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["new_high"] = dataframe["close"] > dataframe["close"].shift(1).rolling(4).max()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] in COINS)
        dataframe["enter_long"] = (dataframe["new_high"] & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if current_time - trade.open_date_utc >= timedelta(days=20):
            return "20 days held"
        return None
