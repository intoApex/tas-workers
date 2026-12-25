"""EMA 9/21 cross taken only when the Stochastic RSI is at an extreme, 15-minute candles, long and short, out on the
opposite signal (Owl of Profit's "EMA 9/21 + Stoch RSI Strategy").

What it does: goes long when the 9 EMA crosses above the 21 EMA while Stochastic RSI %K is under 20; short when the 9 EMA
crosses under the 21 EMA while %K is over 80. A long closes on the short signal and a short on the long signal. A stop
2 ATR(14) behind the signal candle's close protects each trade.

Source: https://tradingview.com/script/kCTn219g-EMA-9-a-21-Stochastic-RSI-Owl-of-Profit by Owl of Profit (TradingView)
(date not shown): the page states the cross, the 20/80 levels and the opposite-signal exit; no results claimed.
Written by TradingAgentStack on 2026-12-25 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Stochastic RSI 14/14 with %K smoothed over 3; 15-minute candles; a stop 2 ATR(14)
from the signal close (the page has no stop). 1x leverage, the Lab's sizing.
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

def _stoch_rsi_k(close: Series, rsi_n: int = 14, st_n: int = 14, k: int = 3) -> Series:
    """Stochastic RSI %K: the RSI's place in its own range over st_n candles, smoothed over k (0 to 100)."""
    r = _rsi(close, rsi_n)
    lo = r.rolling(st_n).min()
    hi = r.rolling(st_n).max()
    raw = 100 * (r - lo) / (hi - lo).where((hi - lo) > 0)
    return raw.rolling(k).mean()


class TASEmaCrossStochRsiExtremeLS15m(_SignalStop, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the 2 ATR level in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 200

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        f = _ema(df["close"], 9)
        s = _ema(df["close"], 21)
        k = _stoch_rsi_k(df["close"], 14, 14, 3)
        df["sig_long"] = (f > s) & (f.shift(1) <= s.shift(1)) & (k < 20)
        df["sig_short"] = (f < s) & (f.shift(1) >= s.shift(1)) & (k > 80)
        a = _atr(df, 14)
        df["sl_long"] = df["close"] - 2 * a
        df["sl_short"] = df["close"] + 2 * a
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        d = dataframe
        ok = d["volume"] > 0
        d["enter_long"] = (ok & d["sig_long"]).astype(int)
        d["enter_short"] = (ok & d["sig_short"]).astype(int)
        return d

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["sig_short"].astype(int)
        dataframe["exit_short"] = dataframe["sig_long"].astype(int)
        return dataframe
