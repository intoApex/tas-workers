"""Range scalper: Bollinger Band and RSI extremes inside the 1-hour range, 5-minute candles, long and short.

What it does: works out the range of the last 96 one-hour candles (highest high, lowest low). On 5-minute candles it goes
long when the low touches or breaks the lower Bollinger Band (20, 2) with RSI(14) at or under 30 and the close still
inside that range; short when the high touches or breaks the upper band with RSI at or over 70 inside the range. A long
takes profit at the band's middle line (a short too); the stop sits 0.2% beyond the range: under its low for a long, over
its high for a short.

Source: https://in.tradingview.com/script/A3xy7WD4-Maiko-Range-Scalper-Sideways-BB-RSI-v4-clean by MaikoWillemsen
(TradingView, open-source, 2025-08-31): a sideways-market scalper for liquid crypto; no results claimed.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): Bollinger 20 and 2 and RSI 14 (the page leaves them to the user); a 0.2% stop
buffer (the page says 0.15-0.30% is common); the middle-band target of the two the page offers; 1-hour range candles
and 5-minute signal candles from the page's examples; its optional VWAP filter is off, as by default. The 96-candle range
and the 30/70 levels are the author's. 1x leverage, the Lab's sizing. A trade whose stop ends up on the wrong side of its
entry price is closed at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Series

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, informative, stoploss_from_absolute


def _rsi(close: Series, n: int) -> Series:
    """RSI with Wilder's smoothing."""
    ch = close.diff()
    up = ch.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-ch.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


class TASMaikoRangeScalpLS5m(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    minimal_roi = {"0": 100.0}  # the target is the exit signal at the middle band
    stoploss = -0.99            # the working stop is the one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 100
    BUFFER = 0.002

    def bot_start(self, **kwargs) -> None:
        self._sl_at = {}

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    @informative("1h")
    def populate_indicators_1h(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["range_hi"] = dataframe["high"].rolling(96).max()
        dataframe["range_lo"] = dataframe["low"].rolling(96).min()
        return dataframe

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        mid = c.rolling(20).mean()
        sd = c.rolling(20).std(ddof=0)
        r = _rsi(c, 14)
        hi = df["range_hi_1h"]
        lo = df["range_lo_1h"]
        inside = (c < hi) & (c > lo)
        df["bb_mid"] = mid
        df["sig_long"] = inside & (df["low"] <= mid - 2 * sd) & (r <= 30)
        df["sig_short"] = inside & (df["high"] >= mid + 2 * sd) & (r >= 70)
        df["sl_long"] = lo * (1 - self.BUFFER)
        df["sl_short"] = hi * (1 + self.BUFFER)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = (dataframe["close"] >= dataframe["bb_mid"]).astype(int)
        dataframe["exit_short"] = (dataframe["close"] <= dataframe["bb_mid"]).astype(int)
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
