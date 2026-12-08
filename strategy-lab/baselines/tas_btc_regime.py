"""Bitcoin's own regime signal, held in Bitcoin: the weekly 50-day and 20-day test from QuantConnect's research.

Source: "Bitcoin Regime Signal for Growth Equities", QuantConnect research, 2026
(https://www.quantconnect.com/research/21195/bitcoin-regime-signal-for-growth-equities/). It reads two signals from
Bitcoin, citing Liu and Tsyvinski (2021) on Bitcoin's time-series momentum: price above its 50-day average, and a
positive 20-day return. Checked at the start of each week, both true means hold the Nasdaq 100 fund QQQ, otherwise
short-term Treasuries; January 2014 to August 2026, Sharpe 0.838. The idea is that a Bitcoin downtrend flags falling
risk appetite early.

The rule, as restated here: the same signal, but holding Bitcoin itself instead of the Nasdaq.
  * Once a week, at 00:00 UTC on Monday, using the daily candle that just closed: if Bitcoin's close is above its 50-day
    simple average and above its close 20 days earlier, hold Bitcoin; otherwise hold cash (USDT).
  * No other exit. The whole wallet, Bitcoin only.
Holding Bitcoin on a Bitcoin signal is a different bet from the one the study measured; that change is ours. Our own
code, written from the study; not affiliated with or endorsed by QuantConnect.

Spot only, long only, no leverage.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy

PAIR = "BTC/USDT"


def _sma(s, n: int):
    return s.rolling(n).mean()


class TASBtcRegime1d(IStrategy):
    """Every Monday 00:00 UTC: hold Bitcoin if its daily close is above the 50-day average and above the close 20 days
    earlier, otherwise cash. Whole wallet."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the weekly check ends a trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 60

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        on = (df["close"] > _sma(df["close"], 50)) & (df["close"] > df["close"].shift(20))
        df["risk_on"] = on
        # the candle dated Sunday closes at 00:00 on Monday: that is the weekly check
        df["check"] = df["date"].dt.dayofweek == 6
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == PAIR)
        dataframe["enter_long"] = (dataframe["check"] & dataframe["risk_on"] & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["check"] & ~dataframe["risk_on"]).astype(int)
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
