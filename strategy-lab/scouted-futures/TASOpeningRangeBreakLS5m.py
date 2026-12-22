"""New York opening range breakout, 5-minute candles, long and short, flat at noon New York time (Alex Creed's test, restated).

What it does: the opening range is the high and low of 09:30 to 10:00 New York time. The first 5-minute candle that closes
above the range high between 10:00 and 12:00 goes long, the first that closes below the range low goes short; one signal a
day per coin. The stop is the other side of the range, the target is 2 times the risk, and anything still open at 12:00 New
York time is closed.

Source: https://alexcreed01.substack.com/p/the-930-trap-nine-years-of-bitcoin by Alex Creed (Oct 21, 2026), who ran this
on nine years of Binance BTCUSDT and reported every variant negative after costs ("not one winning variant").
Written by TradingAgentStack on 2026-12-22 from that public description; any difference from theirs is ours.
Assumptions: the Lab's 20 coins instead of Bitcoin alone; 1x leverage with the Lab's sizing (5 open trades, equal stakes);
a trade whose stop ends up on the wrong side of its entry price is closed at once.
Paper money in the TradingAgentStack Strategy Lab (leverage board). Not advice.

FROZEN: once committed this file is never edited. A changed version goes in a new file under a new class name.
"""
from datetime import timedelta

from pandas import DataFrame, Timestamp

from freqtrade.exchange import timeframe_to_minutes
from freqtrade.strategy import IStrategy, stoploss_from_absolute

NY = "America/New_York"


class _RangeExits:
    """Stop at the level fixed on the signal candle, target R_TARGET times the risk. Not a strategy itself."""
    R_TARGET = 2.0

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
        now = Timestamp(current_time).tz_convert(NY)
        opened = Timestamp(trade.open_date_utc).tz_convert(NY)
        if now.normalize() > opened.normalize() or now.hour >= 12:
            return "flat_at_noon_new_york"
        s = self._stop(pair, trade)
        if s is None:
            return None
        e = trade.open_rate
        risk = (s - e) if trade.is_short else (e - s)
        if risk <= 0:
            return "stop_not_behind_entry"
        if trade.is_short and current_rate <= e - self.R_TARGET * risk:
            return "target_2r"
        if not trade.is_short and current_rate >= e + self.R_TARGET * risk:
            return "target_2r"
        return None


class TASOpeningRangeBreakLS5m(_RangeExits, IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "5m"
    can_short = True
    minimal_roi = {"0": 100.0}  # the 2R target is in custom_exit
    stoploss = -0.99            # the working stop is the range one in custom_stoploss
    use_custom_stoploss = True
    use_exit_signal = True      # needed for custom_exit; there is no exit signal
    process_only_new_candles = True
    startup_candle_count = 300  # a full New York day of 5-minute candles, plus room

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        t = df["date"].dt.tz_convert(NY)
        day = t.dt.normalize()
        mins = t.dt.hour * 60 + t.dt.minute
        in_range = (mins >= 570) & (mins < 600)           # 09:30 to 10:00
        df["or_hi"] = df["high"].where(in_range).groupby(day).cummax().groupby(day).ffill()
        df["or_lo"] = df["low"].where(in_range).groupby(day).cummin().groupby(day).ffill()
        window = (mins >= 600) & (mins <= 710)             # candles that close after 10:00 and before 12:00
        up = window & (df["close"] > df["or_hi"])
        dn = window & (df["close"] < df["or_lo"])
        brk = up | dn
        first = brk & (brk.astype(int).groupby(day).cumsum() == 1)  # one signal a day
        df["sig_long"] = first & up
        df["sig_short"] = first & dn
        df["sl_long"] = df["or_lo"]
        df["sl_short"] = df["or_hi"]
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = (df["sig_long"] & (df["volume"] > 0)).astype(int)
        df["enter_short"] = (df["sig_short"] & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe
