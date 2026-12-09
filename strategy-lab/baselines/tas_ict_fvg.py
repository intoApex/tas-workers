"""ICT fair value gap with an engulfing trigger, restated from Backtrex's rules for the popular multi-timeframe setup.

Source: "Does the ICT fair value gap strategy work on the Nasdaq?", Backtrex (Matthieu David), run Oct 2, 2026
(https://backtrex.com/en/backtests/ict-fair-value-gap-nasdaq). The fair value gap is one of the core ideas in ICT (Inner
Circle Trader) material: a fast one-sided move leaves a gap between the wicks of the first and third of three candles,
and price is said to come back to it before carrying on. Backtrex turned the common multi-timeframe version into fixed
rules and ran them on the Nasdaq 100, 15-minute chart, Oct 2016 to Oct 2026: +37.7% against +527.2% for holding, 852
trades, 27% winners, worst drop -23.7%. On X, @GoshawkTrades coded a research paper's version of ICT in Nov 2026 to the
same end: test the rules instead of arguing about them. This bot asks the same question of crypto.

The rules, as Backtrex states them, and how they are read here:
  * Bias (4 hours): the last closed 4-hour candle closed above its 50-period EMA.
  * Zone (1 hour): a bullish fair value gap on the 1-hour chart, the high of candle 1 below the low of candle 3. The
    zone runs from that high up to that low. The most recent gap, once its third candle has closed, is the live zone.
  * Price traded into the zone at least once in the last 12 fifteen-minute candles (three hours). Read here as any
    15-minute wick that overlaps the zone.
  * Trigger (15 minutes): a bullish engulfing candle: the previous candle closed red, this one closes green, opens at or
    below the previous close and closes at or above the previous open.
  * Long only. Stop 100 index points, target 300 (1:3). At the Nasdaq 100's 2026 level 100 points is about 0.5%, so the
    stop here is 0.5% and the target 1.5%. That conversion is ours.
What is different: the five largest coins instead of one index, a fifth of the wallet each (Backtrex put the whole
account in one trade), and Binance spot fees. Our own code, written from the published rules; not affiliated with or
endorsed by Backtrex, @GoshawkTrades or ICT.

Spot only, long only, no leverage. Indicators are written out in pandas so the file needs nothing but Freqtrade.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
from datetime import timedelta

import pandas as pd
from pandas import DataFrame

from freqtrade.strategy import IStrategy

COINS = ("BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT")


def _ema(s, n: int):
    return s.ewm(span=n, adjust=False).mean()


def _known(base: DataFrame, inf: DataFrame, hours: int, cols) -> DataFrame:
    """Attach columns of a higher timeframe to each base candle, using only candles that had closed by its open."""
    if inf is None or not len(inf):
        for c in cols:
            base[c] = float("nan")
        return base
    i = inf[["date"] + list(cols)].copy()
    # same time unit as the base candles: pandas 3 turns ms + timedelta into us, and merge_asof refuses mixed units
    i["known"] = (i["date"] + timedelta(hours=hours)).astype(base["date"].dtype)
    i = i.drop(columns=["date"]).sort_values("known")
    out = pd.merge_asof(base.sort_values("date"), i, left_on="date", right_on="known", direction="backward")
    return out.drop(columns=["known"])


class TASIctFvg15m(IStrategy):
    """Buy one of the five largest coins on a 15-minute bullish engulfing candle when price touched a 1-hour bullish fair
    value gap in the last three hours and the 4-hour close is above its 50 EMA. Stop 0.5%, target 1.5%, a fifth of the
    wallet each."""
    INTERFACE_VERSION = 3
    timeframe = "15m"
    can_short = False
    minimal_roi = {"0": 0.015}   # the 1:3 target
    stoploss = -0.005            # the stop
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = False
    startup_candle_count = 80

    def informative_pairs(self):
        return [(p, tf) for p in COINS for tf in ("1h", "4h")]

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        pair = metadata["pair"]
        df = dataframe
        h4 = self.dp.get_pair_dataframe(pair, "4h") if pair in COINS else None
        if h4 is not None and len(h4):
            h4 = h4.copy()
            h4["bias"] = (h4["close"] > _ema(h4["close"], 50)).astype(float)
        df = _known(df, h4, 4, ["bias"])
        h1 = self.dp.get_pair_dataframe(pair, "1h") if pair in COINS else None
        if h1 is not None and len(h1):
            h1 = h1.copy()
            gap = h1["high"].shift(2) < h1["low"]
            h1["fvg_bot"] = h1["high"].shift(2).where(gap).ffill()   # the latest gap stays live until a newer one
            h1["fvg_top"] = h1["low"].where(gap).ffill()
        df = _known(df, h1, 1, ["fvg_bot", "fvg_top"])
        touch = (df["low"] <= df["fvg_top"]) & (df["high"] >= df["fvg_bot"])
        df["touched"] = touch.astype(float).rolling(12, min_periods=1).max()
        prev_red = df["close"].shift(1) < df["open"].shift(1)
        df["engulf"] = (prev_red & (df["close"] > df["open"]) & (df["open"] <= df["close"].shift(1))
                        & (df["close"] >= df["open"].shift(1))).astype(float)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        ok = (dataframe["volume"] > 0) & (metadata["pair"] in COINS)
        sig = (dataframe["bias"] == 1) & (dataframe["touched"] == 1) & (dataframe["engulf"] == 1) & ok
        dataframe["enter_long"] = sig.astype(int)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0   # the stop and the target end every trade
        return dataframe

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return min(self.wallets.get_total_stake_amount() / len(COINS), max_stake)
