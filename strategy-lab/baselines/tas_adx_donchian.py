"""A 15-day breakout on Bitcoin, taken only when the trend is weak, restated from QuantifiedStrategies.

Source: "How ChatGPT Helped Us Make A Bitcoin Strategy", QuantifiedStrategies.com (Oddmund Groette's site, @QuantifiedStrat
on X), on Substack (https://quantifiedstrategies.substack.com/p/how-chatgpt-helped-us-make-a-bitcoin). Starting from the
classic Donchian breakout, the article shortens the channel from 20 days to 15 and adds a filter that reads ADX the
"wrong" way round: trade breakouts only while ADX(14) is below 25, the idea being that Bitcoin breaks out hardest from
quiet stretches. On daily Bitcoin from 2015 the article reports about 90% a year against 66% for holding, 63% winners
over 35 trades. The full rules sit behind its paywall; the parts it shows in the open are the ones used here.

The rule, as restated here:
  * Daily candles of Bitcoin.
  * Buy when the close is above the highest high of the 15 days before, and ADX over 14 days (Wilder's smoothing) is
    below 25 on that day.
  * Sell when the close is below the lowest low of the 15 days before. No stop and no target.
  * The whole wallet, Bitcoin only.
Our own code, written from the article; not affiliated with or endorsed by QuantifiedStrategies.

Spot only, long only, no leverage. Indicators are written out in pandas so the file needs nothing but Freqtrade.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
import numpy as np
from pandas import DataFrame, Series

from freqtrade.strategy import IStrategy

PAIR = "BTC/USDT"


def _adx(df: DataFrame, n: int = 14) -> Series:
    """ADX with Wilder's smoothing."""
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = np.maximum(df["high"] - df["low"], np.maximum((df["high"] - df["close"].shift(1)).abs(),
                                                       (df["low"] - df["close"].shift(1)).abs()))
    a = 1 / n
    atr = Series(tr, index=df.index).ewm(alpha=a, adjust=False).mean()
    pdi = 100 * Series(plus_dm, index=df.index).ewm(alpha=a, adjust=False).mean() / atr
    mdi = 100 * Series(minus_dm, index=df.index).ewm(alpha=a, adjust=False).mean() / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=a, adjust=False).mean()


class TASAdxDonchian1d(IStrategy):
    """Buy Bitcoin on a daily close above the prior 15-day high while ADX(14) is below 25; sell on a close below the prior
    15-day low. Whole wallet."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the 15-day low ends the trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 60

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["hi15"] = df["high"].shift(1).rolling(15).max()
        df["lo15"] = df["low"].shift(1).rolling(15).min()
        df["adx"] = _adx(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == PAIR)
        sig = (dataframe["close"] > dataframe["hi15"]) & (dataframe["adx"] < 25) & ok
        dataframe["enter_long"] = sig.astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] < dataframe["lo15"]).astype(int)
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
