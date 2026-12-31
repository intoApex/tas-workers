"""EMA 8 crossing above EMA 55 with RSI under 70 and rising by 5, out on the cross back or at +7%, 30-minute candles,
long only (Coinrule's "EMA Crossings with RSI", restated).

What it does: buys when the 8-candle EMA crosses above the 55-candle EMA while RSI(14) is under 70 and at least 5 points
above where it was 3 candles earlier. Sells at +7%, or when the 55 EMA crosses back above the 8 EMA. The stop sits 2
ATR(14) under the signal close and never moves.

Source: https://medium.com/coinrule/ema-crossings-with-rsi-2b18ac431f27 (Coinrule on Medium, author not shown): live on 30m;
a 2h backtest on one coin showed 80 trades, +20.24%, 32.5% winners.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): RSI length 14; "RSI increased by 5" read as 5 points over the last 3 candles; the exit
cross uses EMA 8 (the video also says EMA 5 once); a stop 2 ATR(14) under the signal close (the rule has none). The Lab's
20 coins and sizing.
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



class TASEmaEightFiftyFiveRsiTp7Long30m(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "30m"
    can_short = False
    minimal_roi = {"0": 0.07}
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 250

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        f, s = c.ewm(span=8, adjust=False).mean(), c.ewm(span=55, adjust=False).mean()
        df["x_up"] = (f > s) & (f.shift(1) <= s.shift(1))
        df["x_dn"] = (s > f) & (s.shift(1) <= f.shift(1))
        r = _rsi(c, 14)
        df["rsi_ok"] = (r < 70) & (r - r.shift(3) >= 5)
        df["sl_long"] = c - 2.0 * _atr(df, 14)
        df["sl_short"] = 0.0
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["x_up"] & df["rsi_ok"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = df["x_dn"].astype(int)
        return df
