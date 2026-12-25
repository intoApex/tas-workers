"""EMA 9/21 cross confirmed by RSI and ADX, 15-minute candles, long and short, 2% stop, out on the opposite cross
(varuns_back's "EMA Cross + RSI + ADX - Autotrade Strategy V2").

What it does: goes long when the 9 EMA crosses above the 21 EMA while RSI(14) is above 55 and ADX(14) is above 20; short
on the mirror (9 under 21, RSI under 45, ADX over 20). A long closes when the 9 EMA crosses back under the 21 EMA, a short
on the cross back up. A fixed stop 2% from the entry price.

Source: https://www.tradingview.com/script/e7XQPek8/ by varuns_back (TradingView, open-source script) (Nov 10, 2025): the
author suggests 15m to 1h with the ADX filter on for crypto and reports a 50%+ win rate on NIFTY futures.
Written by TradingAgentStack on 2026-12-25 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 15-minute candles (the author gives 15m to 1h); the ADX filter on, as the author
advises for crypto; an exit closes the trade without opening the reverse one at the same moment (the Lab enters on the
next signal). 1x leverage, the Lab's sizing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy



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



def _ema(s: Series, n: int) -> Series:
    return s.ewm(span=n, adjust=False).mean()

def _adx(df: DataFrame, n: int) -> Series:
    """ADX with Wilder's smoothing."""
    up = df["high"].diff()
    dn = -df["low"].diff()
    pdm = up.where((up > dn) & (up > 0), 0.0)
    ndm = dn.where((dn > up) & (dn > 0), 0.0)
    atr = _atr(df, n)
    pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False).mean() / atr
    ndi = 100 * ndm.ewm(alpha=1 / n, adjust=False).mean() / atr
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi).where((pdi + ndi) > 0)
    return dx.ewm(alpha=1 / n, adjust=False).mean()


class TASEmaCrossRsiAdxLS15m(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.02
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 200

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        f = _ema(df["close"], 9)
        s = _ema(df["close"], 21)
        df["x_up"] = (f > s) & (f.shift(1) <= s.shift(1))
        df["x_dn"] = (f < s) & (f.shift(1) >= s.shift(1))
        df["rsi"] = _rsi(df["close"], 14)
        df["adx"] = _adx(df, 14)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        d = dataframe
        ok = (d["volume"] > 0) & (d["adx"] > 20)
        d["enter_long"] = (ok & d["x_up"] & (d["rsi"] > 55)).astype(int)
        d["enter_short"] = (ok & d["x_dn"] & (d["rsi"] < 45)).astype(int)
        return d

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = dataframe["x_dn"].astype(int)
        dataframe["exit_short"] = dataframe["x_up"].astype(int)
        return dataframe
