"""RSI divergence taken only with the 200 EMA trend, stop beyond the swing, 2 ATR target, long and short, 4-hour candles
(PinegenAI's "RSI Divergence + EMA Trend Filter" on TradingView, restated).

What it does: finds swing lows and highs (a low or high with 4 candles on each side that don't go past it; it is known
4 candles later). Bullish divergence: the newest swing low is lower than the one before it while RSI at it is higher; it
buys when that is confirmed and price is above the 200 EMA. Bearish divergence (a higher swing high with a lower RSI
high) sells short when price is under the 200 EMA. The stop sits 1 ATR beyond the swing that made the signal; the target
is 2 ATR from the entry.

Source: https://in.tradingview.com/script/8oH4qCeH-RSI-Divergence-EMA-Trend-Filter/ by PinegenAI (Jul 15): divergences
acted on only in the direction of the 200 EMA trend, stop beyond the swing, take profit 2x ATR.
Written by TradingAgentStack on 2026-12-29 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): RSI(14) and ATR(14) with Wilder's smoothing; the stop is 1 ATR beyond the swing;
4-hour candles with a swing lookback of 4 (the author suggests 3 to 4 below daily); 1x leverage; the Lab's 20 coin
perpetuals. Two swings in a row are compared, with no limit on how far apart they are.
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


class _LevelExit:
    """Stop and target fixed on the signal candle (columns sl_long, tp_long, sl_short, tp_short). Not a strategy itself."""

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
            sl, tp = float(sig["sl_" + side].iloc[0]), float(sig["tp_" + side].iloc[0])
            if not (sl > 0 and tp > 0):
                return None
            self._lv[key] = (sl, tp)
        return self._lv[key]

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        lv = self._levels(pair, trade)
        if lv is None:
            return None
        return stoploss_from_absolute(lv[0], current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        lv = self._levels(pair, trade)
        if lv is None:
            return None
        sl, tp = lv
        if trade.is_short:
            if sl <= trade.open_rate:
                return "stop_not_behind_entry"
            if current_rate <= tp:
                return "target"
        else:
            if sl >= trade.open_rate:
                return "stop_not_behind_entry"
            if current_rate >= tp:
                return "target"
        return None


class TASRsiDivergenceEma200LS4h(_LevelExit, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the real stop is custom_stoploss: 1 ATR beyond the swing
    use_custom_stoploss = True
    use_exit_signal = True      # for custom_exit (the 2 ATR target); there is no exit signal
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 300

    L = 4

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        L = self.L
        rsi = _rsi(df["close"], 14)
        atr = _atr(df, 14)
        lo, hi = df["low"], df["high"]
        # a swing at candle t-L, known at candle t: its low (high) is the lowest (highest) of the 2L+1 candles around it
        pl = lo.shift(L) == lo.rolling(2 * L + 1).min()
        ph = hi.shift(L) == hi.rolling(2 * L + 1).max()
        pl_p = lo.shift(L).where(pl)
        pl_r = rsi.shift(L).where(pl)
        ph_p = hi.shift(L).where(ph)
        ph_r = rsi.shift(L).where(ph)
        prev_pl_p = pl_p.ffill().shift(1)
        prev_pl_r = pl_r.ffill().shift(1)
        prev_ph_p = ph_p.ffill().shift(1)
        prev_ph_r = ph_r.ffill().shift(1)
        df["bull_div"] = pl & (pl_p < prev_pl_p) & (pl_r > prev_pl_r)
        df["bear_div"] = ph & (ph_p > prev_ph_p) & (ph_r < prev_ph_r)
        df["e200"] = df["close"].ewm(span=200, adjust=False).mean()
        df["sl_long"] = pl_p - atr
        df["tp_long"] = df["close"] + 2 * atr
        df["sl_short"] = ph_p + atr
        df["tp_short"] = df["close"] - 2 * atr
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        v = df["volume"] > 0
        df["enter_long"] = (df["bull_div"] & (df["close"] > df["e200"]) & v).astype(int)
        df["enter_short"] = (df["bear_div"] & (df["close"] < df["e200"]) & v).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe
