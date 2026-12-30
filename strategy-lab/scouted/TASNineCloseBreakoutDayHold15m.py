"""Daily breakout over the highest of the 9 previous daily closes (and at least half of yesterday's range above today's open),
held until the first daily close that isn't a 10-day closing high, 15-minute candles, long only (Pavel Polikarpov's
"818 daily breakouts" test, restated).

What it does: each UTC day the buy level is the higher of the highest of the 9 previous daily closes and today's open plus
half of yesterday's range. The first 15-minute close at or above the level buys. The stop sits 1.5 average daily ranges
below the signal close and never moves. The position is sold at the start of the day after the first daily close that is
not the highest of the last 10 closes.

Source: https://www.mql5.com/en/blogs/post/786999 by Pavel Polikarpov (MQL5 blog, Dec 28, 2026): 818 trades on BTC and ETH
since 2018, two in three lost, yet both ended above zero after costs.
Written by TradingAgentStack on 2026-12-30 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 15-minute candles instead of 1-minute; the average daily range over 14 days; the stop
measured from the signal close; "wait for such a close after a stop" read as: no entry on a day that follows a 10-day closing
high. The Lab's 20 coins and sizing (5 open trades, equal stakes) instead of 0.5% risk per trade on one coin.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute



def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class _SignalStop:
    """Stop at the level fixed on the signal candle (columns sl_long and sl_short); when R_TARGET is above zero, a
    target R_TARGET times the risk from the entry price. Not a strategy itself (it doesn't inherit IStrategy)."""
    R_TARGET = 0.0
    TARGET_TAG = "target"

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def _stop(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._sl_at:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if len(df) == 0:
                return None
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(minutes=timeframe_to_minutes(self.timeframe))]
            if len(sig) == 0:
                return None
            v = float(sig["sl_short" if trade.is_short else "sl_long"].iloc[0])
            if not v > 0:
                return None
            self._sl_at[key] = v
        return self._sl_at[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        s = self._stop(pair, trade)
        if s is None:
            return None
        return stoploss_from_absolute(s, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        s = self._stop(pair, trade)
        if s is None:
            return None
        e = trade.open_rate
        risk = (s - e) if trade.is_short else (e - s)
        if risk <= 0:
            return "stop_not_behind_entry"
        if self.R_TARGET > 0:
            if trade.is_short and current_rate <= e - self.R_TARGET * risk:
                return self.TARGET_TAG
            if not trade.is_short and current_rate >= e + self.R_TARGET * risk:
                return self.TARGET_TAG
        return None



from freqtrade.strategy import merge_informative_pair  # noqa: E402


class TASNineCloseBreakoutDayHold15m(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = False
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 1500

    def informative_pairs(self):
        return [(p, "1d") for p in self.dp.current_whitelist()]

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        d = self.dp.get_pair_dataframe(metadata["pair"], "1d").copy()
        rng = d["high"] - d["low"]
        d["c9"] = d["close"].rolling(9).max()
        d["rng"] = rng
        d["adr"] = rng.rolling(14).mean()
        d["top10"] = (d["close"] >= d["close"].rolling(10).max()).astype(int)
        df = merge_informative_pair(dataframe, d[["date", "c9", "rng", "adr", "top10"]], self.timeframe, "1d", ffill=True)
        day = df["date"].dt.floor("D")
        day_open = df["open"].groupby(day).transform("first")
        level = concat([df["c9_1d"], day_open + 0.5 * df["rng_1d"]], axis=1).max(axis=1)
        c = df["close"]
        df["sig_long"] = (c >= level) & (c.shift(1) < level) & (df["top10_1d"] == 0) & (day == day.shift(1))
        df["sl_long"] = c - 1.5 * df["adr_1d"]
        df["sl_short"] = 0.0
        first = day != day.shift(1)
        df["day_out"] = first & (df["top10_1d"] == 0)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["day_out"].astype(int)
        return dataframe
