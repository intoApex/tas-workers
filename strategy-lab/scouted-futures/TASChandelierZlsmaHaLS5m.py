"""Chandelier Exit flips with a ZLSMA(50) side check, on Heikin Ashi 5-minute candles, long and short.

What it does: builds Heikin Ashi candles from the 5-minute candles. The Chandelier Exit (ATR period 1, multiplier 2, on
the Heikin Ashi close) gives a buy when it flips up and a sell when it flips down. A buy with the Heikin Ashi close over the
ZLSMA(50) opens a long; a sell under it opens a short. A long takes profit when the Heikin Ashi close crosses below the
ZLSMA (a short when it crosses above), and stops at the recent swing low (high).

Source: TradeIQ (YouTube), as tested by Rick Hardy (Quant Factory), https://medium.com/quant-factory/backtesting-popular-strategies-from-youtube-3-2d7a0374ccd7
(2022-10-29): a popular scalping setup; their one-year Bitcoin test lost 7.2%.
Written by TradingAgentStack on 2026-12-26 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the Chandelier lookback equals its ATR period (1), as in the common script, and uses
the close; the swing low (high) is the lowest low (highest high) of the 10 real candles up to the signal; orders fill at
real prices, not Heikin Ashi ones; 1x leverage, the Lab's 20 coins and sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

import numpy as np
from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()


def _rma(s: Series, n: int) -> Series:
    """Wilder's moving average."""
    return s.ewm(alpha=1 / n, adjust=False).mean()


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return _rma(tr, n)


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = _rma(ch.clip(lower=0), n)
    dn = _rma(-ch.clip(upper=0), n)
    return 100 - 100 / (1 + up / dn)


class _SignalLevels:
    """Stop (columns sl_long / sl_short) and, when the columns exist, a target (tp_long / tp_short) fixed on the signal
    candle; else, when R_TARGET is set, a target R_TARGET times the risk from the entry price. Not a strategy itself (it
    doesn't inherit IStrategy)."""
    R_TARGET = None
    TARGET_TAG = "target"

    def bot_start(self, **kwargs) -> None:
        self._lv = {}

    def _levels(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._lv:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            if len(df) == 0:
                return None
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(minutes=timeframe_to_minutes(self.timeframe))]
            if len(sig) == 0:
                return None
            side = "short" if trade.is_short else "long"
            s = float(sig["sl_" + side].iloc[0])
            t = float(sig["tp_" + side].iloc[0]) if ("tp_" + side) in sig.columns else float("nan")
            if not s > 0:
                return None
            self._lv[key] = (s, t)
        return self._lv[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        lv = self._levels(pair, trade)
        if lv is None:
            return None
        return stoploss_from_absolute(lv[0], current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def _target_exit(self, pair, trade, current_rate):
        lv = self._levels(pair, trade)
        if lv is None:
            return None
        s, t = lv
        e = trade.open_rate
        risk = (s - e) if trade.is_short else (e - s)
        if risk <= 0:
            return "stop_not_behind_entry"
        if not t > 0 and self.R_TARGET:
            t = e - self.R_TARGET * risk if trade.is_short else e + self.R_TARGET * risk
        if t > 0:
            if trade.is_short and current_rate <= t:
                return self.TARGET_TAG
            if not trade.is_short and current_rate >= t:
                return self.TARGET_TAG
        return None

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        return self._target_exit(pair, trade, current_rate)


def _heikin_ashi(df: DataFrame) -> DataFrame:
    o, h, l, c = (df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    hc = (o + h + l + c) / 4
    ho = np.empty_like(hc)
    ho[0] = (o[0] + c[0]) / 2
    for i in range(1, len(hc)):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2
    hh = np.maximum(h, np.maximum(ho, hc))
    hl = np.minimum(l, np.minimum(ho, hc))
    return DataFrame({"open": ho, "high": hh, "low": hl, "close": hc}, index=df.index)


def _linreg_end(s: Series, n: int) -> Series:
    """Least-squares line over the last n values, read at the newest one (TradingView's linreg(src, n, 0))."""
    y = s.astype(float)
    idx = Series(np.arange(len(y), dtype=float), index=y.index)
    sy = y.rolling(n).sum()
    sxy_global = (idx * y).rolling(n).sum()
    start = idx - (n - 1)
    sxy = sxy_global - start * sy
    sx = n * (n - 1) / 2
    sxx = (n - 1) * n * (2 * n - 1) / 6
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    icpt = (sy - slope * sx) / n
    return icpt + slope * (n - 1)


def _zlsma(s: Series, n: int) -> Series:
    a = _linreg_end(s, n)
    b = _linreg_end(a, n)
    return a + (a - b)


def _chandelier_dir(ha: DataFrame, mult: float) -> np.ndarray:
    """Chandelier Exit with ATR period and lookback 1 on the close: +1 long side, -1 short side."""
    c = ha["close"].to_numpy(dtype=float)
    pc = np.roll(c, 1)
    pc[0] = c[0]
    tr = np.maximum(ha["high"].to_numpy() - ha["low"].to_numpy(),
                    np.maximum(np.abs(ha["high"].to_numpy() - pc), np.abs(ha["low"].to_numpy() - pc)))
    ls_raw = c - mult * tr
    ss_raw = c + mult * tr
    d = np.ones(len(c))
    ls, ss = ls_raw.copy(), ss_raw.copy()
    for i in range(1, len(c)):
        ls[i] = max(ls_raw[i], ls[i - 1]) if c[i - 1] > ls[i - 1] else ls_raw[i]
        ss[i] = min(ss_raw[i], ss[i - 1]) if c[i - 1] < ss[i - 1] else ss_raw[i]
        if c[i] > ss[i - 1]:
            d[i] = 1
        elif c[i] < ls[i - 1]:
            d[i] = -1
        else:
            d[i] = d[i - 1]
    return d


class TASChandelierZlsmaHaLS5m(_SignalLevels, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    minimal_roi = {"0": 100.0}  # profit is taken on the ZLSMA cross
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 200

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        ha = _heikin_ashi(df)
        d = Series(_chandelier_dir(ha, 2.0), index=df.index)
        z = _zlsma(ha["close"], 50)
        hc = ha["close"]
        df["buy"] = (d == 1) & (d.shift(1) == -1)
        df["sell"] = (d == -1) & (d.shift(1) == 1)
        df["over"] = hc > z
        df["z_dn"] = (hc < z) & (hc.shift(1) >= z.shift(1))
        df["z_up"] = (hc > z) & (hc.shift(1) <= z.shift(1))
        df["sl_long"] = df["low"].rolling(10).min()
        df["sl_short"] = df["high"].rolling(10).max()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        v = df["volume"] > 0
        df["enter_long"] = (df["buy"] & df["over"] & v).astype(int)
        df["enter_short"] = (df["sell"] & ~df["over"] & v).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["z_dn"].astype(int)
        dataframe["exit_short"] = dataframe["z_up"].astype(int)
        return dataframe
