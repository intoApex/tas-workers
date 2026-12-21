# Community collections

One JSON file per GitHub repo of Freqtrade strategies. The Lab (lab.py `load_collections`, `fetch_pinned`) reads each repo once
at the pinned commit, never a newer one, and reads every file before it is admitted (`admit()`: only the libraries a strategy
needs, no files, commands or network). Since 2026-12-21 (Ahsen: "cast a wider net"):

- `board`: "both" sends each file to the board it can run on: code that sets `can_short = True` to the leverage board, the
  rest to spot. "spot" or "futures" takes only that board's files.
- Admitted files wait in a queue and at most `LAB_COLLECTION_PER_DAY` (25) start each run: oldest first, then the highest
  `priority`. Each meets the -15% gate on its first run like any new bot.
- A file with the same code as one already here (comments, spacing and class names aside) or a class name already here is not
  admitted; the reason is in `not-admitted.json`.
- Fields: `repo`, `commit` (40 hex), `folders` (path prefixes inside the repo, "" for all), `extra` (extra imports or calls
  allowed for this source only, rarely needed), `board`, `priority`, `added`, `why`, `found_by`.

The daily strategy scout may add files here, like files in `scouted/`: never edit or delete one that is on main. A newer
version of a repo is a new file with the new commit.
