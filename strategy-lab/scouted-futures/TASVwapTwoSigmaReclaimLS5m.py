"""Session VWAP 2-sigma band reclaim: a 5-minute candle that opens outside the band and closes back inside it near its
extreme, with a band-width filter, out at VWAP, long and short (FMZQuant's "VWAP Deviation Band and Volatility Filter"
strategy, restated).

What it does: VWAP restarts each UTC day, with bands 2 volume-weighted standard deviations away. A long needs a candle that
opens under the lower band, closes above it, and closes in the top 30% of its range; a short is the mirror at the upper
band. Signals are skipped while 2 standard deviations are less than 3 ATR(14). The stop sits under the signal candle's low
(over its high for shorts) with a buffer of 0.25 ATR(14). A long closes when a candle's high reaches VWAP, or after 3
red candles in a row; a short when a low reaches VWAP, or after 3 green candles.

Source: https://dev.to/fmzquant/vwap-deviation-band-and-volatility-filter-trading-strategy-2do1 by FMZQuant (dev.to, Apr 17,
2025): a 1-minute ETH futures template with stated defaults; no results claimed.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 5-minute candles instead of 1-minute; the session is the UTC day; the stop buffer is
0.25 ATR(14) instead of 20 price points on ETH; exits act on the next candle's open after the candle that reached VWAP;
1x leverage.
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


class _SignalStop:
    """Stop at the level fixed on the signal candle (columns sl_long and sl_short). Not a strategy itself (it doesn't
    inherit IStrategy)."""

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



class TASVwapTwoSigmaReclaimLS5m(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 300

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        o, h, l, c, v = df["open"], df["high"], df["low"], df["close"], df["volume"]
        tp = (h + l + c) / 3
        day = df["date"].dt.floor("1D")
        cv = v.groupby(day).cumsum()
        vwap = (tp * v).groupby(day).cumsum() / cv
        var = (tp * tp * v).groupby(day).cumsum() / cv - vwap * vwap
        sd = var.clip(lower=0) ** 0.5
        up, lo = vwap + 2.0 * sd, vwap - 2.0 * sd
        a = _atr(df, 14)
        rng = (h - l).where(h > l)
        wide = 2.0 * sd >= 3.0 * a
        df["vwap"] = vwap
        df["sig_long"] = (o < lo) & (c > lo) & ((c - l) / rng >= 0.7) & wide
        df["sig_short"] = (o > up) & (c < up) & ((h - c) / rng >= 0.7) & wide
        df["sl_long"] = l - 0.25 * a
        df["sl_short"] = h + 0.25 * a
        red, green = c < o, c > o
        df["three_red"] = red & red.shift(1, fill_value=False) & red.shift(2, fill_value=False)
        df["three_green"] = green & green.shift(1, fill_value=False) & green.shift(2, fill_value=False)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = ((df["high"] >= df["vwap"]) | df["three_red"]).astype(int)
        df["exit_short"] = ((df["low"] <= df["vwap"]) | df["three_green"]).astype(int)
        return df
