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
  A second, 2026-12-18: the lab's intake key, a private key the server makes for itself (`deploy.sh`, once) to open strategy
  files sealed for it. It is in `/srv/tas/data/lab-intake/key.pem`, never printed, copied or committed, and only the
  `lab-intake` service mounts it. See "Strategies people describe, and sealed runs".
- **Public data only**, through public or official endpoints, at a polite rate.
- Every published number keeps the date it was measured and the source it came from.

## AI contest, round two: US stocks

Six AI models each write one set of trading rules from the same prompt. `stock-league/run.py` (service `stock-league`) runs every file exactly
as it was written, with $2,000 of paper money for 30 days, on the daily prices of Binance's futures on US stocks, and publishes
https://workers.tradingagentstack.com/stock-league/us-stocks.json. A decision is written down before the price it trades at exists. The files
were written by AI models, so the container has no network, no keys and a read-only disk. Prompt, answers and rules:
https://tradingagentstack.com/ai-league/

## Strategy ideas (since 2026-12-17)

Each strategy idea gets a card in `ideas/cards/<id>.json` before it gets a bot: what it is, why it should exist and who
loses, where it trades, the trigger, the cost of a round trip, what would kill it, and where the idea came from (credited).
`ideas/screen.py` (service `ideas-screen`) runs each clock-time card on the 1-minute candles this server keeps, after the
cost, against the same rule at other hours of the same days, and publishes https://workers.tradingagentstack.com/ideas/screen.json.
Every card counts as a try, passed or not; one that passes gets a TAS bot and a forward test in the Strategy Lab.
Test, no network: `python3 tests/test_ideas_screen.py`.

## Strategies people describe, and sealed runs (since 2026-12-18)

tradingagentstack.com/submit-strategy/ takes a Freqtrade file or a plain-words description; for a description, the site's
"Strategy builds" session writes the file. Plans: free (open source, when there is room), $20 for 30 days (public) and $39 for
30 days sealed (code and results private until the owner unseals; a fingerprint public from day one).

- **Getting the file here privately.** The build session seals a bundle (ref, a private token, plan, board, class, file, code,
  and for sealed runs an opaque account id) with the lab's public key and commits only `strategy-lab/intake/<ref>.enc.json`.
  The public key is at https://workers.tradingagentstack.com/lab-intake/key.pub.pem and in `strategy-lab/intake/key.pub.pem`.
  `strategy-lab/sealbox.py` seals (`python3 strategy-lab/sealbox.py seal <key.pub.pem> <bundle.json> <out.enc.json>`) and,
  as the `lab-intake` service (no network, the only holder of the private key), opens each file into its board's lab.
- **Quick check** (between daily runs): the lab's 45-day backtest on its 20 coins, the result after costs and stressed,
  holding the coins plainly and with the strategy's own exposure, 1,000 random-entry twins and the lookahead analysis. Published
  only at https://workers.tradingagentstack.com/strategy-lab/intake/<token>.json (or `strategy-lab-futures/`); the server lists
  no folders. A hint, never a record: nothing goes on a board.
- **Public and free runs** start when the build session commits the file to `strategy-lab/described/` (or `described-futures/`):
  an open bot like any other from its first run. A file whose timed exit or exit signal is switched off by its own settings isn't
  started, and its quick check answers with that reason instead of a result (since 2026-12-25). `described/paid.json` names the
  runs that are owed their 30 days whatever the 45-day backtest says: paid ones, and the free public tests we promised.
- **Sealed runs** start when their ref is added to `strategy-lab/intake/sealed.json`. Results stay out of `results.json`, the
  trade lists and the curves, and go to `strategy-lab/sealed/<token>.json`. Every sealed run's fingerprint, first day, board and
  account id are public from its first run at `strategy-lab/sealed/registry.json`. A date in `unseal` puts the whole record in
  `results.json` from its first day, as closed source, with the number of sealed runs the account has had.

Test, no network: `python3 tests/test_lab_intake.py`.

## Strategies the daily scout finds (since 2026-12-20)

