"""Bitcoin by session, both halves against the last move: bet against the previous day by day, against the previous night
by night, 1h, long and short, Bitcoin only.

What it does: the crypto day is split at 08:00 and 20:00 UTC into a day session (08:00-20:00) and a night session
(20:00-08:00). At 08:00 it goes short Bitcoin if yesterday's day session rose and long if it fell; at 20:00 it goes short
if last night's session rose and long if it fell. Each position lasts its 12-hour session. A flat session means cash.
No stop and no profit target: the clock ends every trade. Bitcoin only, the whole wallet, 1x.

Source: https://www.mdpi.com/1911-8074/19/9/692 by Zhefan Wu and Eugene Pinsky, Boston University (Journal of Risk and
Financial Management 19(9), 692, Sep 6, 2026). On 2016-2025 Kraken hourly data, their preferred Bitcoin rule was
reversal in both sessions at the 08:00 UTC split; the paper says the gains over holding are not statistically
significant, and the rule picked on 2016-2020 alone did worse than holding on 2021-2025. The Lab already runs the paper's
Ether rule (TASSessionEth1h, TASSessionEthLS1h); this is the Bitcoin half, run forward.
Written by TradingAgentStack on 2026-12-21 from that public description; any difference from theirs is ours.
Assumptions: the full-sample preferred rule (reversal and reversal at 08:00), not the one the holdout picked; a position
that continues in the same direction into the next session is held, not closed and reopened (same exposure, one fee
less); Binance USDT perpetual at 1x instead of Kraken spot, so the paper's 0-2 basis point costs become about 5 each way.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class TASSessionBtcReversalLS1h(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = True
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no stop: the clock ends every trade
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    exit_profit_only = False
    startup_candle_count = 48

    def _btc(self):
        """Bitcoin's perpetual on whatever venue this runs on (USDT in the Lab, USDC on Hyperliquid)."""
        stake = self.config["stake_currency"]
        return f"BTC/{stake}:{stake}"

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return 1.0

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        hour = df["date"].dt.hour
        # Day session 08:00-20:00 UTC: open of the 08:00 candle to close of the 19:00 candle, known at 20:00.
        day_open = df["open"].where(hour == 8).ffill()
        df["last_day_ret"] = (df["close"] / day_open - 1).where(hour == 19).ffill()
        # Night session 20:00-08:00 UTC: open of the 20:00 candle to close of the 07:00 candle, known at 08:00.
        night_open = df["open"].where(hour == 20).ffill()
        df["last_night_ret"] = (df["close"] / night_open - 1).where(hour == 7).ffill()
        return df

    def _sides(self, df: DataFrame):
        """The side each session takes, set on the candle that closes at the session's start (07:00 and 19:00)."""
        hour = df["date"].dt.hour
        d = df["last_day_ret"]
        n = df["last_night_ret"]
        long_ = ((hour == 7) & (d < 0)) | ((hour == 19) & (n < 0))
        short = ((hour == 7) & (d > 0)) | ((hour == 19) & (n > 0))
        turn = (hour == 7) | (hour == 19)
        return long_, short, turn

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        long_, short, _ = self._sides(dataframe)
        ok = (dataframe["volume"] > 0) & (metadata["pair"] == self._btc())
        dataframe["enter_long"] = (long_ & ok).astype(int)
        dataframe["enter_short"] = (short & ok).astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        long_, short, turn = self._sides(dataframe)
        dataframe["exit_long"] = (turn & ~long_).astype(int)    # a long ends at the session's end unless the next is long
        dataframe["exit_short"] = (turn & ~short).astype(int)   # the same for a short
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return max_stake
