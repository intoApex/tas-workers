"""Bitcoin around US market holidays, on strength only, restated from Quantpedia's pre-holiday drift study.

Source: Cyril Dujava (Quantpedia), "Surprisingly Profitable Pre-Holiday Drift Signal for Bitcoin", Sep 8, 2025
(https://quantpedia.com/surprisingly-profitable-pre-holiday-drift-signal-for-bitcoin/). Buying the day before a US
holiday and selling the day after was flat most of the time. Keeping only the days near a holiday when Bitcoin closed at
a new high of the previous days, and holding each for one day, did better; the 5-day high was the best filter (Sharpe
above 0.6, Calmar above 0.7, Jan 2018 to Jun 2025, on the BITO fund and a futures proxy before it). The author shows the
window from the day before the holiday to the day after.

The rule, as restated here:
  * Holidays: the days US stock markets close (the study used a consensus US calendar; New Year's Day, Martin Luther
    King Jr. Day, Presidents' Day, Good Friday, Memorial Day, Juneteenth, Independence Day, Labor Day, Thanksgiving and
    Christmas, on the dates the markets observe them). Listed below through 2028.
  * Window: the day before the holiday, the holiday and the day after. Bitcoin trades every day, so these are calendar
    days; the fund in the study could not trade on the holiday itself.
  * On a day in the window whose close is above the highest close of the 5 days before it, buy at the close and sell at
    the next day's close. If the next day qualifies too, the position simply stays.
  * The whole wallet, Bitcoin only. Daily candles close at 00:00 UTC, not at the US market close the study used.
Our own code, written from the study; not affiliated with or endorsed by Quantpedia.

Spot only, long only, no leverage.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from datetime import date, timedelta

from pandas import DataFrame

from freqtrade.strategy import IStrategy

PAIR = "BTC/USDT"
HOLIDAYS = [date.fromisoformat(d) for d in (
    "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06",
    "2027-11-25", "2027-12-24",
    "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29", "2028-06-19", "2028-07-04", "2028-09-04", "2028-11-23",
    "2028-12-25",
)]
WINDOW = {h + timedelta(days=k) for h in HOLIDAYS for k in (-1, 0, 1)}


class TASPreHoliday1d(IStrategy):
    """Buy Bitcoin at the daily close on the day before, of, or after a US market holiday when it closes above the
    highest close of the 5 days before; sell at the next daily close. Whole wallet."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: one day per trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 10

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        in_window = df["date"].dt.date.isin(WINDOW)
        new_high = df["close"] > df["close"].shift(1).rolling(5).max()
        df["qualifies"] = in_window & new_high
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == PAIR)
        # a daily candle dated D closes at 00:00 on D+1, so the buy fills at D's close
        dataframe["enter_long"] = (dataframe["qualifies"] & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (~dataframe["qualifies"]).astype(int)
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
