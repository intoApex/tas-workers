"""Connors' RSI(2) with the 200-day SMA, long and short, out on a close through the 5-day SMA, daily candles, 2 ATR stop of ours.

What it does: above the 200-day SMA it buys when RSI(2) closes under 10; below it, it sells short when RSI(2) closes
over 90. A long exits on a close above the 5-day SMA, a short on a close below it, filled at the next day's open. The
stop, 2 ATR(14) from the signal close, is ours: Connors' original rules have none.

Source: https://algotr.substack.com/p/this-simple-mean-reversion-strategy by Alpha Algo Trading Research (Substack,
Mar 4, 2026): Larry Connors' RSI(2) rules in EasyLanguage on S&P 500 futures since 1997; their filtered version reports
a profit factor of 2.15 to 2.99.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the 2 ATR(14) stop; 1x leverage; 20 coin perpetuals instead of S&P 500 futures;
the paid version's VIX filter is left out (not stated, and the Lab has no VIX).
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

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
    """Stop at the level fixed on the signal candle (columns sl_long and sl_short). Not a strategy itself."""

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


class TASConnorsRsi2Sma200LS1d(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = True
    minimal_roi = {"0": 100.0}  # no target: the exit is the 5-day SMA
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 250

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        sma200 = c.rolling(200).mean()
        sma5 = c.rolling(5).mean()
        r = _rsi(c, 2)
        atr = _atr(df, 14)
        df["sig_long"] = (c > sma200) & (r < 10)
        df["sig_short"] = (c < sma200) & (r > 90)
        df["out_long"] = c > sma5
        df["out_short"] = c < sma5
        df["sl_long"] = c - 2 * atr
        df["sl_short"] = c + 2 * atr
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["out_long"].astype(int)
        dataframe["exit_short"] = dataframe["out_short"].astype(int)
        return dataframe
