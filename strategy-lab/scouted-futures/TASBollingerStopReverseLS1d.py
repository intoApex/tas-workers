"""Bollinger stop-and-reverse on daily candles: long on a close above the upper band, short on a close below the lower
band, each closing the other, long and short (the "Bollinger Stop Strategy" on TradingView, restated).

What it does: Bollinger bands of 20 days and 2 standard deviations on the (open + high + low + close) / 4 price. A daily
close crossing above the upper band goes long and closes any short; a close crossing below the lower band goes short and
closes any long. The opposite band is the stop; there is no target.

Source: https://in.tradingview.com/script/jCFatPh6-bollinger-stop-strategy (TradingView, author not shown on the page): a
"daily only" band-break system using stop orders, for crypto; no results claimed.
Written by TradingAgentStack on 2026-12-31 from that public description; any difference from theirs is ours.
Assumptions (ours, not the author's): length 20 and 2 deviations (the page says the original settings are the defaults but
gives no numbers); OHLC4 as the price (one of the two it says work well); entries on a daily close past the band
instead of intraday stop orders; 1x leverage; the Lab's 20 USDT perpetuals instead of coin/fiat pairs.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy




class TASBollingerStopReverseLS1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = True
    minimal_roi = {"0": 100.0}
    stoploss = -0.99            # the opposite band is the stop (exit signal)
    use_exit_signal = True
    exit_profit_only = False
    process_only_new_candles = True
    startup_candle_count = 60

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(1.0, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        p = (df["open"] + df["high"] + df["low"] + df["close"]) / 4
        mid = p.rolling(20).mean()
        sd = p.rolling(20).std(ddof=0)
        up, lo = mid + 2.0 * sd, mid - 2.0 * sd
        c = df["close"]
        df["x_up"] = (c > up) & (c.shift(1) <= up.shift(1))
        df["x_dn"] = (c < lo) & (c.shift(1) >= lo.shift(1))
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["x_up"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["x_dn"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = df["x_dn"].astype(int)
        df["exit_short"] = df["x_up"].astype(int)
        return df
