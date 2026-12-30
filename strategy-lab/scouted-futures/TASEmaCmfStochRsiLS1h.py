"""EMA 200 trend, Chaikin Money Flow agreeing, Stochastic RSI turning out of oversold (overbought), hourly candles, long and
short, out only on the opposite signal (the "BTC Trend-Momentum Strategy" script on TradingView, restated).

What it does: long when the close is above the 200 EMA, Chaikin Money Flow is above zero and Stochastic RSI %K crosses back
up through 20; short when the close is below the 200 EMA, CMF is below zero and %K crosses back down through 80. A long is
closed only by a short signal and a short only by a long signal. No stop and no target, as the author states.

Source: https://www.tradingview.com/script/OKxIjdsz/ by SystemsOverFeelings (TradingView, Jul 15): BTC trend-momentum rules
tested from 2018 with $1,000; no stop or target built in; no figures claimed.
Written by TradingAgentStack on 2026-12-30 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): hourly candles (none named); CMF over 20 candles, read against zero; Stochastic RSI
from RSI(14) with a 14-candle stochastic, %K smoothed over 3; oversold 20 and overbought 80; the optional ATR filter left off.
No stop, as in the script (a -99% placeholder). 1x leverage, the Lab's 20 coins and sizing.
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



class TASEmaCmfStochRsiLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 400

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
        e200 = c.ewm(span=200, adjust=False).mean()
        rng = (h - l).where(h > l)
        mfv = (((c - l) - (h - c)) / rng).fillna(0) * v
        cmf = mfv.rolling(20).sum() / v.rolling(20).sum().where(v.rolling(20).sum() > 0)
        r = _rsi(c, 14)
        lo, hi = r.rolling(14).min(), r.rolling(14).max()
        k = (100 * (r - lo) / (hi - lo).where(hi > lo)).rolling(3).mean()
        df["sig_long"] = (c > e200) & (cmf > 0) & (k > 20) & (k.shift(1) <= 20)
        df["sig_short"] = (c < e200) & (cmf < 0) & (k < 80) & (k.shift(1) >= 80)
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
