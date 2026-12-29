"""Adaptive channel breakout with an ADX regime, long and short, 10-candle time exit (MarkitTick's "Adaptive Channel
Breakout" on TradingView, restated).

What it does: the upper band is the 20-candle highest high minus 3.2 ATR, the lower band the 20-candle lowest low plus
3.2 ATR. The regime is Bull when ADX is over 25 and +DI is over -DI, Bear when ADX is over 25 and -DI is over +DI, and
Range otherwise. It buys when the close crosses over the upper band in a Bull or Range regime, and sells short when the
close crosses under the lower band in a Bear or Range regime. Each trade is closed after 10 candles, or by a 2 ATR stop.

Source: https://www.tradingview.com/script/JSj4wE97-Adaptive-Channel-Breakout-MarkitTick/ by MarkitTick (Feb 10):
volatility-adjusted channel with an ADX regime filter; defaults lookback 20, ATR x3.2, ADX 25, time exit 10 bars.
Written by TradingAgentStack on 2026-12-29 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): 1-hour candles; ADX and DI over 14 candles; ATR over the 20-candle lookback; the
10-candle time exit closes the trade (the script only marks it); a 2 ATR stop from the signal candle's close (the script
only suggests one at the opposite band); 1x leverage; the Lab's 20 coin perpetuals.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Series, concat

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


def _wilder(s: Series, n: int) -> Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def _tr(df: DataFrame) -> Series:
    pc = df["close"].shift(1)
    return concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)


class TASAdaptiveChannelAdxLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the real stop is custom_stoploss: 2 ATR from the signal close
    use_custom_stoploss = True
    use_exit_signal = True      # for custom_exit (the 10-candle time exit)
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 200

    HOLD = 10

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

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
        if current_time - trade.open_date_utc >= timedelta(minutes=self.HOLD * timeframe_to_minutes(self.timeframe)):
            return "time_exit_10"
        return None

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        tr = _tr(df)
        atr20 = _wilder(tr, 20)
        df["upper"] = df["high"].rolling(20).max() - 3.2 * atr20
        df["lower"] = df["low"].rolling(20).min() + 3.2 * atr20
        up = df["high"].diff()
        dn = -df["low"].diff()
        pdm = up.where((up > dn) & (up > 0), 0.0)
        mdm = dn.where((dn > up) & (dn > 0), 0.0)
        atr14 = _wilder(tr, 14)
        pdi = 100 * _wilder(pdm, 14) / atr14
        mdi = 100 * _wilder(mdm, 14) / atr14
        dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
        adx = _wilder(dx, 14)
        trending = adx > 25
        df["bull_ok"] = ~(trending & (mdi > pdi))   # Bull or Range
        df["bear_ok"] = ~(trending & (pdi > mdi))   # Bear or Range
        c = df["close"]
        df["x_up"] = (c > df["upper"]) & (c.shift(1) <= df["upper"].shift(1))
        df["x_dn"] = (c < df["lower"]) & (c.shift(1) >= df["lower"].shift(1))
        df["sl_long"] = c - 2 * atr20
        df["sl_short"] = c + 2 * atr20
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        v = df["volume"] > 0
        df["enter_long"] = (df["x_up"] & df["bull_ok"] & v).astype(int)
        df["enter_short"] = (df["x_dn"] & df["bear_ok"] & v).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe
