"""New 20-day closing high, out when the close falls under a ratcheting stop at the middle of the 20-day close range, daily, long only.

What it does: buys when the daily close is above the highest close of the 20 days before it. Each day the stop is the
midpoint of the highest and lowest close of the last 20 days, and it only moves up. The trade ends at the first daily
close under that stop (filled at the next day's open).

Source: https://www.cxoadvisory.com/technical-trading/crypto-asset-trend-following-strategies/ by Steve LeCompte (CXO
Advisory, May 29, 2025), summarising "Catching Crypto Trends" by Carlo Zarattini, Alberto Pagani and Andrea Barbon
(SSRN 5209907, April 2025): a Donchian-style trend system tested on thousands of coins since 2015.
Written by TradingAgentStack on 2026-12-27 from that public description; any difference from theirs is ours.
Assumptions (ours, not the authors'): one lookback (20 days) instead of their ensemble of nine (5 to 360 days); the
Lab's equal stakes instead of 25% volatility targeting with up to 2x; the stop checked on daily closes only, with no
stop inside the day; 20 coins.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASMaxCloseMidTrail20d1d(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no target: the ratcheting midpoint stop ends the trade
    stoploss = -0.99            # the working stop is the midpoint one in custom_exit, on daily closes
    use_exit_signal = True
    process_only_new_candles = True
    startup_candle_count = 60

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        c = df["close"]
        hi = c.rolling(20).max()
        lo = c.rolling(20).min()
        df["mid"] = (hi + lo) / 2
        df["sig_long"] = c > c.shift(1).rolling(20).max()
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if len(df) == 0:
            return None
        # closed daily candles from the signal day on; the stop is the highest midpoint seen since then
        since = df.loc[df["date"] >= trade.open_date_utc - (df["date"].iloc[-1] - df["date"].iloc[-2])]
        if len(since) == 0:
            return None
        stop = since["mid"].max()
        if since["close"].iloc[-1] < stop:
            return "mid_trail_stop"
        return None
