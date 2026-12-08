# tas-workers

The jobs [TradingAgentStack](https://tradingagentstack.com) runs on its own server: paper-trading bots
and snapshots of public data, such as copy-trading leaderboards. The code is public so anyone can check
how the numbers on the site are produced.

## How it runs

- The server (Contabo Cloud VPS, `workers.tradingagentstack.com`, since 2026-12-08; before that Vultr, Frankfurt) pulls this repo
  every 10 minutes and runs `deploy.sh`.
- Logging in: root, by SSH key only. Password logins are off (`/etc/ssh/sshd_config.d/00-tas.conf`). A lost key is
  replaced through the VNC console in the Contabo panel, never by turning passwords back on.
- Moving to a new server: `server/move.sh` (run on the new one, as root, with the old server's address). It installs what the old server runs, copies the data, the dispatch token (never printed), Caddy and its certificates, the crontabs and the tas user with the same id, stops the old server's jobs without deleting anything (`/root/tas-moved/undo.sh` there puts them back) and starts them on the new one. Then point workers.tradingagentstack.com at the new address.
  Nothing is copied to it by hand, and nobody logs in to change it: a change here is a change there.
- Services are defined in `compose.yaml` and run under Docker.
- Results are published read-only at `https://workers.tradingagentstack.com/`:
  - `status.json`: the server's health and which exchange endpoints answer from it
  - `deploy.json`: the commit that is running and its containers

## Rules

- **No keys, ever.** No exchange API keys, tokens, passwords or wallet keys in this repo or on the server.
  Bots run in dry-run (paper) mode on public market data, so they can't place a real order.
  One exception, by the owner's decision on 2026-11-23: a fine-grained GitHub token limited to `intoApex/tradingagentstack`
  with Actions read and write, which can start that repo's workflows and nothing else (no code, no secrets, no pushes). It is
  in `/etc/tas/github-dispatch-token` on the host (owner `tas`, mode 600), never in this repo and never in a folder a container
  mounts, and only `dispatch/data_tracks.py`, run by `deploy.sh` on the host, reads it. See "Starting the site's data job".
- **Public data only**, through public or official endpoints, at a polite rate.
- Every published number keeps the date it was measured and the source it came from.

## The one thing that cannot be fetched again

Everything here can be rebuilt from public sources except the daily share prices behind our own vault records (Paradex,
Orderly, Kamino, Lagoon, dHEDGE): a past day's price is gone once the day is over. They live in
`/srv/tas/data/vaults/<venue>/prices/<day>.json` and `/srv/tas/data/dhedge/prices/<day>.json`.

- **Backup.** Each scan also publishes the whole history as one file, `vaults/<venue>-prices.json` and `dhedge/prices.json`
  under https://workers.tradingagentstack.com/ (format in `common/pricebook.py`). The site's nightly "Data tracks" run copies
  them to the `vault-prices/` folder of its `perf-data` branch, and refuses a copy that has fewer days than the one it holds.
  The files cover vaults with at least a tenth of the venue's publishing minimum in them, and any vault once it is in.
- **Restore after a lost disk.** Copy the files from `vault-prices/` on the site repository's `perf-data` branch into this
  repository with a pull request: `restore/vaults/<venue>-prices.json` and `restore/dhedge/prices.json`. The server pulls
  the repo, and the next daily scan writes back every day its prices folder lacks, then computes the records as before.
  Days already on disk are never changed, so the files can stay in `restore/` afterwards; a run that happened before the
  restore does no harm.
- **Restore after a lost data folder** (the public folder survived): nothing to do, the next scan restores from the
  published file.
- Test, no network: `python3 tests/test_pricebook.py`.

## Starting the site's data job

The site's "Data tracks" workflow (in the site repository) copies these files to the site once a day. Its GitHub schedule is
01:17 UTC, but GitHub starts it six to seven hours late, so on Nov 23 the leverage board finished at 04:15 UTC and the site
showed it at 09:25. Since 2026-11-23, `deploy.sh` runs `dispatch/data_tracks.py` every 10 minutes: once the leverage board has
a run from today and the spot lab has finished too (or it is past 07:00 UTC), it asks GitHub to start "Data tracks" on main,
once per leverage-board run, and retries a failed request up to six times. "Data refresh" follows it on the site's side. The
schedule stays as the fallback and skips itself when the day's run already covered the same lab results.

- Token: `/etc/tas/github-dispatch-token`, see the rule above. Without the file nothing is asked and the schedule does the job.
- Last request (no token in it): https://workers.tradingagentstack.com/data-tracks-dispatch.json, log in `/srv/tas/data/datatracks-dispatch.log`.
- Test, no network: `python3 tests/test_dispatch_data_tracks.py`.

## License

MIT

## Services

- `okx-copytrading` (compose.yaml, okx/snapshot.py): once a day, a snapshot of OKX's official public copy-trading endpoints (lead trader ranks, daily and weekly PnL, closed positions). Raw data stays on the server; https://workers.tradingagentstack.com/okx-status.json shows counts only.
- `strategy-lab` (compose.yaml, strategy-lab/, daily from 02:00 UTC): forward tests of public open-source strategies (first source: freqtrade/freqtrade-strategies) on Binance spot candles, scored only on data after the day each strategy was added, with a one-time lookahead-bias check. Results: https://workers.tradingagentstack.com/strategy-lab/results.json Our own baselines are in `strategy-lab/baselines/`: hold, moving-average cross, dip buying, breakout and a coin-flip control (`tas_baselines.py`), and two grid bots, two DCA bots and plain weekly buying (`tas_baselines_2.py`). `tas_tradingview_builtins.py` restates fifteen of the example strategies that ship with TradingView's Strategy Tester (MACD, RSI, Supertrend and so on) with their default settings, long only, on 1-hour candles; it is our own code written from the rules, not TradingView's, and each class says in words what it does. A strategy's file is frozen on the day it is added: it is never replaced afterwards, and its SHA-256 is published with its result. New or changed baselines go in a new file under new class names. Community collections are listed in `PINNED` in `strategy-lab/lab.py`, each pinned to one commit and fetched once; a file is admitted only if a read of its code (it is not run) shows it imports nothing beyond what a strategy needs and does not open files or run commands, and the files that were not admitted are published with the reason at https://workers.tradingagentstack.com/strategy-lab/not-admitted.json A strategy that times out or is killed three runs in a row is retired. The container can write only to its own results folder. `strategy-lab/harness/` runs the lab offline against the real Freqtrade for tests.
  Each result also carries `inside`: what the strategy's code contains (candles, indicators its code calls, how it sells, where the
  stop sits) and one sentence built from those facts. `strategy-lab/inside.py` reads the frozen file with Python's `ast` module and
  never runs it; a value that isn't spelled out in the code is left out. Tests: `python3 tests/test_inside.py`.
- `strategy-lab/realism.py` (2026-12-03, from the Dec 1 audit): what a forward record is worth once the backtester's kindness is taken out, worked out from each record's own trades and candles on disk, so the daily run does not get longer. Both labs sample Binance's order book for their 20 coins every 15 minutes (`costs/` in each lab's data folder, 30 days kept) and publish the cost model they used at `strategy-lab/costs.json` and `strategy-lab-futures/costs.json`. Each result gets `realism`: `after_costs` (market orders pay the median cost of crossing the book for that size; a limit order counts only if the price went at least one tick through it within its candle and the next, so an entry that was only touched is dropped and an exit that was only touched is moved; `profit_total_stressed` charges every fill the 90th-percentile cost), `holding` (the 20 coins held with the strategy's own exposure, hour by hour), `twins` (the share of 1,000 random-entry twins it beats: same coins, lengths, stakes, leverage and fees, random entry minutes, seeded by name and day) and `luck` (the deflated Sharpe ratio of Bailey and Lopez de Prado across every strategy with 10 or more days of record). Then `stage` (testing, candidate, proven_paper) and `stage_needs`, the rules not met yet, in words. Between daily runs, after the lookahead backlog, each strategy gets Freqtrade's recursive analysis once (`recursive_ok`: every indicator within 1% of its value with 499 candles of warm-up). Tests, no network: `python3 tests/test_lab_realism.py`.
- `strategy-lab/league/` (2026-11-22): the AI league's frozen bots, one folder per season, run on the leverage board with their own table (`league` in its results.json). How: `strategy-lab/league/README.md`. Tests: `python3 tests/test_league.py`, `python3 tests/test_league_files.py` (each bot file is its answer byte for byte), and the offline harness runs a test season.
- `strategy-lab-futures` (compose.yaml, same `strategy-lab/lab.py` with `LAB_MODE=futures`): the leverage board. Binance USDT perpetual futures, isolated margin, $1,000 paper wallet, funding fees and liquidations included, shorting allowed. It runs the official collection's futures strategies and our own leverage ladder in `strategy-lab/baselines-futures/` (holding Bitcoin, a long-and-short trend rule and RSI dip buying, each at several leverage levels). Results: https://workers.tradingagentstack.com/strategy-lab-futures/results.json Never ranked together with the spot lab. Both labs publish `max_drawdown_marked`: the worst drop of the wallet with open positions valued every hour, next to Freqtrade's own drawdown, which only moves when a trade closes.
- `bybit/traders.py` (deploy.sh, daily after 01:45 UTC): the lead traders Bybit recommends for Classic copy trading (a short list chosen by Bybit, not a full leaderboard), from the unsigned route Bybit's own AI connector uses. No key. Bybit refuses US servers, so it can only run here. It keeps Bybit's own 30-day figures, works out a worst drop from Bybit's 30-point ROI curve only when its reading of that curve lands on Bybit's own 30-day ROI, saves each day's return so a record can grow past 30 days, and follows every trader from the day it was first recommended. Publishes `bybit/traders.json` and `bybit/status.json` (health, how the curve was read, and the first row's number formats without names). Tests: `tests/test_bybit_traders.py`.
- `funding/carry.py` (deploy.sh, daily after 02:00 UTC): funding-rate history for the biggest coins on Hyperliquid, Binance, Bybit and dYdX (dYdX: BTC, ETH, SOL), from each venue's public API, kept on the server and topped up daily (the first run reads a year). Publishes `funding/carry.json`: each venue and coin's average funding as a yearly rate over 7, 30, 90 and 365 days, and the plain delta-neutral carry (hold the coin, short its perp) as a return and worst drop over 90 and 365 days, net of a 0.30% round trip, with what it leaves out spelled out. Health in `funding/status.json`. No key. Tests: `tests/test_funding_carry.py`.
- `polymarket/traders.py` (deploy.sh, daily after 01:30 UTC): Polymarket's top traders, from the documented routes of Polymarket's public Data API (`/v2/leaderboard`, `/v2/user-pnl`, `/v2/user-stats`, `/v2/value`). It takes the 50 wallets with the biggest 30-day profit and works out, in dollars, each wallet's lifetime profit, the highest it has been, the most it has given back from a high, and the share of lifetime profit that came from its single biggest win. There is no percentage return: Polymarket does not publish deposits and withdrawals, so the money a wallet worked with is unknown. A wallet that drops off the list is followed for 90 more days. Results: https://workers.tradingagentstack.com/polymarket/traders.json Health: https://workers.tradingagentstack.com/polymarket/status.json Test, no network: `python3 tests/test_pm_traders.py`.
- `probes/bybit_copytrading.sh` (deploy.sh, hourly): asks Bybit's two public copy-trading lists whether they answer from this server (from GitHub's US servers they answer HTTP 403). Writes status, list lengths and field names only to https://workers.tradingagentstack.com/probe-bybit.json
- `hyperliquid/traders.py` (deploy.sh, daily after 01:15 UTC): Hyperliquid's top traders. It reads Hyperliquid's public leaderboard, takes the 50 wallets with the biggest 30-day profit among accounts holding $100,000 or more (our choice, written into the output), and works out each wallet's record from Hyperliquid's own account history: return, worst drop and Bitcoin over the same dates, with deposits and withdrawals not counted as profit. A wallet that later drops off the list is still followed for 90 days, so the list can be shown again later with the ones that fell away. Results: https://workers.tradingagentstack.com/hl/traders.json Health: https://workers.tradingagentstack.com/hl/status.json No keys; addresses and display names are Hyperliquid's public leaderboard data. Test, no network: `python3 tests/test_hl_traders.py`.
- `vaults/scan.py` (deploy.sh, daily after 00:45 UTC): vaults and automated strategies on more venues, from each venue's own public API with no keys: Paradex vaults (Starknet perps), Orderly strategy vaults, Kamino automated liquidity strategies (Solana), GRVT strategy vaults and Hibachi vaults (perp DEXs that publish each vault's share price since launch, so the record covers the whole life of the vault), Lagoon on-chain vaults ($100k+, all chains, with the curator and strategy type), and Metric pools ($50k+; a DEX on Ethereum, BNB Chain and Robinhood Chain where a curator or market maker runs each pool's pricing. A pool has no share price, so those rows carry Metric's own figures and no record of ours). Raw lists stay on the server; https://workers.tradingagentstack.com/vaults/<venue>.json has the ones with real money in them, each with the venue's own figures labelled as the venue's and our own record (return, worst drop, annualised from 30 days, last 90 days) computed from the venue's share-price history where it publishes one, otherwise from the daily share prices we save. `computed_from` says which. On-chain strategy vaults (`vaults/onchain_vaults.json`: ERC-4626 vaults with trading-type strategies on Ethereum, Base, Arbitrum and BNB Chain, from the strategy tags in Trading Strategy's open-source [web3-ethereum-defi](https://github.com/tradingstrategy-ai/web3-ethereum-defi), MIT licence) are read straight from the chain through public RPC endpoints: share price from `convertToAssets`, size from `totalAssets` priced with DefiLlama's public price API. Their record starts on the day we start saving prices, since the free public endpoints don't serve old blocks. Kamino Earn (`kamino-earn`, added 2026-11-13) is the second Solana venue: vaults where a curator spreads one token across Kamino's lending markets; the record is computed from Kamino's own daily value per share, in the vault's own token, over the last 365 days. Test, no network: `python3 tests/test_kamino_earn.py`.
- `runner-signals` (compose.yaml, runner/hub.py, **off** until the `runner` profile is enabled): part 1 of the runner, which will let a Strategy Lab bot trade on a user's own account. It runs a live paper copy of each bot in `runner/strategies.json`, each its own Freqtrade process, on the lab's own frozen file (refused if its SHA-256 differs from the one the lab recorded) and the lab's config, and Freqtrade's webhook posts every fill to a collector on 127.0.0.1. Fills are kept on the server and published at https://workers.tradingagentstack.com/runner/signals.json (status: `runner/status.json`). Paper money, no keys. The executor that copies fills into users' accounts needs keys, so it is not here and will never run on this server: `runner/DESIGN.md`. Needs a bigger server before it is switched on. Test, no network: `python3 tests/test_runner_hub.py`.
