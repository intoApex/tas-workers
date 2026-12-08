"""Ether by session, long and short: the full rule from Wu and Pinsky, on the leverage board.

Source: Zhefan Wu and Eugene Pinsky (Boston University), "On the Performance of Lagged Momentum and Reversal ... Overnight
Sessions in Bitcoin and Ethereum Cryptocurrencies", Journal of Risk and Financial Management 19(9), 692, September 2026
(https://www.mdpi.com/1911-8074/19/9/692). The spot Strategy Lab runs the long half as TASSessionEth1h; its file says
how the paper picked the rule.

The rule, as restated here, on the Ether perpetual:
  * Night (17:00-05:00 UTC): long.
  * Day (05:00-17:00 UTC): reversal. Long when yesterday's day session (05:00 open to 17:00 open) fell, short when it
    rose, cash when it was flat.
  * Positions are -1, 0 or +1 of the wallet, no leverage, as in the paper. Funding and Binance futures fees apply.
Where a long turns into a short at 05:00 (or back at 17:00), the old position closes first and the new one may open an
hour later. Our own code, written from the paper; not affiliated with or endorsed by the authors.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy

PAIR = "ETH/USDT:USDT"


class TASSessionEthLS1h(IStrategy):
    """Ether perpetual at 1x: long every night from 17:00 to 05:00 UTC; from 05:00 to 17:00 long when the previous day
    session fell and short when it rose."""
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the clock ends every trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 48

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return 1.0

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        hour = df["date"].dt.hour
        day_open = df["open"].where(hour == 5).ffill()
        df["last_day_ret"] = (df["close"] / day_open - 1).where(hour == 16).ffill()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        hour = dataframe["date"].dt.hour
        r = dataframe["last_day_ret"]
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == PAIR)
        dataframe["enter_long"] = (((hour == 16) | ((hour == 4) & (r < 0))) & ok).astype(int)
        dataframe["enter_short"] = ((hour == 4) & (r > 0) & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        hour = dataframe["date"].dt.hour
        r = dataframe["last_day_ret"]
        dataframe["exit_long"] = ((hour == 4) & ~(r < 0)).astype(int)   # the night long ends unless the day is long
        dataframe["exit_short"] = (hour == 16).astype(int)              # a day short always ends at 17:00
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
