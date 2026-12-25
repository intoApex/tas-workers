"""Keltner channel re-entry fade, 4-hour candles, long and short: buy the close back inside the lower band, take profit
at the upper band, stop half a channel width away (fenyesk's "Reverse Keltner Channel Strategy").

What it does: the channel is the 20 EMA plus and minus 2 ATR(10). Long when the close crosses back above the lower band
from below; short when it crosses back under the upper band from above. A long takes profit when price reaches the upper
band (a short at the lower band), as the bands stand on the last closed candle. The stop is fixed at the signal: half the
channel's width from the signal close.

Source: https://www.tradingview.com/script/Mbu0HmHZ-Reverse-Keltner-Channel-Strategy by fenyesk (TradingView, open-source
script) (May 3, 2025): EMA 20, ATR 10 x 2 and a 0.5 width stop stated; 4H and daily advised; no results claimed.
Written by TradingAgentStack on 2026-12-25 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the first version without the later ADX filter (its threshold isn't stated); 4-hour
candles (one of the two the author advises); the stop distance measured from the signal close. 1x leverage, the Lab's sizing.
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

def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()


class TASReverseKeltnerFadeLS4h(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the half-width level in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True     # so custom_exit runs; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 100

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mid = _ema(c, 20)
        a = _atr(df, 10)
        up = mid + 2 * a
        lo = mid - 2 * a
        df["kc_up"] = up
        df["kc_lo"] = lo
        df["sig_long"] = (c > lo) & (c.shift(1) < lo.shift(1))
        df["sig_short"] = (c < up) & (c.shift(1) > up.shift(1))
        half = 0.5 * (up - lo)
        df["sl_long"] = c - half
        df["sl_short"] = c + half
        return df

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        r = super().custom_exit(pair, trade, current_time, current_rate, current_profit, **kwargs)
        if r:
            return r
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        last = df.iloc[-1]
        if trade.is_short and current_rate <= float(last["kc_lo"]):
            return "lower_band"
        if not trade.is_short and current_rate >= float(last["kc_up"]):
            return "upper_band"
        return None

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        d = dataframe
        ok = d["volume"] > 0
        d["enter_long"] = (ok & d["sig_long"]).astype(int)
        d["enter_short"] = (ok & d["sig_short"]).astype(int)
        return d

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
