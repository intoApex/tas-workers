"""Close crossing the day's VWAP with an RSI check, 15-minute candles, long and short, out on the opposite signal (the "VWAP
RSI Crossover Strategy" script on TradingView, restated).

What it does: goes long when the close crosses above the day's VWAP and RSI(14) is above 30; short when it crosses below
the VWAP and RSI is below 70. A long closes on the short signal and a short on the long signal. A stop 2 ATR(14) from
the signal close guards both.

Source: https://in.tradingview.com/script/FwzVqqxO-VWAP-RSI-Crossover-Strategy by the "VWAP RSI Crossover Strategy" script (TradingView, open-source; author handle not shown)
(page read 2026-12-24): an intraday VWAP and RSI rule; no results claimed.
Written by TradingAgentStack on 2026-12-24 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 15-minute candles (none named); the VWAP of the close reset at 00:00 UTC each day (TradingView's
crypto session); RSI "is above" rather than "crosses above" (the page says both); a 2 ATR(14) stop (none stated). 1x
leverage, the Lab's sizing.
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


class TASVwapRsiCrossLS15m(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 200

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c, v = df["close"], df["volume"]
        day = df["date"].dt.floor("D")
        pv = (c * v).groupby(day).cumsum()
        vv = v.groupby(day).cumsum()
        vwap = pv / vv.where(vv > 0)
        r = _rsi(c, 14)
        df["sig_long"] = (c > vwap) & (c.shift(1) <= vwap.shift(1)) & (r > 30)
        df["sig_short"] = (c < vwap) & (c.shift(1) >= vwap.shift(1)) & (r < 70)
        a = _atr(df, 14)
        df["sl_long"] = c - 2 * a
        df["sl_short"] = c + 2 * a
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["sig_short"].astype(int)
        dataframe["exit_short"] = dataframe["sig_long"].astype(int)
        return dataframe
