"""New 5-day closing high, held 20 days: the corrected version of TASFiveBarHigh1d (tas_pedma.py).

What it does: on Bitcoin, Ether, XRP, Litecoin and Bitcoin Cash, a fifth of the wallet each, it buys at the next open after a
daily close above the highest close of the 4 days before, and sells 20 days later. No stop and no profit target.

Source: https://x.com/pedma7/status/1691781994336997834 by @pedma7 (August 2023), a published breakout he tested in public,
taken from QuantifiedStrategies.com: buy when the close sets a new 5-bar high and exit after holding for 20 bars, on BTC, ETH,
XRP, LTC and BCH. Our own code, written from the post; not affiliated with or endorsed by the author.
Written by TradingAgentStack on 2026-12-22 to replace TASFiveBarHigh1d (2026-12-09), which could never sell: its 20-day exit
is in custom_exit, and Freqtrade skips custom_exit while use_exit_signal is False. The rules are the same.
Paper money in the TradingAgentStack Strategy Lab. Not advice.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from datetime import timedelta

from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASFiveBarHigh20d1d(IStrategy):
    """BTC, ETH, XRP, LTC or BCH: buy on a new 5-day closing high; sell 20 days later. A fifth of the wallet each."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop, as in the post
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True      # custom_exit only runs with this on; there is no exit signal
    startup_candle_count = 30
    COINS = ("BTC", "ETH", "XRP", "LTC", "BCH")

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return min(self.wallets.get_total_stake_amount() / len(self.COINS), max_stake)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["new_high"] = dataframe["close"] > dataframe["close"].shift(1).rolling(4).max()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"].split("/")[0] in self.COINS)
        dataframe["enter_long"] = (dataframe["new_high"] & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if current_time - trade.open_date_utc >= timedelta(days=20):
            return "20 days held"
        return None
