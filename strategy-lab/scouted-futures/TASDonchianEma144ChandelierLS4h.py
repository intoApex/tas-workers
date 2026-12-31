"""Donchian 20 breakout in the direction of the 144 EMA with a ratcheting ATR chandelier stop, 4-hour candles, long and
short (the "BTC Dynamic Volatility Trend" script on TradingView, restated).

What it does: above the 144 EMA, a close over the highest high of the 20 candles before it buys; below it, a close under
the lowest low of the 20 candles before it sells short. The stop is a chandelier: the highest high of 22 candles minus 3
ATR(22) for longs (lowest low plus 3 ATR for shorts), and it only moves in the trade's favour. A close back across the
144 EMA also ends the trade. No fixed target.

Source: https://cn.tradingview.com/script/qiYGOp28 (TradingView, author not shown on the page): a BTC 4h trend system;
claims over 7,100% since 2017, beating buy and hold.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): the chandelier uses 22 candles and 3 ATR(22) (the page names no values); "trend
reverses" read as a close across the 144 EMA; 1x leverage; the Lab's 20 coins instead of Bitcoin alone.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame, Series, concat

from freqtrade.strategy import IStrategy, stoploss_from_absolute



def _atr(df: DataFrame, n: int) -> Series:
    """Average true range with Wilder's smoothing."""
    pc = df["close"].shift(1)
    tr = concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()



class TASDonchianEma144ChandelierLS4h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "4h"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the working stop is the chandelier in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 300

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        df["ema144"] = c.ewm(span=144, adjust=False).mean()
        df["dc_hi"] = df["high"].rolling(20).max().shift(1)
        df["dc_lo"] = df["low"].rolling(20).min().shift(1)
        a = _atr(df, 22)
        df["ch_long"] = df["high"].rolling(22).max() - 3.0 * a
        df["ch_short"] = df["low"].rolling(22).min() + 3.0 * a
        return df

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        since = df.loc[df["date"] >= trade.open_date_utc]
        if len(since) == 0:
            return None
        if trade.is_short:
            level = float(since["ch_short"].min())
        else:
            level = float(since["ch_long"].max())
        if not level > 0:
            return None
        return stoploss_from_absolute(level, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        df["enter_long"] = ((c > df["ema144"]) & (c > df["dc_hi"]) & (c.shift(1) <= df["dc_hi"].shift(1)) & (df["volume"] > 0)).astype(int)
        df["enter_short"] = ((c < df["ema144"]) & (c < df["dc_lo"]) & (c.shift(1) >= df["dc_lo"].shift(1)) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c, e = df["close"], df["ema144"]
        df["exit_long"] = ((c < e) & (c.shift(1) >= e.shift(1))).astype(int)
        df["exit_short"] = ((c > e) & (c.shift(1) <= e.shift(1))).astype(int)
        return df
