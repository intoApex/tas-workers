"""15-minute range breakout on a volume spike, with Bitcoin on side, at 20x: the viral "Grok bot" weekend rules, restated.

What it does (long; a short is the mirror image): a 5-minute candle closes above the high of the 15 minutes before it, its
volume is more than 2.5 times the average of the 30 minutes before it, and Bitcoin hasn't fallen over the last 15 minutes
(for a short: hasn't risen). Stop 1.5% from the entry, moved to break-even once the trade is 0.75% up. 20x leverage,
isolated margin, and each new stake is a share of the current balance, so it compounds.

Source: https://x.com/WhaleTwits/status/2132405184357626147 by @WhaleTwits (Dec 14, 2026), which reported $70 turning into
$11,145 over a weekend from these four conditions on AAVE, ARB and TIA perpetuals, and said itself the results were not
independently verified.
Written by TradingAgentStack on 2026-12-20 from that public description; any difference from the bot in the post is ours.
Assumptions: 5-minute candles (the post names a 15-minute range and a 30-minute average, not the candle size); the take
profit, which the post doesn't give, is 3% (twice the stop); the Lab's 20 coins instead of AAVE, ARB and TIA; up to 5
trades open at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice. At 20x a 5% move against a trade wipes out
its margin.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from pandas import DataFrame

from freqtrade.strategy import IStrategy, merge_informative_pair, stoploss_from_open


class TASGrokBreakout5m(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    LEV = 20.0
    STOP_PRICE = 0.015       # 1.5% of the price
    BREAKEVEN_PRICE = 0.0075 # move the stop to the entry once 0.75% up
    TAKE_PRICE = 0.03        # assumption: twice the stop
    # Freqtrade counts profit and stops on the leveraged position: 1.5% of the price is 30% of the margin at 20x
    minimal_roi = {"0": TAKE_PRICE * LEV}
    stoploss = -STOP_PRICE * LEV
    use_custom_stoploss = True
    use_exit_signal = False
    process_only_new_candles = True
    startup_candle_count = 50

    def _btc(self):
        """Bitcoin's pair on whatever venue this runs on (USDT perpetuals in the Lab, USDC on Hyperliquid)."""
        stake = self.config["stake_currency"]
        return f"BTC/{stake}:{stake}"

    def informative_pairs(self):
        return [(self._btc(), self.timeframe)]

    def leverage(self, pair, current_time, current_rate, proposed_leverage, max_leverage, entry_tag, side, **kwargs):
        return float(min(self.LEV, max_leverage))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["hi15"] = df["high"].shift(1).rolling(3).max()   # the 15 minutes before this candle
        df["lo15"] = df["low"].shift(1).rolling(3).min()
        df["vol30"] = df["volume"].shift(1).rolling(6).mean()  # the 30 minutes before this candle
        btc = self.dp.get_pair_dataframe(self._btc(), self.timeframe)
        if len(btc):
            b = btc[["date", "close"]].copy()
            b["btc15"] = b["close"] / b["close"].shift(3) - 1
            df = merge_informative_pair(df, b[["date", "btc15"]], self.timeframe, self.timeframe, ffill=True)
        else:
            df["btc15_5m"] = 0.0
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        spike = (df["volume"] > 2.5 * df["vol30"]) & (df["vol30"] > 0)
        df["enter_long"] = ((df["close"] > df["hi15"]) & spike & (df["btc15_5m"] >= 0)).astype(int)
        df["enter_short"] = ((df["close"] < df["lo15"]) & spike & (df["btc15_5m"] <= 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs):
        if current_profit >= self.BREAKEVEN_PRICE * trade.leverage:
            return stoploss_from_open(0.0, current_profit, is_short=trade.is_short, leverage=trade.leverage)
        return None
