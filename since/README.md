# The long record

A public strategy file has a date: the day its author last changed it. Every price after that day is new to the author. So instead of
waiting months for a forward record, `since.py` runs each file from that day (2022 at the earliest) to November 7, 2026, when the
Strategy Lab's own records begin. The result is `strategy-lab/long-records.json`, which the Lab reads at its entry test
(`long_verdict` in `strategy-lab/lab.py`) and shows on each bot's page.

First made on December 29, 2026, on GitHub's runners: 2,143 strategies, 4,695 strategy-years that ran; 1,558 files have a record.

1. **Candle by candle, everything.** One run per calendar year with a fresh $1,000, on the Lab's 20 coins with its fees and rules.
2. **Minute by minute, the leaders.** Everything still up after another 0.2% off every round trip is run again with 1-minute candles,
   plus a lookahead check, and so is everything that could be up (392 files so far). This matters: one strategy made 254 times its money candle by candle and lost all of it minute by minute.
3. **The crash of October 10 and 11, 2025 is left out.** Some coins printed a fraction of their price for a minute, and some dip
   buyers made up to four times their money there. Nobody could count on those prices.
4. **The coins of the time.** The Lab trades today's 20 biggest coins, which are the ones that lasted, and that flatters bots that buy
   dips. So every file is run again on the 20 USDT pairs that were the most traded on Binance in the December before each year
   (`coins.py`, `coins-by-year.json`), LUNA, FTM, MATIC and others that died or were delisted included: candle by candle, then minute
   by minute for everything that could be up. `SINCE_COINS=then` does it. This is `then` in the file.
5. **Chance.** All strategies with two years and 100 trades (683 on today's coins, 688 on the coins of the time) are compared with
   worlds in which none has an edge: the calendar is reshuffled in 10-day blocks 3,000 times for all of them together, and steady
   losers keep their losses (after Hansen, 2005). `chance` is how often the best of them would look at least this good.

What came out, for the 655 different strategies with two years and 50 trades on both coin lists: on today's coins 22% are up and
the middle one turned $1,000 into $190; on the coins of the time 13% are up and the middle one has $117 left. Of the 156 that are up
over two years on today's coins, minute by minute, 83 are up on both. Seven files beat chance (5% or less) on today's coins. None does on
the coins of the time, where the best has an 18% chance of being luck.

Corrected on December 29, 2026: the first version added up a day's losses instead of compounding them, so five losses of 20% in a
day became a loss of everything. Most records moved by about 1%, some of the worst by much more, and 13 of the 308 called bad were not.
Every strategy-year now comes back to the wallet Freqtrade itself reports.

What it still can't tell: a backtest fills orders at the candle's price; real orders in a fast fall can fill worse. The coins of the
time are picked by one month's trading, so they lean towards what was in fashion.

## The leverage board (since January 2, 2027)

The bots on the leverage board had no years before our test: the run above was for the spot board. `LAB_MODE=futures` does the same on Binance's USDT
perpetuals: shorts and leverage as each file asks for them, isolated margin with the exchange's leverage tiers, mark prices for liquidations, and what longs and
shorts paid each other. The bots are in `bots-futures.json` (389 public files on January 1, 2027), the coins of the time in `coins-by-year-futures.json` (the 20
perpetuals with the most dollars traded in the December before each year, the ones taken off since included).

Started by hand: Actions, "Long records for the leverage board". First candle by candle on both coin lists, then minute by minute what could be up. The results
go to branches `results/leverage-...`. What the Lab reads is `strategy-lab/long-records-futures.json`; until January 2, 2027 the leverage board read the spot file.

Two things differ from a live account. The contract list is made from the candles (how finely each coin was traded), because the exchange's own isn't open to
servers in the US; a backtest places no order. And today's leverage tiers are used for all years.

What came out (January 2, 2027): 314 files have a record, most of them a short one, because their authors still change them. 55 have a year and 30 trades. 42 of
those lost half their money or more, 28 lost over 90%. Four are up: two read prices from the future, two are grid bots that made 3% and 10% in two years and four
months, one of them with 15 liquidations. A bot that only bets on falling prices made 47% in 15 months, but simply being short of the same size in all 20 coins
made about as much. Three that looked good candle by candle (+50%, +2% and twelve times the money) lost 36%, 41% and 53% minute by minute.

33 records have no `then` yet, most of them because MATIC and LUNA have left the exchange and Freqtrade refuses a run with a coin it has no leverage tiers for.
Since January 2 the coin that took over stands in (`tiers` in `since.py`).
