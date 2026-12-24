# Community collections

One JSON file per GitHub repo of Freqtrade strategies. The Lab (lab.py `load_collections`, `fetch_pinned`) reads each repo once
at the pinned commit, never a newer one, and reads every file before it is admitted (`admit()`: only the libraries a strategy
needs, no files, commands or network). Since 2026-12-21 (Ahsen: "cast a wider net"):

- `board`: "both" sends each file to the board it can run on: code that sets `can_short = True` to the leverage board, the
  rest to spot. "spot" or "futures" takes only that board's files.
- Admitted files wait in a queue. Since 2026-12-23 the Lab tests them all day between its daily runs: each gets its 45-day
  backtest alone in its own folder, highest `priority` first (`gate_round`). The next daily run starts a forward record for the
  ones past the gate (better than -15%, or than their own coins did when those fell further), best backtest first (at most `LAB_COLLECTION_PER_DAY`, 60, and 10 once a run takes over
  `LAB_RUN_ROOM` seconds), and lists the others as parked with their numbers. A file that doesn't run or doesn't finish, or
  that makes exactly the same trades as another, is not admitted, with the reason. Progress, day by day:
  https://workers.tradingagentstack.com/strategy-lab/queue.json (and `strategy-lab-futures/`).
- A new file here is read within minutes, not at the next daily run.
- A file with the same code as one already here (comments, spacing and class names aside) or a class name already here is not
  admitted; the reason is in `not-admitted.json`.
- Fields: `repo`, `commit` (40 hex), `folders` (path prefixes inside the repo, "" for all), `extra` (extra imports or calls
  allowed for this source only, rarely needed), `board`, `priority`, `added`, `why`, `found_by`.

The daily strategy scout may add files here, like files in `scouted/`: never edit or delete one that is on main. A newer
version of a repo is a new file with the new commit.

Finding more: `python3 strategy-lab/find_collections.py --taken <names in the Lab> --min 3 --write 10` searches GitHub, reads each
repo without running it, counts what the Lab doesn't have yet and writes the files. On 2026-12-23 it read 1,151 repos and
found 299 with something new; the 118 with three or more were added.