The owner's decision on Dec 20: test new strategies every day, found on X and elsewhere, straight into the Lab (up to 15 a day since Dec 21).
The "Strategy scout" session (once a day) looks for complete, testable strategies (X posts, repos, TradingView open-source
scripts, papers, blogs, and what people send us), writes each one as a TAS bot, and commits it straight to `strategy-lab/scouted/`
(spot) or `strategy-lab/scouted-futures/` (the leverage board), with a card in `cards/<Class>.json` that credits the source.

- **The gate.** Only those two folders are pushed without a pull request, and only files that pass
  `python3 strategy-lab/scout_check.py --smoke <file>`: the Lab's own code read, the basics its rules need, a read for the
  common ways a strategy sees later candles (negative shifts, centered windows, back-fill, whole-column statistics), exits that
  can never fire because their switch is off, the card, and a real Freqtrade backtest on made-up candles to prove it runs and
  to show what ended its trades (no trade at all fails the file). The Lab runs the same reads again, all but the smoke run,
  before it starts a file (2026-12-22), and lists what it refused in `status.json`.
- **Withdrawn.** If code of ours turns out not to do what its page says, it is named in `strategy-lab/withdrawn.json` with the
  reason and the corrected file that replaces it. That is for our mistakes only, never for a result, and never for community code.
- **Up to 15 a day** (5 until 2026-12-21), oldest card first (`LAB_SCOUT_PER_DAY`), so a busy day can't swamp the daily run. A file is never
  replaced once started; a fix is a new file with a new name. Started, waiting and refused files:
  https://workers.tradingagentstack.com/strategy-lab/scout/status.json (and `strategy-lab-futures/`).
- **Credit.** Each result carries `scout` (title, source, rules, assumptions, why) from its card.
- **Every try counts.** The scout logs each strategy it builds in the site's growth/idea-log.md, so the luck adjustment knows
  how many were tried, and losers stay on the board like every bot.

Test, no network: `python3 tests/test_scout.py`.

## Fixed past trades, and frozen records (since 2026-12-20)

Every bot used to be replayed from its first day every day, so the daily run grew with every day and every bot, and a
changed input could move a past number. Now, for bots that passed the warm-up check (their indicators settle within their
warm-up, so a replay that starts later sees the same signals):

- **The cut.** After each replay the Lab looks for the latest UTC midnight at least 2 days old at which the bot held
  nothing, opened nothing in the two candles after it and closed nothing in the 24 hours before it. Trades closed by then are
  fixed, with the wallet at that midnight, in the Lab's data folder (`checkpoints/<bot>.json`).
- **The next replay** starts at the cut with that wallet, and its trades are joined to the fixed ones
  (`live.fixed_through` says up to which day). A cut is dropped, and the bot replayed from its first day once, if its code,
  its replay method, its warm-up, Freqtrade's version or its first day changed.
- **The proof.** `LAB_FT=<python with freqtrade> python3 tests/test_lab_fixed_past.py` replays a test strategy on made-up
  candles from its first day and from a cut, candle by candle and minute by minute: the same trades, the same wallet, the
  same holding of the coins and the same published numbers.
