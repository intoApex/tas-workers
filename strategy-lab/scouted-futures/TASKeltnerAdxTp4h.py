"""Keltner breakout when the daily chart has no trend (daily ADX under 20), 4h, long and short (BYTtrade's kc2_4h_adx1d,
restated).

What it does: only when the daily ADX(14) is under 20 (no daily trend), a 4h close that crosses above the upper Keltner band
(EMA 20, plus 2 ATR(20)) goes long and a close that crosses below the lower band goes short. There is no exit signal: a
stop 2 ATR from the entry, a take-profit 10 ATR away and a trail 5 ATR behind the best price since entry (Wilder's ATR(14)
on 4h, fixed at the close of the signal candle).

Source: https://github.com/byttrade-org/free-crypto-trading-bot (docs/research.md) by BYTtrade (byttrade-org), one of the
four 4h trend specs it publishes with an open backtest on 20 large Binance USDT-M perpetuals. Its own re-test on 2020 to
2022 came out about break-even for this one; this is the forward test.
Written by TradingAgentStack on 2026-12-22 from that public description, replacing TASKeltnerAdx4h (2026-12-20), whose
take-profit could never fire because of a setting of ours. Written from the public rules, not from its code (its license doesn't allow
changes, so nothing of it is copied here); any difference from their bot is ours.
Assumptions: the Lab's sizing (5 open trades, equal stakes, 1x) instead of their 1% risk per trade; the Lab's 20 coins;
ADX with plain Wilder smoothing.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy, informative, stoploss_from_absolute


def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


class _AtrExits:
    """The exits both 4h specs share: a stop 2 ATR from the entry, a take-profit 10 ATR away and a trail 5 ATR behind the
    best price since entry. ATR is Wilder's ATR(14) on 4h, fixed at the close of the candle that gave the signal. No signal
    exit. Not a strategy itself (it doesn't inherit IStrategy)."""
    STOP_ATR = 2.0
    TAKE_ATR = 10.0
    TRAIL_ATR = 5.0
    LEV = 1.0

    def bot_start(self, **kwargs) -> None:
        self._atr_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(self.LEV, max_leverage))

    def _entry_atr(self, pair, trade):
        key = (pair, trade.open_date_utc)
        if key not in self._atr_at:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            sig = df.loc[df["date"] == trade.open_date_utc - timedelta(hours=4), "atr14"] if len(df) else []
            if len(sig) == 0 or not sig.iloc[0] > 0:
                return None
            self._atr_at[key] = float(sig.iloc[0])
        return self._atr_at[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        a = self._entry_atr(pair, trade)
        if a is None:
            return None
        e = trade.open_rate
        if trade.is_short:
            stop = min(e + self.STOP_ATR * a, (trade.min_rate or e) + self.TRAIL_ATR * a)
        else:
            stop = max(e - self.STOP_ATR * a, (trade.max_rate or e) - self.TRAIL_ATR * a)
        return stoploss_from_absolute(stop, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        a = self._entry_atr(pair, trade)
        if a is None:
            return None
        e = trade.open_rate
        if (not trade.is_short and current_rate >= e + self.TAKE_ATR * a) or (trade.is_short and current_rate <= e - self.TAKE_ATR * a):
            return "take_profit_10atr"
        return None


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


class TASKeltnerAdxTp4h(_AtrExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 100.0}  # no fixed target: the 10 ATR take-profit is in custom_exit
    stoploss = -0.99            # the working stop is the ATR one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # custom_exit (the 10 ATR take-profit) only runs with this on; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 200  # about 30 daily candles for the ADX, in 4h candles, plus room

    @informative("1d")
    def populate_indicators_1d(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["adx"] = _adx(dataframe, 14)
        return dataframe

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["atr14"] = _atr(dataframe, 14)
        mid = dataframe["close"].ewm(span=20, adjust=False).mean()
        band = 2.0 * _atr(dataframe, 20)
        dataframe["kc_up"] = mid + band
        dataframe["kc_lo"] = mid - band
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        calm = df["adx_1d"] < 20
        cross_up = (df["close"] > df["kc_up"]) & (df["close"].shift(1) <= df["kc_up"].shift(1))
        cross_dn = (df["close"] < df["kc_lo"]) & (df["close"].shift(1) >= df["kc_lo"].shift(1))
        df["enter_long"] = (calm & cross_up & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (calm & cross_dn & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
