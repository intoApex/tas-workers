"""Ether by session: hold it through the night, and by day bet against the previous day, restated from Wu and Pinsky.

Source: Zhefan Wu and Eugene Pinsky (Boston University), "On the Performance of Lagged Momentum and Reversal ... Overnight
Sessions in Bitcoin and Ethereum Cryptocurrencies", Journal of Risk and Financial Management 19(9), 692, September 2026
(https://www.mdpi.com/1911-8074/19/9/692). They split the crypto day into two 12-hour sessions and gave each session one
of five positions: cash, long, short, momentum (the sign of the same session's previous return) or reversal (the
opposite sign). For Ether the split they selected is day 05:00-17:00 UTC and night 17:00-05:00 UTC, and the rule is
long at night, reversal by day. Picked on 2016-2020 and run on 2021-2025, the paper reports the Ether rule held up; the
Bitcoin rule picked the same way did worse than holding, which is why only the Ether rule is here.

The rule, as restated here:
  * Night (17:00-05:00 UTC): always long Ether.
  * Day (05:00-17:00 UTC): reversal. If yesterday's day session (05:00 open to 17:00 open) fell, be long; if it rose,
    the paper goes short. The spot wallet cannot short, so here that half is cash. The leverage board runs the full rule,
    shorts included, as TASSessionEthLS1h.
  * A flat session (no change) means cash, as in the paper. The whole wallet, Ether only, 1x.
What is different: the paper charged 0 to 2 basis points per turn; Binance spot fees here are about 10 basis points each
way. Our own code, written from the paper; not affiliated with or endorsed by the authors.

Spot only, long only, no leverage.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy

PAIR = "ETH/USDT"


class TASSessionEth1h(IStrategy):
    """Long Ether every night from 17:00 to 05:00 UTC; also long from 05:00 to 17:00 when the previous day session
    (05:00 to 17:00 UTC) fell, otherwise in cash for the day. Whole wallet, spot."""
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the clock ends every trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 48

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        hour = df["date"].dt.hour
        # the day session opens with the 05:00 candle and ends with the 16:00 candle's close (the price at 17:00)
        day_open = df["open"].where(hour == 5).ffill()
        ret = (df["close"] / day_open - 1).where(hour == 16)
        df["last_day_ret"] = ret.ffill()   # on any later candle: the most recent finished day session
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        hour = dataframe["date"].dt.hour
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == PAIR)
        night = hour == 16                                   # the 16:00 candle closes at 17:00: in for the night
        day = (hour == 4) & (dataframe["last_day_ret"] < 0)  # the 04:00 candle closes at 05:00: in for the day too
        dataframe["enter_long"] = ((night | day) & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        hour = dataframe["date"].dt.hour
        # at 05:00 the night ends; stay in only when the day session is a long one
        dataframe["exit_long"] = ((hour == 4) & ~(dataframe["last_day_ret"] < 0)).astype(int)
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