- **Frozen.** A spot bot that fell more than 30% from a peak (the site's graveyard, which a bot never leaves) and a bot the
  lookahead check flagged are no longer replayed: their last record and curve stay published, with `frozen` (the day and
  why). They still count in the luck adjustment (their curve, flat since they froze).

Test: `python3 tests/test_lab_fixed_past.py` (rules, no Freqtrade).

## Warm-up as a live bot has it (since 2026-12-22)

Two mistakes, both ours:

- **The verdict came from the wrong column.** Freqtrade prints its warm-up table smallest number first (199, then the
  strategy's own number, then 499) and the Lab read the first column. A strategy that asks for 400 candles was judged at
  199. Of the 72 bots that failed on Dec 21, 16 ask for 210 to 1,500. The verdict now comes from the column marked "(from
  strategy)", and every failed check is run once more.
- **The replay started colder than a real bot does.** Freqtrade asks Binance for 1,000 candles at a time (499 on futures)
  and keeps them all, so a live bot starts with at least 999 closed candles (498) whatever its file asks for. The replay gave
  it only what the file asks for, often 20 or 30.

Now a record starts with what a live bot would have (`live_warmup()`), through a config file, never by editing the strategy:

- every new bot, from its first forward day, and every bot that starts a new record after being parked;
- a bot that fails the check at its own number, or that asks for no warm-up at all on 1h, 4h or 1d candles. Its record is
  replayed from the same first day, on the same code and candles, and it is checked again with the longer warm-up. If it still
  fails, that is its verdict: its indicators never settle.

A bot that passes at its own number keeps its record as it is. Frozen records and the AI league are not touched. Each record
that changed says so in the open data: `warmup` holds what the file asks for (`declared`), what it was given (`used`), since
when, why, and what the record said `before`. With fewer candles on disk than that (daily bots have about 900), it gets what
there is, so a record never loses its first days.

Test: `python3 tests/test_lab_warmup.py`.

## Live paper copies on Hyperliquid, and when a bot may be copied (since 2026-12-20)

Pro users will copy bots on Hyperliquid first, so a replay on Binance candles is not enough to offer a bot. Every bot at
a stage (Candidate, Proven on paper) gets a second live paper copy in the runner (`runner/hub.py`, folder `<bot>__hl`,
up to `RUNNER_HL_MAX`): the same frozen file, dry run, on Hyperliquid's USDC perpetuals at the bot's own leverage (1x for a
spot bot), so its prices, fees and hourly funding are a user's. A file that writes Binance's USDT pairs into its code, or
needs more history than Hyperliquid serves, can't run there and is listed under `refused` in runner/status.json.

Each day the Lab compares that copy with its replay of the same days (`live_copy_hl`, pairs lined up by coin) and works out
`copy_ready` for every bot at a stage: `ok` only with a Candidate stage, both checks clean, a record still running, and
14 days of the Hyperliquid copy within 2 points of the replay with at least 80% of its trades made, and, since 2026-12-22, a
record that isn't one lucky day: trades opened on 10 separate days, no single day above 40% of its profit, a trade in the last
14 days, and 30 more days after it became a Candidate over which it is up again after stressed costs; otherwise `needs` says
what is missing. The summary counts the copies and the bots ready (`minute_by_minute.live_copies_hyperliquid`,
`copy_ready`). Tests: `python3 tests/test_runner_hub.py`, `python3 tests/test_lab_copy_ready.py`.

## Checks, third round, and grid and DCA bots minute by minute (since 2026-12-20)

- **Lookahead checks, third round** (`CHECK_ROUND = 3`). On Dec 20, 45 spot bots had no lookahead verdict, and copying needs
  a clean one. Each gets its tries back once, and:
  - bots on 1h, 4h or 1d candles are checked over 180, then 365 days;
  - a bot that made too few trades is checked over every day of candles on disk, with Freqtrade's trade minimum at 5
    (default 10); the verdict says how many trades it rests on (`trades_checked`) and the minimum used (`min_trades`);
  - a bot that leaves its timeframe to the user is checked on the timeframe its backtest used;
  - a check that ran out of time gets twice as long on 6 coins.
- **When the lookahead check can't decide** (since 2026-12-27) and the warm-up check reports that the bot's own indicators use later
  candles, that settles it: the bot is flagged and never ranked (`lookahead_detail.found_by`). A lookahead check that passed still wins.
- **Grid and DCA bots** are replayed minute by minute when their last run took at most a minute (16 times that as the
  limit; a new one gets the whole limit). One whose last run was already minute by minute, and finished, stays on it
  however long it took (since 2026-12-24; four bots used to change method every day). If a record's replay method changes, its numbers are worked out again once and
  it says when (`method_changed`).
- **Copying** also needs a minute-by-minute replay (or a bot on 1-minute candles): a record settled candle by candle can
  get the order of a stop and a target wrong.

Tests: `python3 tests/test_lab_checks.py`, `python3 tests/test_lab_refusals.py`, `python3 tests/test_lab_copy_ready.py`.

## Seven markets by the minute, and what happens after an event (since 2026-12-31)

The Strategy Lab replays bots that trade one coin on one exchange from its candles. Three kinds of strategy never fit in there:
funding collected between two exchanges, price gaps between exchanges, and acting on events (a delisting notice, a theft, a wrapped
coin that breaks from the real one). Nobody sells yesterday's prices of seven markets, so `watch/` keeps them from now on.

- **`watch/watch.py`** (service `watch`): every minute the best bid and ask, funding and trading of every dollar future at Binance,
  Bybit, OKX, Hyperliquid, trade.xyz (Hyperliquid's market for stocks, metals and energy), Bitget and Gate, Binance's spot pairs,
  and the pool prices of wrapped coins and dollars (`watch/links.json`, through DefiLlama). About 14 requests a minute in all, one
  or two per exchange (`watch/venues.py`).
- **Events:** a coin that moves 5% or more against the others within 15 minutes; 1% or more between two exchanges, two minutes in a
  row; a wrapped coin or a dollar 2% off, three minutes in a row; an exchange's notice (listing, delisting, tag, new or ending
  future: Binance's own Telegram channel, Bybit's and OKX's announcement endpoints, `watch/notices.py`); a new future; an end date.
- **Follow-up:** each event's coin on every exchange from the first minute to seven days later, with the highest and lowest price
  until then, the funding a holder paid and the other coins over the same time. Minutes we missed stay empty.
- **Another coin under the same ticker** is left out until its price has been with the others' for an hour.
- Published: `watch/status.json`, `watch/events.json` (being followed), `watch/events/<day>.json` (finished that day),
  `watch/days/<day>.json` (gaps and funding by coin). The raw minutes stay on the server, about 15 MB a day (`unpack()` in `watch.py`).

`past/` (service `past`) asks the same questions of the past, as far as it is on record: **`past/moves.py`** finds every sudden move
of a single coin since 2021 in Binance's public 5-minute files, coins it has since taken off included, with what came after;
**`past/funding.py`** reads what holders paid, and daily prices, at Bybit, Gate, Hyperliquid and trade.xyz. The first run takes about a day at a
polite pace, later ones a few minutes a week. Published: `past/status.json`, `past/moves/<month>.json.gz`, `past/funding-<exchange>.json.gz`.

Since January 2, 2027 three more: **`past/settled.py`** reads what settled prediction markets cost on every Monday they were open, and how they ended (Kalshi
with bid and ask, Polymarket with its price, markets open eight days or more with real trading). **`past/options.py`** reads what options on Bitcoin and Ether
traded at on every Friday since November 2024 (Deribit gives nothing older), and what they were settled against. **`past/leads.py`** reads every position OKX's lead traders closed, about
three months back and weekly from then on; traders are numbers in the published file. Published: `past/settled/<venue>-<year>.json.gz`,
`past/options/<coin>-<year>.json.gz`, `past/options/delivery.json`, `past/leads/okx.json.gz`. The first run takes about two days at a polite pace.

`holders/` (service `holders`) keeps what can't be read afterwards: **`holders/recorder.py`** asks every hour what three groups of Hyperliquid accounts hold: the top
traders we follow, the 200 biggest losers of the last 30 days and 200 busy ones at random, picked on the first day of a month. Single positions stay on the
server; published are sums per coin and group: `holders/<day>.json.gz`, `holders/status.json`.

`quotes/` (service `quotes`) does the same for prediction markets: **`quotes/recorder.py`** writes down once a day at 12:00 UTC what every open market on
Polymarket and Kalshi costs: bid, ask, volume, and at Polymarket the price at which $100 of Yes or No could really be bought from the order book right then. Markets made for less than
eight days are left out. Results come later from `past/settled.py`, by the same ids. Published: `quotes/<day>.json.gz`, `quotes/status.json`.

None of them knows a strategy or trades anything. Tests, no network: `python3 tests/test_watch.py`, `python3 tests/test_past.py`, `python3 tests/test_settled_options_leads.py`,
`python3 tests/test_quotes.py`.

## What cannot be fetched again

Anyone can replay a public strategy on Binance's public candles. These can't be rebuilt by anyone once the moment has passed, so
none of them is ever deleted:

- **Order books, every 15 minutes:** Binance for the Lab's 20 coins (`costs/books-<day>.jsonl` in each lab's data folder, since
  2026-12-03; packed to `.jsonl.gz` after 30 days, about 140 KB a day per lab) and Hyperliquid for its busiest markets
  (`hl-recorder/costs/`, since 2026-12-09).
- **Hyperliquid's 1-minute candles:** its API only serves the most recent ones (`hl-recorder/`, since 2026-12-06).
- **Prices of seven markets by the minute** (`watch/raw/<day>/`, since 2026-12-31).
- **Bid, ask and depth of every open prediction market** at 12:00 UTC (`quotes/<day>.json.gz`, since January 2027): once a market is settled, Polymarket only gives one price per day.
- **Fills of the live paper copies** (`runner/<bot>/events.jsonl`).
- **Who was on the copy-trading lists each day**, including the ones that vanished later: OKX, Hyperliquid, Polymarket, and Bybit
  (`bybit-traders/days/<day>.json.gz`, since 2026-12-22; before that only the traders we still follow).
- **Vault share prices**, below. They are the only ones with a copy off this server so far.

### Vault share prices

The daily share prices behind our own vault records (Paradex, Orderly, Kamino, Lagoon, dHEDGE): a past day's price is gone once
the day is over. They live in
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
- `strategy-lab/realism.py` (2026-12-03, from the Dec 1 audit): what a forward record is worth once the backtester's kindness is taken out, worked out from each record's own trades and candles on disk, so the daily run does not get longer. Both labs sample Binance's order book for their 20 coins every 15 minutes (`costs/` in each lab's data folder; every day is kept since 2026-12-22, packed after 30 days) and publish the cost model they used at `strategy-lab/costs.json` and `strategy-lab-futures/costs.json`. Each result gets `realism`: `after_costs` (market orders pay the median cost of crossing the book for that size; a limit order counts only if the price went at least one tick through it within its candle and the next, so an entry that was only touched is dropped and an exit that was only touched is moved; `profit_total_stressed` charges every fill the 90th-percentile cost), `holding` (the 20 coins held with the strategy's own exposure, hour by hour), `twins` (the share of 1,000 random-entry twins it beats: same coins, lengths, stakes, leverage and fees, random entry minutes, seeded by name and day; `twins.shifted`, since 2026-12-27, is the harder version readers on Reddit asked for: the whole list of trades slides together by one random amount of time, so bunched entries stay bunched. For information, no stage uses it) and `luck` (the deflated Sharpe ratio of Bailey and Lopez de Prado across every strategy with 10 or more days of record). Then `stage` (testing, candidate, proven_paper) and `stage_needs`, the rules not met yet, in words. Between daily runs, after the lookahead backlog, each strategy gets Freqtrade's recursive analysis once (`recursive_ok`: every indicator within 1% of its value with 499 candles of warm-up). Tests, no network: `python3 tests/test_lab_realism.py`.
- `strategy-lab/league/` (2026-11-22): the AI league's frozen bots, one folder per season, run on the leverage board with their own table (`league` in its results.json). How: `strategy-lab/league/README.md`. Tests: `python3 tests/test_league.py`, `python3 tests/test_league_files.py` (each bot file is its answer byte for byte), and the offline harness runs a test season.
- `strategy-lab-futures` (compose.yaml, same `strategy-lab/lab.py` with `LAB_MODE=futures`): the leverage board. Binance USDT perpetual futures, isolated margin, $1,000 paper wallet, funding fees and liquidations included, shorting allowed. It runs the official collection's futures strategies and our own leverage ladder in `strategy-lab/baselines-futures/` (holding Bitcoin, a long-and-short trend rule and RSI dip buying, each at several leverage levels). Results: https://workers.tradingagentstack.com/strategy-lab-futures/results.json Never ranked together with the spot lab. Both labs publish `max_drawdown_marked`: the worst drop of the wallet with open positions valued every hour, next to Freqtrade's own drawdown, which only moves when a trade closes.
- `bybit/traders.py` (deploy.sh, daily after 01:45 UTC): the lead traders Bybit recommends for Classic copy trading (a short list chosen by Bybit, not a full leaderboard), from the unsigned route Bybit's own AI connector uses. No key. Bybit refuses US servers, so it can only run here. It keeps Bybit's own 30-day figures, works out a worst drop from Bybit's 30-point ROI curve only when its reading of that curve lands on Bybit's own 30-day ROI, saves each day's return so a record can grow past 30 days, and follows every trader from the day it was first recommended. Publishes `bybit/traders.json` and `bybit/status.json` (health, how the curve was read, and the first row's number formats without names). Tests: `tests/test_bybit_traders.py`.
- `funding/carry.py` (deploy.sh, daily after 02:00 UTC): funding-rate history for the biggest coins on Hyperliquid, Binance, Bybit and dYdX (dYdX: BTC, ETH, SOL), from each venue's public API, kept on the server and topped up daily (the first run reads a year). Publishes `funding/carry.json`: each venue and coin's average funding as a yearly rate over 7, 30, 90 and 365 days, and the plain delta-neutral carry (hold the coin, short its perp) as a return and worst drop over 90 and 365 days, net of a 0.30% round trip, with what it leaves out spelled out. Health in `funding/status.json`. No key. Tests: `tests/test_funding_carry.py`.
- `polymarket/traders.py` (deploy.sh, daily after 01:30 UTC): Polymarket's top traders, from the documented routes of Polymarket's public Data API (`/v2/leaderboard`, `/v2/user-pnl`, `/v2/user-stats`, `/v2/value`). It takes the 50 wallets with the biggest 30-day profit and works out, in dollars, each wallet's lifetime profit, the highest it has been, the most it has given back from a high, and the share of lifetime profit that came from its single biggest win. There is no percentage return: Polymarket does not publish deposits and withdrawals, so the money a wallet worked with is unknown. A wallet that drops off the list is followed for 90 more days. Results: https://workers.tradingagentstack.com/polymarket/traders.json Health: https://workers.tradingagentstack.com/polymarket/status.json Test, no network: `python3 tests/test_pm_traders.py`.
- `probes/bybit_copytrading.sh` (deploy.sh, hourly): asks Bybit's two public copy-trading lists whether they answer from this server (from GitHub's US servers they answer HTTP 403). Writes status, list lengths and field names only to https://workers.tradingagentstack.com/probe-bybit.json
- `hyperliquid/traders.py` (deploy.sh, daily after 01:15 UTC): Hyperliquid's top traders. It reads Hyperliquid's public leaderboard, takes the 50 wallets with the biggest 30-day profit among accounts holding $100,000 or more (our choice, written into the output), and works out each wallet's record from Hyperliquid's own account history: return, worst drop and Bitcoin over the same dates, with deposits and withdrawals not counted as profit. A wallet that later drops off the list is still followed for 90 days, so the list can be shown again later with the ones that fell away. Results: https://workers.tradingagentstack.com/hl/traders.json Health: https://workers.tradingagentstack.com/hl/status.json No keys; addresses and display names are Hyperliquid's public leaderboard data. Test, no network: `python3 tests/test_hl_traders.py`.
- `vaults/scan.py` (deploy.sh, daily after 00:45 UTC): vaults and automated strategies on more venues, from each venue's own public API with no keys: Paradex vaults (Starknet perps), Orderly strategy vaults, Kamino automated liquidity strategies (Solana), GRVT strategy vaults and Hibachi vaults (perp DEXs that publish each vault's share price since launch, so the record covers the whole life of the vault), Lagoon on-chain vaults ($100k+, all chains, with the curator and strategy type), and Metric pools ($50k+; a DEX on Ethereum, BNB Chain and Robinhood Chain where a curator or market maker runs each pool's pricing. A pool has no share price, so those rows carry Metric's own figures and no record of ours). Raw lists stay on the server; https://workers.tradingagentstack.com/vaults/<venue>.json has the ones with real money in them, each with the venue's own figures labelled as the venue's and our own record (return, worst drop, annualised from 30 days, last 90 days) computed from the venue's share-price history where it publishes one, otherwise from the daily share prices we save. `computed_from` says which. On-chain strategy vaults (`vaults/onchain_vaults.json`: ERC-4626 vaults with trading-type strategies on Ethereum, Base, Arbitrum and BNB Chain, from the strategy tags in Trading Strategy's open-source [web3-ethereum-defi](https://github.com/tradingstrategy-ai/web3-ethereum-defi), MIT licence) are read straight from the chain through public RPC endpoints: share price from `convertToAssets`, size from `totalAssets` priced with DefiLlama's public price API. Their record starts on the day we start saving prices, since the free public endpoints don't serve old blocks. Kamino Earn (`kamino-earn`, added 2026-11-13) is the second Solana venue: vaults where a curator spreads one token across Kamino's lending markets; the record is computed from Kamino's own daily value per share, in the vault's own token, over the last 365 days. Test, no network: `python3 tests/test_kamino_earn.py`.
- `runner-signals` (compose.yaml, runner/hub.py, always on since 2026-12-09): part 1 of the runner, which will let a Strategy Lab bot trade on a user's own account, and the check on the lab's own accuracy. It runs a live paper copy of the lab's best bots: every bot at a stage (proven on paper, then candidate), then records that are up after stressed costs with both checks passed, up to `RUNNER_MAX` (6), plus any named in `runner/strategies.json` while there is room. Each copy is its own Freqtrade process (2026.10, the lab's version, with the lab's compatibility layer) on the lab's own frozen file (refused if its SHA-256 differs from the one the lab recorded) and the lab's config, and Freqtrade's webhook posts every fill to a collector on 127.0.0.1. A new copy starts at the next 00:00 UTC (`started.json`), so the lab's replay of the same days starts as empty as the copy did; a copy idle for over an hour starts over (its old folder is kept aside). When the lab's results change which bots qualify, the hub restarts with the new list. Fills are kept on the server and published at https://workers.tradingagentstack.com/runner/signals.json (status: `runner/status.json`). Paper money, no keys. The executor that copies fills into users' accounts needs keys, so it is not here and will never run on this server: `runner/DESIGN.md`. Test, no network: `python3 tests/test_runner_hub.py`.
- Engine fixes (2026-12-09, `strategy-lab/lab.py` and `realism.py`): the daily run replays `LAB_RUN_WORKERS` strategies at once (3 spot, 2 leverage), each in its own backtest folder; a replay killed while others ran goes again alone before it counts against the strategy. The forward record is replayed with 1-minute candles inside each of the strategy's candles (`detail: "1m"` in the result) except for 1-minute strategies, bots that add to their positions (grid and DCA: over 14 times slower in a test) and any whose minute-by-minute run exceeds its budget (six times its last run, at least 240 seconds); those say why in `detail_note`. The AI league keeps its season's method. The labelled 45-day backtest is refreshed every 7 days (`as_of`), spread over the week. `realism.size_limit`: for a record up after stressed costs, the result at paper wallets from $1,000 to $100,000 with every order paying the stressed cost of its larger size, and the largest wallet still up (`estimated` when orders pass the largest sampled size). `live_copy`: each live paper copy against the lab's replay of the same days (from the copy's first midnight): both results, the gap in points of the $1,000 wallet, trades matched within one candle, missed and extra. Tests: `tests/test_lab_realism.py`, `tests/test_lab_refusals.py`; the offline harness runs three workers.
- `market/futures_daily.py` (deploy.sh, every ten minutes until yesterday is there, 2026-12-30): one file a day with every Binance USDT perpetual: its own candle, the spot candle of the same coin and the funding paid that day, from June 15, 2026 on. `market/days/<day>.json`, `market/coins.json` (the first day each spot pair traded) and `market/status.json`. A day is written once and never changed. Since 2026-12-31 the same for Binance's futures on stocks, funds, metals and energy, in `market/stocks/days/<day>.json`. No key. Tests: `tests/test_futures_daily.py`.
- `hl-recorder` (compose.yaml, hlrec/recorder.py, 2026-12-09): Hyperliquid's own candles (Freqtrade's own download code in futures mode through `hlrec/ftdl.py`, because `freqtrade download-data` refuses Hyperliquid for keeping only recent candles; twice a day, 1m to 1d, with mark prices and funding) and order books (every 15 minutes, the lab's cost rows) for the 20 most-traded crypto perps and the 15 most-traded markets of the stock dex `xyz` (trade.xyz: stock, index and commodity perps), chosen through CCXT so the names are Freqtrade's, and kept while listed. Hyperliquid's API only serves its most recent candles, so this keeps them from now on, for replaying Lab bots on Hyperliquid later. It restarts itself when its code changes. No keys. Status: https://workers.tradingagentstack.com/hl-recorder/status.json Test, no network: `python3 tests/test_hl_recorder.py`.
