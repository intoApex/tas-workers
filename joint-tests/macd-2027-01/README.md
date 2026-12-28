# Joint forward test: the plain MACD cross, January 4 to February 1, 2027

Two people, one set of rules, two separate programs. Both are frozen before the first price exists, and both trade lists are
published at the end, whatever they say. It answers one question: do two people who run the same public strategy get the same
result? It started in [a thread on r/algotradingcrypto](https://www.reddit.com/r/algotradingcrypto/comments/1yr29xx/i_ran_125_opensource_freqtrade_strategies_forward/)
with the Reddit user Late-Palpitation3304. Paper money only. Not advice.

## The terms

| | |
|---|---|
| Coins and money | BTC, ETH, SOL, XRP and DOGE against USDT, Binance spot. $200 each, long only. Each coin keeps its own pot: what a trade returns goes into that coin's next trade, and money never moves between coins |
| Candles | 1 hour, UTC, Binance's public candles, closed ones only |
| MACD | EMA 12 minus EMA 26 of the close; the signal line is EMA 9 of that |
| EMA | Weight 2/(n+1) on the newest value. The first value is the first input itself, so nothing is averaged first |
| Warm-up | From the candle that opens on December 1, 2026, 00:00. That is 816 hours before the start, so the way it is seeded no longer matters |
| Buy | The MACD line is above its signal line on a close, and was at or below it on the close before |
| Sell | It is below on a close, and was at or above it on the close before. No stop, no target |
| Fills | At the next candle's open, the whole pot. The first possible one is January 4, 00:00, from the candle that closes at that moment. Crosses before that are ignored, and nothing is held at the start |
| Fee | 0.1% of the value of each buy and each sell, taken in dollars: a buy gets `pot / (price x 1.001)` coins, a sell gives `coins x price x 0.999` dollars. No slippage, no rounding of prices or sizes |
| Missing candles | A missing hour is filled with the last close and counts like any other hour, but nothing fills in it: the order waits for the next real candle's open. A newer cross replaces a waiting order. If it is the opposite one, the two cancel out and nothing trades |
| End | February 1, 00:00. No order fills then. Open trades are valued at that candle's open price, with the 0.1% selling fee taken off. If a coin has no candle that opens then, it is valued at its last real close and the result is marked incomplete, naming the coin |
| Compared with | The same $200 in each coin, bought at the January 4 open and valued the same way, fees included |
| Two trades are the same | Same coin, same buy and sell hour, same prices |

If Binance corrects a candle later, both sides use the candles as they are on February 2.

## Our side

`run.py` is all of it, with nothing to install. `python3 run.py --out result` writes the trade list and the summary. It is frozen from
its last commit before January 4, 2027, 00:00 UTC; the SHA-256 of the file is posted in the thread before that. `test_run.py` checks it on made-up
prices, and `check_against_lab.py` compares it with the same strategy as it runs in the [Strategy Lab](https://tradingagentstack.com/algo-strategies/) on Freqtrade.
