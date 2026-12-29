# The long record

A public strategy file has a date: the day its author last changed it. Every price after that day is new to the author. So instead of
waiting months for a forward record, `since.py` runs each file from that day (2022 at the earliest) to November 7, 2026, when the
Strategy Lab's own records begin. The result is `strategy-lab/long-records.json`, which the Lab reads at its entry test
(`long_verdict` in `strategy-lab/lab.py`) and shows on each bot's page.

First made on December 29, 2026, on GitHub's runners: 2,143 strategies, 4,695 strategy-years that ran; 1,558 files have a record.

1. **Candle by candle, everything.** One run per calendar year with a fresh $1,000, on the Lab's 20 coins with its fees and rules.
2. **Minute by minute, the leaders.** Everything still up after another 0.2% off every round trip is run again with 1-minute candles,
   plus a lookahead check. This matters: one strategy made 254 times its money candle by candle and lost all of it minute by minute.
3. **The crash of October 10 and 11, 2025 is left out.** Some coins printed a fraction of their price for a minute, and some dip
   buyers made up to four times their money there. Nobody could count on those prices.
4. **Chance.** All 685 strategies with two years and 100 trades are compared with worlds in which none has an edge: the calendar is
   reshuffled in 10-day blocks 3,000 times for all of them together, and steady losers keep their losses (after Hansen, 2005).
   `chance` is how often the best of them would look at least this good.

What it can't tell: the coins are today's 20, so coins that died on the way are missing, which flatters bots that buy dips. A backtest
fills orders at the candle's price; real orders in a fast fall can fill worse.
