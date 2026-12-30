"""Buy when a fast TEMA crosses over a slow least-squares average and price is above its 50-day ATR ceiling, daily candles, long
only (Wunderbit Trading's TradingView script "Automated Bitcoin (BTC) Investment Strategy", restated).

What it does: when the TEMA(25) of the close crosses above the LSMA(100), and the close is above the highest value of an ATR
trail (close minus 3.5 ATR(8) while price rises) of the last 50 days, it buys at the next open. It sells a fifth at +15% and
another fifth at +30%. It sells the rest at the open after a day that closes under that 50-day trail high, after the TEMA
crosses back under the LSMA, or after a day that closes more than 5% under the entry.

Source: https://www.tradingview.com/script/0mCr8Nfv/ by Wunderbit Trading, open source (Mozilla Public License 2.0), one of
TradingView's most-liked strategies; no results are claimed here on the author's behalf.
Written by TradingAgentStack on 2026-12-30 from that public script; any difference from theirs is ours.
Why it is here: on December 30, 2026 we ran 448 of TradingView's most-liked open strategies on daily candles, on the 20 biggest
coins of each year from 2022 to November 7, 2026, with 0.4% costs a round trip. Buying only, this one made +36% with a worst
drop of 12%, while holding the same coins lost 70%. Only a third of them made anything that way. We don't know when it was
last changed, so its author may have seen part of those years. That is what this forward record is for. This file was checked
against the original trade by trade: 131 of the original's 141 trades on the Lab's coins start on the same day, 5.7% a trade in both.
Assumptions (ours, not the author's): the author wrote it for Bitcoin on 4-hour candles; here it runs on daily candles and the
Lab's 20 coins, spot, with the Lab's sizing (5 open trades, equal stakes); the two fifths are of the coins first bought and are
sold at the market when price gets there; the script's own defaults for everything else.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy


def _ema(x: Series, n: int) -> Series:
    return x.ewm(span=n, adjust=False).mean()


def _lsma(x: Series, n: int) -> Series:
    """The end point of a straight line fitted to the last n values: three times the weighted average minus twice the plain one."""
    w = np.arange(1, n + 1, dtype=float)
    total = n * (n + 1) / 2
    wma = x.rolling(n).apply(lambda v: np.dot(v, w) / total, raw=True)
    return 3 * wma - 2 * x.rolling(n).mean()


class TASTemaLsmaAtrFloor1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # as in the script: the 5% stop is read on the daily close (custom_exit)
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    position_adjustment_enable = True
    startup_candle_count = 300

    STEPS = (0.15, 0.30)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        e1 = _ema(c, 25)
        e2 = _ema(e1, 25)
        df["fast"] = 3 * e1 - 3 * e2 + _ema(e2, 25)
        df["slow"] = _lsma(c, 100)
        pc = c.shift(1)
        tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
        gap = (3.5 * tr.ewm(alpha=1 / 8, adjust=False).mean()).to_numpy()
        x = c.to_numpy()
        trail = np.zeros(len(x))
        last = 0.0
        for i in range(len(x)):
            if i and x[i] < last and x[i - 1] < last:
                last = min(last, x[i] + gap[i])
            else:
                last = x[i] - gap[i] if x[i] > last else x[i] + gap[i]
            trail[i] = last
        df["floor"] = Series(trail, index=df.index).rolling(50).max()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        up = (df["fast"] > df["slow"]) & (df["fast"].shift(1) <= df["slow"].shift(1))
        df["enter_long"] = (up & (df["floor"] < df["close"]) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        down = (df["fast"] < df["slow"]) & (df["fast"].shift(1) >= df["slow"].shift(1))
        df["exit_long"] = ((df["close"] < df["floor"]) | down).astype(int)
        return df

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        day = trade.open_date_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        if len(df) and df["date"].iloc[-1] >= day and float(df["close"].iloc[-1]) < trade.open_rate * 0.95:
            return "closed 5% under the entry"
        return None

    def adjust_trade_position(self, trade, current_time, current_rate, current_profit, min_stake, max_stake,
                              current_entry_rate, current_exit_rate, current_entry_profit, current_exit_profit, **kwargs):
        done = trade.nr_of_successful_exits
        if done >= len(self.STEPS) or trade.has_open_orders or current_time.date() == trade.open_date_utc.date():
            return None                    # nothing is sold on the entry day, as in the script
        if current_rate >= trade.open_rate * (1 + self.STEPS[done]):
            return -(trade.stake_amount / (5 - done)), f"+{self.STEPS[done]:.0%}"
        return None
