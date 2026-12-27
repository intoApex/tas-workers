"""Double Bollinger breakout with RSI 50, 1-hour candles, long and short, stop at the signal candle's low (high).

What it does: goes long on the first candle that closes above the upper band of both a fast Bollinger Band (20, 1) and
a slow one (50, 1) while RSI(14) is over 50; short on the first close below both lower bands with RSI under 50. The stop
is the low of the signal candle for a long (its high for a short). A long ends when a candle closes back under the fast
upper band; a short when one closes back over the fast lower band.

Source: https://www.tradingview.com/script/Gs8sbyyZ-Double-Bollinger-Strategy/ by tweakerID (TradingView, open-source,
2021-07-26), adapted there from David Hanson's book "Bitcoin Trading Strategies": a two-band breakout; no results claimed.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): "closes above the fast band, then above the slow band" read as the first candle
closing above both; 1h, the page's "works better" timeframe, over its 1m/5m default. Bands 20/1 and 50/1, RSI 14 at 50,
the candle stop and the fast-band exit are the author's. 1x leverage, the Lab's sizing. A trade whose stop ends up on the
wrong side of its entry price is closed at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Series

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class TASDoubleBollingerRsiLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # no target: the exit is the fast band
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 100

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        fm = c.rolling(20).mean()
        fs = c.rolling(20).std(ddof=0)
        sm = c.rolling(50).mean()
        ss = c.rolling(50).std(ddof=0)
        r = _rsi(c, 14)
        above = (c > fm + fs) & (c > sm + ss)
        below = (c < fm - fs) & (c < sm - ss)
        df["fast_up"] = fm + fs
        df["fast_lo"] = fm - fs
        df["sig_long"] = above & ~above.shift(1, fill_value=False) & (r > 50)
        df["sig_short"] = below & ~below.shift(1, fill_value=False) & (r < 50)
        df["sl_long"] = df["low"]
        df["sl_short"] = df["high"]
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] < dataframe["fast_up"]).astype(int)
        dataframe["exit_short"] = (dataframe["close"] > dataframe["fast_lo"]).astype(int)
        return dataframe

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
        if (trade.is_short and s <= trade.open_rate) or (not trade.is_short and s >= trade.open_rate):
            return "stop_not_behind_entry"
        return None
