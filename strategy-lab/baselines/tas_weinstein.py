"""Stan Weinstein's stage 2: hold a coin only while its weekly close is above a rising 30-week average.

Source: Stan Weinstein, "Secrets for Profiting in Bull and Bear Markets" (1988), the stage method: a market moves through
a base (stage 1), an advance (stage 2), a top (stage 3) and a decline (stage 4), read from the weekly close and its
30-week moving average; buy in stage 2, when price is above a rising 30-week average, and get out when it closes back
below. It came up on X in early December 2026, when @dmweisberger tested a viral "get rich quick" post that leaned on it
(https://x.com/dmweisberger/status/2127781087044673776): the post's own signal failed on all four markets he tried
(Bitcoin, QQQ, GLD and SLV), while Weinstein's stages, he found, work as a slower trend filter. That part is tested here,
on its own.

The rule, as restated here, for each of the five largest coins:
  * Weekly closes are the daily closes at 00:00 UTC on Mondays (weeks run Monday to Sunday). Only finished weeks count.
  * Stage 2: the weekly close is above the 30-week simple average of weekly closes, and that average is higher than it
    was a week before. Buy at the Monday open when a week ends in stage 2.
  * Sell at the Monday open after a weekly close below the 30-week average. No other stop.
  * A fifth of the wallet each.
Weinstein read volume, relative strength and chart patterns too; those calls are discretionary and left out. Our own
code, written from the book's rule; not affiliated with or endorsed by the author or @dmweisberger.

Spot only, long only, no leverage.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy

COINS = ("BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT")


def _sma(s, n: int):
    return s.rolling(n).mean()


class TASWeinsteinStage1d(IStrategy):
    """Each of the five largest coins: buy when a week closes above a rising 30-week average, sell when a week closes
    below it. A fifth of the wallet each."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: a weekly close below the average ends the trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 230  # 31 finished weeks

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        week_end = df["date"].dt.dayofweek == 6       # the Sunday candle closes at 00:00 on Monday
        wk = df.loc[week_end, "close"]
        ma = _sma(wk, 30)
        df["wk_close"] = wk
        df["wk_ma"] = ma
        df["wk_rising"] = ma > ma.shift(1)
        df["week_end"] = week_end
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] in COINS)
        stage2 = dataframe["week_end"] & (dataframe["wk_close"] > dataframe["wk_ma"]) & (dataframe["wk_rising"] == True)  # noqa: E712
        dataframe["enter_long"] = (stage2 & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        below = dataframe["week_end"] & (dataframe["wk_close"] < dataframe["wk_ma"])
        dataframe["exit_long"] = below.astype(int)
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return min(self.wallets.get_total_stake_amount() / len(COINS), max_stake)
