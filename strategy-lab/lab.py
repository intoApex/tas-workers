"""TAS Strategy Lab: forward tests of public open-source strategies on public market data. No keys.

Each strategy is scored only on candles from after the day it was added here (out of sample), with
Binance spot fees, the same 20 pairs, $1,000 paper wallet and 5 open trades for every strategy.
Strategies are checked once with Freqtrade's lookahead analysis; any that peek at future candles are flagged.
A strategy's file is frozen on the day it is added: it is never replaced afterwards, and its SHA-256 is kept in the
registry and published with its result, so a record always belongs to the code that produced it.
Community collections are pinned to one commit each and every file is read (not run) before it is admitted: it may only
import the libraries a strategy needs, and may not open files, run commands or reach the network.
A strategy that times out or is killed three runs in a row is retired, so one heavy file cannot stall the lab.
Our own baselines (hold, moving-average cross, dip buying, breakout and a coin-flip control) live in baselines/.
Raw data stays on the server; /public/strategy-lab/results.json holds the per-strategy results.
"""
import ast, csv, datetime as dt, glob, hashlib, io, json, os, re, shutil, statistics, subprocess, sys, threading, time, urllib.request, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import realism  # costs, the trade-through rule, matched holding, random-entry twins, the luck adjustment, stages (2026-12-03)

# Two labs share this file, each in its own container with its own folders and results:
# "spot" is the Strategy Lab; "futures" is the leverage board (Binance USDT perpetuals, isolated margin, shorting allowed).
MODE = os.environ.get("LAB_MODE", "spot"); FUT = MODE == "futures"
UD = "/freqtrade/user_data"
CFG = "/app/config-futures.json" if FUT else "/app/config.json"
# Added to the config for a strategy that sets market orders (see backtest()). Same folder as this file, so tests find it too.
MARKET_CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "market-orders.json")
MARKET_NOTE = 'market orders; run with price_side "other"'
PUB = "/public/strategy-lab-futures" if FUT else "/public/strategy-lab"
_OFFICIAL = "https://codeload.github.com/freqtrade/freqtrade-strategies/zip/refs/heads/main"
SOURCES = [  # (label, zip url, path prefix inside the zip that holds strategies)
    ("freqtrade/freqtrade-strategies:futures/", _OFFICIAL, "freqtrade-strategies-main/user_data/strategies/futures/"),
] if FUT else [
    ("freqtrade/freqtrade-strategies:", _OFFICIAL, "freqtrade-strategies-main/user_data/strategies/"),
]
SKIP_DIRS = () if FUT else ("futures/", "hyperopts/", "lookahead_bias/")
LA_PAIRS = ["BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT"] if FUT else ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
# Community collections: (owner/repo, commit, path prefixes inside the repo to read, extra imports or calls allowed for this source).
# Each is pinned to one commit, so what runs here is exactly what was read when the line was added, and it is fetched once.
# To take a newer version of a collection, add a new line with the new commit: files already here stay frozen.
PINNED = [
    # NostalgiaForInfinity: the three current generations. It keeps a small cache file next to the strategy and sets its
    # parameters by name, so this one source may use pathlib, rapidjson, getattr and setattr.
    ("iterativv/NostalgiaForInfinity", "75790918caac247449993f37fca94b9eeea07235",
     ("NostalgiaForInfinityX6.py", "NostalgiaForInfinityX7.py", "NostalgiaForInfinityX8.py"), ("pathlib", "rapidjson", "getattr", "setattr", "__getattribute__")),
    ("ssssi/freqtrade_strs", "3ed699f6773bd3db4526eb31bd6d459b95fd2bc2", ("binance/", "ClucHAnix/"), ()),
    ("jilv220/freqtrade-stuff", "786f1e7cdea930dc7bfc4fe926e8a9629514e27d", ("",), ()),
    ("paulcpk/freqtrade-strategies-that-work", "1e154a2f6b9aeecbaacb7db5ed6b866603daee2c", ("",), ()),
    ("brookmiles/freqtrade-stuff", "1f52e1feb037b0f1851ce85c8471e7b3e6969bd4", ("strategies/",), ()),
    ("i1ya/freqtrade-strategies", "4bf648ce0251225ba2237e343ba3f692b761f964", ("",), ()),
    ("hansen1015/freqtrade_strategy", "4b7d342c2a5c6664c00b6a1855e7354a2ffd8225", ("",), ()),
    ("werkkrew/freqtrade-strategies", "582e9649a88623b6f85f03a63bfa68410cd8ad8a", ("strategies/",), ()),
    ("phuchust/freqtrade_strategy", "4a0176ed284379a060262d5943394f2ca056d3d7", ("",), ()),
]
PINNED_SKIP = ("test", "hyperopt", "futures", "lookahead", "/old/", "deprecated")
# More collections (2026-12-21, owner: "we need to cast a wider net... our discovery needs to be great"). One JSON file per
# repo in strategy-lab/collections/ (README there): repo, commit, folders, extra, board ("spot", "futures" or "both"), added,
# why. The daily scout adds them like scouted files. A file whose code sets can_short = True goes to the leverage board, any
# other to spot ("both" routes each file; "spot" or "futures" takes only its own). Admitted files wait in a queue and at most
# COLLECTION_PER_DAY start each run, oldest first, through the gate (PARK_BAR) like any new bot. A file whose code is the same as
# one already here (comments, spacing and class names aside) is not admitted: community repos copy each other a lot.
COLLECTIONS = os.environ.get("LAB_COLLECTIONS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "collections"))
COLLECTION_PER_DAY = int(os.environ.get("LAB_COLLECTION_PER_DAY", "60"))  # 25 until 2026-12-23
# Tested between the runs (2026-12-23, owner: "we need to constantly be testing new strategies"). Until then a queued file met the
# -15% gate inside the daily run, 25 a day: about 750 files would have taken a month, and three of the first 25 that never
# finish cost the Dec 22 run 5,500 of its 18,300 worker-seconds. The lab is idle about 20 hours a day, so now every queued file gets its 45-day backtest then, alone in its own folder
# (gate_round), and the daily run only takes in files that have one:
#  - past the bar: it starts a forward record, best backtest first, at most COLLECTION_PER_DAY strategies a run and only
#    ROOM_TIGHT once a run takes longer than RUN_ROOM seconds (each running record is replayed every day, and the spot run
#    has to be done before the leverage board's starts);
#  - at or below the bar, or too quiet: listed as parked with its numbers, at most PARKED_PER_DAY a run. It costs the run nothing;
#  - it doesn't run, or doesn't finish: not admitted, with the reason. It used to take a place on the board as an error;
#  - its backtest made exactly the trades and the result of another file's: not admitted, the same bot under another name.
# The backtest is the one the daily run would have done (same window, coins, rules and minute-by-minute settling) and the bot's
# page shows the day it ran. Parked bots due a retest get it here too, the day before.
GATE_BETWEEN = os.environ.get("LAB_GATE_BETWEEN", "1") != "0"
GATE_FRESH_DAYS = 7     # a waiting file's backtest is run again after this many days
GATE_TRIES = 2          # tries for a file whose backtest was killed (out of memory, or the lab stopped)
GATE_SOURCES = 25       # collections read per round, so a long list of new ones doesn't hold the checks up
NAMES_ROUND = 1         # see reread_same_names
PARKED_PER_DAY = int(os.environ.get("LAB_PARKED_PER_DAY", "200"))
RUN_ROOM = int(os.environ.get("LAB_RUN_ROOM", "6600"))
ROOM_TIGHT = 10
_SHORTS = re.compile(rb"^\s*can_short\s*(?::\s*bool\s*)?=\s*True", re.M)

_PRIORITY = {}

def load_collections():
    """[(repo, commit, folders, extra, board)] from strategy-lab/collections/*.json; a malformed file is skipped and logged."""
    out = []
    for f in sorted(glob.glob(os.path.join(COLLECTIONS, "*.json"))):
        try:
            c = json.load(open(f))
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", c["repo"]) or not re.fullmatch(r"[0-9a-f]{40}", c["commit"]): raise ValueError("repo or commit")
            board = c.get("board", "both")
            if board not in ("spot", "futures", "both"): raise ValueError("board")
            out.append((c["repo"], c["commit"], tuple(c.get("folders") or ("",)), tuple(c.get("extra") or ()), board))
            _PRIORITY[c["repo"] + "@" + c["commit"]] = int(c.get("priority") or 0)
        except Exception as e:
            log("collection file skipped:", os.path.basename(f), repr(e)[:120])
    return out

def code_key(raw, classes):
    """The code with comments, spacing and its class names taken out: two files with the same key are the same strategy."""
    t = re.sub(rb"#[^\n]*", b"", raw)
    for c in sorted(classes, key=len, reverse=True): t = re.sub(rb"\b" + re.escape(c.encode()) + rb"\b", b"X", t)
    return hashlib.sha256(re.sub(rb"\s+", b"", t)).hexdigest()

def rename_classes(raw, names):
    """The file with these strategy classes called something else: {old: new}. Only the class statement and the places the code
    uses the class by name change; attributes (ta.EMA), strings and comments stay. None if the result isn't what was asked for."""
    try: tree = ast.parse(raw)
    except (SyntaxError, ValueError): return None
    lines, at = raw.splitlines(keepends=True), []
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.name in names:
            m = re.compile(rb"class\s+" + re.escape(n.name.encode()) + rb"\b").search(lines[n.lineno - 1], n.col_offset)
            if not m: return None
            at.append((n.lineno, m.end() - len(n.name.encode()), n.name))
        elif isinstance(n, ast.Name) and n.id in names: at.append((n.lineno, n.col_offset, n.id))
    for line, col, old in sorted(set(at), reverse=True):
        b = lines[line - 1]; o = old.encode()
        if b[col:col + len(o)] != o: return None
        lines[line - 1] = b[:col] + names[old].encode() + b[col + len(o):]
    out = b"".join(lines)
    try: left = {n.name for n in ast.walk(ast.parse(out)) if isinstance(n, ast.ClassDef)}
    except (SyntaxError, ValueError): return None
    return out if set(names.values()) <= left and not left & set(names) else None

def own_names(repo, classes, have):
    """A free name for each class whose name is taken: <Name>_by_<GitHub name>, with a number if that is taken too."""
    who, out, used = re.sub(r"[^A-Za-z0-9]", "", repo.split("/")[0]) or "github", {}, set(have) | set(classes)
    for c in classes:
        if c not in have: continue
        n, k = f"{c}_by_{who}", 2
        while n in used: n, k = f"{c}_by_{who}_{k}", k + 1
        out[c] = n; used.add(n)
    return out

def reread_same_names(reg):
    """Once (2026-12-29): files refused only because a bot with the same class name was here already. On Dec 28 that was 4,329
    files, and 713 of them hold code the Lab has never run. Their refusals are dropped and their repos read again, GATE_SOURCES a
    round; a file that is here already, or was refused for another reason, is passed over."""
    if reg.get("names_round", 0) >= NAMES_ROUND: return 0
    reg["names_round"] = NAMES_ROUND; rejected = reg.setdefault("rejected", {}); again = set()
    pinned = {r + "@" + c for r, c, *_ in PINNED}
    for label in [k for k, v in rejected.items() if v.startswith("a strategy with the same name")]:
        key = label.split(":", 1)[0]
        if key in pinned: continue  # the first nine sources go straight on the board, so they keep their old answer
        rejected.pop(label); again.add(key)
    reg["reread"] = sorted(set(reg.get("reread") or []) | again)
    reg["pinned_done"] = [k for k in reg.get("pinned_done") or [] if k not in again]
    if again: log("same names:", len(again), "repos will be read again")
    return len(again)

def code_keys(reg):
    """The key of every strategy file here or queued, built once and then kept up to date."""
    ck = reg.setdefault("code_keys", {})
    if not ck:
        for f in glob.glob(os.path.join(UD, "strategies", "*.py")) + glob.glob(os.path.join(UD, "queue", "*.py")):
            raw = open(f, "rb").read()
            cl = re.findall(r"^class\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", raw.decode("utf-8", "replace"), re.M)
            ck.setdefault(code_key(raw, cl), os.path.basename(f))
    return ck

def drop_queued(reg, name, why):
    """A queued file that won't be admitted after all, with the reason."""
    item = reg["queue"].pop(name); reg.setdefault("rejected", {})[item["label"]] = why[:300]
    try: os.remove(os.path.join(UD, "queue", name))
    except OSError: pass

def read_queue(reg):
    """The strategy classes of every queued file, kept with it. A file queued before 2026-12-23 is read again here, because
    the read got stricter that day and it hasn't run yet."""
    for name, item in list(reg.setdefault("queue", {}).items()):
        if item.get("classes") is not None: continue
        try: why, item["classes"] = admit(open(os.path.join(UD, "queue", name), encoding="utf-8", errors="replace").read())
        except OSError: why = "its file is gone"
        if why: drop_queued(reg, name, why)

def pretest_fresh(p, today):
    """A 45-day backtest done between the runs that is still recent enough to stand for the daily run's own."""
    try: return bool(p) and 0 <= (today - dt.date.fromisoformat(p["on"])).days <= GATE_FRESH_DAYS + 1
    except (KeyError, ValueError, TypeError): return False

def starts_allowed():
    """How many strategies may start a record this run: COLLECTION_PER_DAY, or ROOM_TIGHT once the last run took too long."""
    try: secs = int(json.load(open(os.path.join(PUB, "status.json"))).get("seconds") or 0)
    except Exception: secs = 0
    return min(ROOM_TIGHT, COLLECTION_PER_DAY) if secs > RUN_ROOM else COLLECTION_PER_DAY

def start_queued(reg, today):
    """Move queued collection files into the lab. Returns how many. With GATE_BETWEEN only files whose 45-day backtest is in:
    those with a strategy past the bar first, the steadiest years first (start_rank), then the ones to list as parked (see GATE_BETWEEN).
    Without it, COLLECTION_PER_DAY a run, oldest first."""
    q = reg.setdefault("queue", {})
    def move(name):
        src, dest = os.path.join(UD, "queue", name), os.path.join(UD, "strategies", name)
        item = q.pop(name)
        if not os.path.exists(src): return False
        if os.path.exists(dest): os.remove(src); return False
        os.replace(src, dest); reg["files"][name] = item["label"]
        for c, p in (item.get("pretest") or {}).items(): reg.setdefault("pretests", {})[c] = dict(p, file=name)
        return True
    if not GATE_BETWEEN:
        n = 0
        for name in sorted(q, key=lambda k: (q[k].get("queued", ""), -int(q[k].get("priority") or 0), k)):
            if n >= COLLECTION_PER_DAY: break
            n += move(name)
        if n: log("collections: started", n, "queued files;", len(q), "still waiting")
        return n
    ready = {}  # file -> (its strategies past the bar, the best of their backtests)
    for name, item in q.items():
        ps = item.get("pretest") or {}
        if not ps or any(c not in ps for c in item.get("classes") or []) or not all(pretest_fresh(p, today) for p in ps.values()): continue
        good = [start_rank(p["bt"], long_of(reg, c, name)) for c, p in ps.items() if p["bt"].get("status") == "ok" and not park_new(p["bt"], today, long_of(reg, c, name), past_lost(reg, c, name))]
        ready[name] = (len(good), max(good) if good else None)
    n = started = parked = 0; room = starts_allowed()
    for name in sorted((k for k in ready if ready[k][0]), key=lambda k: (tuple(-x for x in ready[k][1]), k)):
        if started >= room: break
        if move(name): started += ready[name][0]; n += 1
    for name in sorted(k for k in ready if not ready[k][0]):
        if parked >= PARKED_PER_DAY: break
        if move(name): parked += 1; n += 1
    if n: log("collections:", started, "strategies start,", parked, "files listed as parked;", len(q), "still in the queue; room for", room)
    return n
ALLOW_IMPORTS = {"freqtrade", "pandas", "numpy", "talib", "technical", "pandas_ta", "ta", "scipy", "numba", "datetime", "typing", "functools", "logging",
                 "math", "abc", "warnings", "decimal", "copy", "enum", "collections", "operator", "itertools", "re", "statistics", "dataclasses",
                 "__future__", "time", "random", "json", "hashlib", "cachetools", "dateutil", "arrow", "pytz"}
BAD_CALLS = {"eval", "exec", "compile", "__import__", "open", "input", "breakpoint", "globals", "locals", "vars", "getattr", "setattr", "delattr"}
BAD_ATTRS = {"__subclasses__", "__globals__", "__builtins__", "__import__", "__code__", "__getattribute__", "__reduce__", "__dict__", "system", "popen"}
# 2026-12-12 (lockdown before strategy submissions are promoted): reading or writing files and URLs through pandas, numpy or
# Freqtrade's helpers. open() and the os, io, pathlib, urllib and requests imports were already refused; these were the ways
# left to fetch a URL (pd.read_csv("https://...")), unpickle data (read_pickle) or overwrite another bot's results.
# admit() runs once, when a file is first taken in, so bots already in the lab are not re-judged by this list.
BAD_ATTRS |= {"read_csv", "read_json", "read_html", "read_xml", "read_pickle", "read_parquet", "read_feather", "read_orc", "read_excel",
              "read_hdf", "read_sql", "read_sql_query", "read_sql_table", "read_table", "read_fwf", "read_stata", "read_sas", "read_spss",
              "read_clipboard", "to_csv", "to_json", "to_html", "to_xml", "to_pickle", "to_parquet", "to_feather", "to_orc", "to_excel",
              "to_hdf", "to_sql", "to_stata", "to_clipboard", "loadtxt", "genfromtxt", "fromfile", "tofile", "memmap", "savetxt", "savez",
              "savez_compressed", "load", "save", "file_dump_json", "file_dump_joblib", "file_load_json", "json_load", "urlopen"}
# 2026-12-23, before a few hundred less-known repos were let in: the ways round the lists above. A module that a strategy may import
# often imports os or sys itself (pd.io.common.os, logging.sys.modules), numpy and logging can open files and sockets, and
# operator.attrgetter, pd.eval and df.query take names as text. Of the 1,457 files read that day, 8 lose out.
BAD_ATTRS |= {"os", "_os", "sys", "_sys", "io", "_io", "subprocess", "socket", "shutil", "builtins", "_builtins", "importlib", "ctypes", "ctypeslib",
              "codecs", "modules", "inspect", "pickle", "pathlib", "tempfile", "multiprocessing", "threading", "asyncio", "urllib", "requests",
              "runpy", "pty", "environ", "f2py", "distutils", "npyio", "DataSource", "handlers", "FileHandler", "basicConfig", "attrgetter",
              "methodcaller", "get_type_hints", "ForwardRef", "eval", "query"}
STRIKES = 3  # runs in a row a strategy may time out or be killed before it is retired
BT_TIMEOUT = int(os.environ.get("LAB_BT_TIMEOUT", "900"))
LOOKAHEAD_TRIES = 2
# The checks' second round (2026-12-06). On Dec 6, 135 spot strategies had no lookahead verdict and 156 no warm-up verdict:
#  - the lookahead check looked at 3 coins over 20 days, too few trades for most strategies (Freqtrade needs 10);
#  - the warm-up check ran with an open-ended time range, which Freqtrade ends at "now", hours after the morning's candles:
#    75 strategies on 1m to 15m got "No data found" at the last candle;
#  - 80 files declare no warm-up candles at all, which Freqtrade's warm-up check refuses to run.
# Every check now ends on the last day the lab downloaded candles for, the lookahead check covers all 20 coins over
# LA_WINDOWS days, a file that declares no warm-up is checked as if it asked for WARMUP_IF_NONE candles, and each strategy
# still without a verdict gets its tries back once.
# The third round (2026-12-20, engine fix 3). On Dec 20, 45 spot strategies still had no lookahead verdict: 18 made fewer
# than the 10 trades Freqtrade's check needs in 85 days, 3 left the timeframe to the user (the check didn't set it as the
# backtest does), 2 ran out of time on 20 coins, a few failed on their own code. Copying (copy_ready) needs a clean check,
# so for this round:
#  - slow strategies (1h, 4h, 1d candles, which have about 900 days on disk) are checked over LA_WINDOWS_SLOW days;
#  - a strategy that found too few trades is checked over the longest window its candles allow and with LA_MIN_TRADES
#    (Freqtrade's --minimum-trade-amount); the row says how many trades the verdict rests on (trades_checked);
#  - one that leaves the timeframe to the user is checked on the timeframe its backtest used;
#  - one that ran out of time gets twice as long on LA_SLOW_PAIRS coins.
CHECK_ROUND = 3
LA_WINDOWS = (45, 85)  # days: the first try, then a longer one (a strategy that found too few trades gets more history)
LA_WINDOWS_SLOW = (180, 365)  # days, for strategies on 1h, 4h or 1d candles (2026-12-20)
LA_WINDOW_FAST_MAX = 95       # days of 1m to 30m candles on disk to check over at most (60 days back from Nov 7, plus every day since)
LA_MIN_TRADES = 5             # Freqtrade's default is 10; a verdict on fewer trades says how many (2026-12-20)
LA_SLOW_PAIRS = 6             # coins for a check that ran out of time on all 20
WARMUP_IF_NONE = 199   # candles: the smallest warm-up the check compares, so "settles within 199 candles" is what it tests
WARMUP_CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "warmup-199.json")
# Warm-up as a live bot has it (2026-12-22). Two things were wrong.
#  - The verdict was read from the wrong column. Freqtrade prints its table smallest number first (199, then the strategy's
#    own number, then 499), and the lab read the first column. A strategy that asks for more than 199 candles was judged at
#    199: 16 of the 72 that failed on Dec 21 ask for 210 to 1,500 candles. The verdict now comes from the column Freqtrade marks
#    "(from strategy)", and every strategy that failed is checked once more (WARMUP_ROUND).
#  - The replay started colder than a real bot does. Freqtrade asks Binance for LIVE_CALL candles at a time and keeps them
#    all, so a live bot starts with at least LIVE_CALL - 1 closed candles, whatever its file asks for. The replay gave it only
#    what the file asks for, often 20 or 30. So these records now start with what a live bot would have (live_warmup()):
#      * every new bot, from its first forward day;
#      * a bot that fails the check at its own number: its record is replayed from the same first day, on the same code and
#        candles, with the longer warm-up, and it is checked again with that. The record says so (r["warmup"]: declared, used,
#        since, and what the record said before).
#    A bot that passes at its own number keeps it: more candles would not change its signals. The file is never edited.
#    The AI league keeps the method its season started with.
LIVE_CALL = 499 if FUT else 1000  # candles one Binance call returns in Freqtrade 2026.10 (spot 1,000, futures 499)
WARMUP_ROUND = 1

def live_warmup(declared):
    """Closed candles a live Freqtrade bot on Binance starts with when its file asks for `declared`."""
    return -(-(int(declared or 0) + 1) // LIVE_CALL) * LIVE_CALL - 1

def warm_cfg(n):
    """A config file that sets the warm-up to n candles (Freqtrade lets the config win over the strategy)."""
    f = os.path.join(UD, "warmup", f"startup-{int(n)}.json")
    if not os.path.exists(f):
        os.makedirs(os.path.dirname(f), exist_ok=True); tmp = f + f".{threading.get_ident()}"  # several replays may want it at once
        with open(tmp, "w") as h: json.dump({"startup_candle_count": int(n)}, h)
        os.replace(tmp, f)
    return f

def data_file(pair, tf):
    return os.path.join(UD, "data", "binance", *(["futures"] if FUT else []),
                        pair.replace("/", "_").replace(":", "_") + (f"-{tf}-futures.feather" if FUT else f"-{tf}.feather"))

_FIRST_CANDLE = {}

def candles_before(tf, start):
    """The fewest candles any of the lab's coins has on disk before `start` (a date), or None if that can't be told. With
    fewer than the warm-up asks for, Freqtrade would cut the difference off the front of the record."""
    import pandas as pd
    try: pairs = lab_pairs()
    except Exception: return None
    t0 = int(dt.datetime(start.year, start.month, start.day, tzinfo=dt.timezone.utc).timestamp() * 1000); out = []
    for p in pairs:
        k = (p, tf)
        if k not in _FIRST_CANDLE:
            try: _FIRST_CANDLE[k] = int(pd.read_feather(data_file(p, tf), columns=["date"])["date"].iloc[0].timestamp() * 1000)
            except Exception: continue
        out.append(max(0, (t0 - _FIRST_CANDLE[k]) // _tf_ms(tf)))
    return min(out) if out else None

def warm_n(warm, start):
    """The candles a replay from `start` begins with: a live bot's, but never less than the file asks for and never more than
    there are on disk before that day (about 900 daily candles)."""
    if not warm or not warm.get("used"): return 0
    have = candles_before(warm.get("timeframe") or "5m", start)
    return int(warm["used"]) if have is None else max(int(warm.get("declared") or 0), min(int(warm["used"]), have))

def warm_args(warm, start):
    """The extra config for a replay with a live bot's warm-up, or nothing."""
    n = warm_n(warm, start)
    return ["-c", warm_cfg(n)] if n > 0 else []

def asked_for(out):
    """(the warm-up candles the strategy's own file asks for, its timeframe), from what Freqtrade logs when it loads it."""
    a = re.search(r"Strategy using startup_candle_count: (\d+)", out or ""); b = re.search(r"Strategy using timeframe: (\d+[mhdwM])\b", out or "")
    return (int(a.group(1)) if a else None), (b.group(1) if b else None)

def set_warmup(meta, declared, timeframe, today, why):
    """From now on this bot's record is replayed with a live bot's warm-up. False if that is no more than it has already."""
    if meta.get("warmup") or declared is None or live_warmup(declared) <= declared: return False
    meta["warmup"] = {"declared": declared, "used": live_warmup(declared), "timeframe": timeframe, "since": str(today), "why": why}
    return True
CHECK_WORKERS = max(1, int(os.environ.get("LAB_CHECK_WORKERS", "1")))  # checks run at once between daily runs (3 on the 6-core server)
CODE_REV = os.environ.get("LAB_CODE_REV", "")
# 2026-12-09 (engine fixes): the daily run replays several strategies at once, each in its own backtest folder; Freqtrade
# runs one process per backtest, so threads only wait on it. On Dec 8 the spot run took 6.3 hours one at a time.
RUN_WORKERS = max(1, int(os.environ.get("LAB_RUN_WORKERS", "1")))
# Minute by minute: the forward record is replayed with 1-minute candles inside each of the strategy's own candles, so a
# candle that touches both the stop and the target is settled in the order the prices came, not guessed. Not for
# strategies on 1-minute candles (there is nothing finer), nor for those that add to positions (grid and DCA bots), whose
# callbacks run on every minute and took over 14 times as long in a test. A strategy whose minute-by-minute run is too slow
# is run the old way, and its record says so. The AI league keeps the method its season started with.
DETAIL_TF = os.environ.get("LAB_DETAIL", "1m")
DETAIL_MIN_BUDGET = 240   # seconds: the least a minute-by-minute run is given before it falls back
DETAIL_BUDGET_X = 6       # ... or this many times the strategy's last run, whichever is more (never above BT_TIMEOUT)
# Grid and DCA bots (2026-12-20, engine fix 4): with the graveyard and flagged bots frozen (fix 1), the run has room for the
# ones whose replay is short. A bot that adds to its positions is replayed minute by minute when its last run took at most
# DCA_DETAIL_MAX_SECS, with DCA_BUDGET_X times that (its callbacks run every minute: 14 times as long in the Dec 9 test);
# a new one gets the lab's whole limit. If it doesn't finish, it falls back as any other and its record says so. When a
# record's replay method changes, the record says when (method_changed), because its numbers are worked out again once.
# The one-minute test is about a candle-by-candle run: a bot whose last run was already minute by minute, and finished, stays
# on it (2026-12-24). Before, its slower minute-by-minute time sent it back, and its short candle-by-candle time returned it
# the day after: four bots changed method, numbers and sometimes stage every day.
DCA_DETAIL_MAX_SECS = 60
DCA_BUDGET_X = 16
LABELLED_EVERY = int(os.environ.get("LAB_LABELLED_EVERY", "7"))  # days between runs of the labelled 45-day backtest
# The runner's live paper copies (runner/hub.py), read-only: each copy's started.json and events.jsonl (spot lab only).
RUNNER_DIR = os.environ.get("LAB_RUNNER_DIR", "/runner")
HL_COPY = "__hl"  # a runner copy on Hyperliquid (USDC perpetuals, 2026-12-20): its folder is the bot's name plus this

def binance_pair(pair):
    """The lab's spot pair for a Hyperliquid copy's pair (BTC/USDC:USDC -> BTC/USDT), so its trades line up with the replay."""
    return str(pair or "").split("/")[0] + "/USDT" if pair else pair

def due(last_day, last_rev, now):
    """Run once a day from RUN_HOUR, and at once when new code has been deployed since the last finished run."""
    if last_day != str(now.date()): return now.hour >= RUN_HOUR or not last_day
    return bool(CODE_REV) and last_rev != CODE_REV
TFS = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"]  # 1m: several official scalping strategies run on it; 30m since 2026-12-03 (multi_tf reads it)
RUN_HOUR = int(os.environ.get("LAB_RUN_HOUR", "2"))
BACKTEST_DAYS = int(os.environ.get("LAB_BACKTEST_DAYS", "45"))
LOOKAHEAD_PER_DAY = int(os.environ.get("LAB_LOOKAHEAD_PER_DAY", "6"))
REG = os.path.join(UD, "registry.json")
RUNNING = os.path.join(UD, "running.json")  # the strategies being replayed right now (2026-12-09)
BASELINES = os.environ.get("LAB_BASELINES", "/app/baselines-futures" if FUT else "/app/baselines")
# AI league (2026-11-22): bots written by AI models from one prompt, each frozen exactly as it came in league/<season>/,
# with a league.json naming the lab, model, class and file of each. Leverage board only. Each bot runs through a wrapper
# file the lab writes (tasleague_*.py) that loads the model's file unchanged and cuts leverage to the season's cap.
# League bots are never ranked on the board: they get their own table in results.json ("league").
LEAGUE_DIR = os.environ.get("LAB_LEAGUE", "/app/league") if FUT else ""
LEAGUE_PREFIX = "tasleague_"
# The imports the league's prompt allows, stricter than admit(): only what Freqtrade 2026.10 installs (no ta, numba or
# arrow) and no random (the record is replayed from the start every day, so a random bot's past would change).
LEAGUE_IMPORTS = {"freqtrade", "pandas", "numpy", "talib", "pandas_ta", "technical", "scipy", "cachetools", "dateutil", "pytz",
                  "__future__", "abc", "collections", "copy", "dataclasses", "datetime", "decimal", "enum", "functools", "hashlib",
                  "itertools", "json", "logging", "math", "operator", "re", "statistics", "time", "typing", "warnings"}

def league_imports_outside(src):
    """The top-level modules a league file imports that its prompt did not allow, sorted."""
    bad = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import): bad |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and not n.level: bad.add((n.module or "").split(".")[0])
    return sorted(bad - LEAGUE_IMPORTS)

def log(*a): print(dt.datetime.utcnow().strftime("%H:%M:%S"), *a, flush=True)

# The compatibility layer (compat/sitecustomize.py, 2026-12-02): puts back numpy.NAN and fillna(method=), which newer
# numpy and pandas removed, before Freqtrade loads a strategy. Spot Lab only; strategy files are never changed by it.
# The leverage board and the AI league run without it, so a league bot runs on Freqtrade 2026.10 exactly as written.
COMPAT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compat")
COMPAT = os.path.isfile(os.path.join(COMPAT_DIR, "sitecustomize.py"))  # both boards since 2026-12-03 (was spot only)
COST_DIR = os.path.join(UD, "costs")  # order-book samples and tick sizes (realism.py)

def sh(args, timeout=1800):
    env = None
    if COMPAT:
        env = dict(os.environ); env["PYTHONPATH"] = COMPAT_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"

def load_reg():
    try: return json.load(open(REG))
    except Exception: return {}

def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"; json.dump(obj, open(tmp, "w"), indent=1); os.replace(tmp, path)

def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()

def install_baselines(reg_files):
    """Copy our own baseline strategies in once. Like every other strategy, a file that is already there is never replaced."""
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    for f in sorted(glob.glob(os.path.join(BASELINES, "*.py"))):
        dest = os.path.join(UD, "strategies", os.path.basename(f))
        if os.path.exists(dest): continue
        shutil.copyfile(f, dest); reg_files[os.path.basename(f)] = "tas-workers:strategy-lab/" + ("baselines-futures/" if FUT else "baselines/") + os.path.basename(f)

# Closed-source files (2026-12-13, owner: the $20 paid run takes closed code). The author sends the file privately; it is put
# in this folder on the server (inside the lab's own data folder, never in a repo or anything published). It is installed
# like a baseline, frozen by its SHA-256 like every file, and its source is "closed:<file name>", so the site labels it closed
# source, shows no link, no run commands and no code summary. Its results and fingerprint are public like every bot's.
PRIVATE = os.environ.get("LAB_PRIVATE", os.path.join(UD, "private"))

def install_private(reg_files):
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    for f in sorted(glob.glob(os.path.join(PRIVATE, "*.py"))):
        dest = os.path.join(UD, "strategies", os.path.basename(f))
        if os.path.exists(dest): continue
        shutil.copyfile(f, dest); reg_files[os.path.basename(f)] = "closed:" + os.path.basename(f)

# Strategies people describe, and sealed runs (2026-12-18, owner: tradingagentstack.com/submit-strategy/ takes a plain-words
# description that we build into a Freqtrade file, and a sealed run is $39 for 30 days). sealbox.py, run by the lab-intake
# service (the only holder of the key, no network, no third-party code), puts each opened bundle for this lab's board in
# INTAKE. The lab then:
#   - gives each bundle one quick check between daily runs: the lab's 45-day backtest on its 20 coins, the result after costs,
#     holding the coins (plainly and with the strategy's own exposure), 1,000 random-entry twins (the placebo) and Freqtrade's
#     lookahead analysis. The answer goes only to the bundle's private address, PUB/intake/<token>.json (the server lists no
#     folders), for the build session to answer the author with. A check on past prices is a hint, never a record: it puts
#     nothing on a board.
#   - starts a public or free run when the build session commits the file to described/ (or described-futures/) once its author
#     has paid or said yes: from its first run it is an open bot like any other, with a link to its code.
#   - starts a sealed run when its ref is in intake/sealed.json. Its code stays private (source "sealed:<file>"). While it is
#     sealed its results go only to PUB/sealed/<token>.json: results.json, the trade lists and the curves leave it out. Its
#     fingerprint (the code's SHA-256), first day, board and opaque account are public from its first run in
#     PUB/sealed/registry.json, so the start can't be moved later. Unsealing (a date in sealed.json) puts the whole record in
#     results.json from its first day, as closed source, with the number of sealed runs its account has had.
HERE = os.path.dirname(os.path.abspath(__file__))
BOARD = "futures" if FUT else "spot"
INTAKE = os.path.join(UD, "intake")                    # opened bundles, written by the lab-intake service (sealbox.py)
INTAKE_STATE = os.path.join(UD, "intake-state.json")   # which bundles were checked, and how it went
SEALED_LIST = os.environ.get("LAB_SEALED_LIST", os.path.join(HERE, "intake", "sealed.json"))
DESCRIBED = os.environ.get("LAB_DESCRIBED", os.path.join(HERE, "described-futures" if FUT else "described"))
CHECK_DIR = os.path.join(UD, "intake-check")           # one folder per quick check, removed when it ends
SEALED_PRIVATE = os.path.join(UD, "sealed-results.json")  # the last results of runs still sealed, kept on the server
INTAKE_TRIES = 2

def intake_bundles():
    """The opened bundles for this lab's board, by ref."""
    out = {}
    for p in sorted(glob.glob(os.path.join(INTAKE, "S-*.json"))):
        if p.endswith(".error.json"): continue
        try: b = json.load(open(p))
        except Exception: continue
        if b.get("board") == BOARD and b.get("ref") and b.get("token") and b.get("code"): out[b["ref"]] = b
    return out

def sealed_list():
    """intake/sealed.json: {ref: {"account": "A-...", "board": "spot" or "futures", "unseal": null or "YYYY-MM-DD"}}."""
    try: d = json.load(open(SEALED_LIST))
    except Exception: return {}
    return {k: v for k, v in d.items() if isinstance(v, dict) and not k.startswith("_")}

def install_described(reg_files):
    """Files we wrote from someone's description, committed to described/ once their public or free run starts. Read like a
    community file before they are copied in, and never replaced once there."""
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    for f in sorted(glob.glob(os.path.join(DESCRIBED, "*.py"))):
        dest = os.path.join(UD, "strategies", os.path.basename(f))
        if os.path.exists(dest): continue
        code = open(f, errors="ignore").read(); why, found = admit(code)
        if not why: why = next((w for w in (dead_exit(code, c) for c in found) if w), None)
        if why: log("described file not admitted:", os.path.basename(f), why); continue
        shutil.copyfile(f, dest); reg_files[os.path.basename(f)] = "tas-workers:strategy-lab/" + os.path.basename(DESCRIBED) + "/" + os.path.basename(f)

# Strategies the daily scout finds (2026-12-20, owner: "we need to be testing new strategies everyday starting now", straight in,
# up to 5 a day). The "Strategy scout" session writes each one as a TAS bot from a public source (an X post, a repo, a
# TradingView script, a paper, a blog, or something sent to us), checks it with scout_check.py and commits it to scouted/
# (spot) or scouted-futures/ (the leverage board) with a card, scouted[-futures]/cards/<Class>.json, that names the source
# and its author. It then runs like any open bot: frozen on its first day, every check, every stage rule, losers kept.
# At most SCOUT_PER_DAY new files start on a day, oldest card first, so a busy day can't swamp the daily run; the rest wait
# for the next days. What started, what waits and what the code read refused is published in PUB/scout/status.json.
SCOUTED = os.environ.get("LAB_SCOUTED", os.path.join(HERE, "scouted-futures" if FUT else "scouted"))
SCOUT_PER_DAY = int(os.environ.get("LAB_SCOUT_PER_DAY", "15"))  # 5 until 2026-12-21: the -15% gate parks the weak ones cheaply
SCOUT_CARD_PUBLIC = ("id", "title", "found", "source", "rules", "assumptions", "why", "timeframe", "board")

def scout_card(fname):
    """The card for a scouted file (by file name), or {}."""
    try: c = json.load(open(os.path.join(SCOUTED, "cards", os.path.splitext(os.path.basename(fname))[0] + ".json")))
    except Exception: return {}
    return c if isinstance(c, dict) else {}

def scout_static(path):
    """scout_check.py's reads (all but the smoke run), run again by the Lab itself on a scouted file before it starts
    (2026-12-22): the first thing wrong with it, or None. Until then the Lab trusted that the scout session had run them, and
    a file whose take-profit could never fire got in."""
    import importlib.util, types
    try:
        spec = importlib.util.spec_from_file_location("scout_check", os.path.join(HERE, "scout_check.py"))
        sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc); sc._lab = types.SimpleNamespace(admit=admit)
        fails = sc.check_file(path, set(), False, None)[0]
    except Exception as e: return "scout_check could not read it: " + repr(e)[:160]
    return fails[0] if fails else None

def dead_exit(code, cls_name):
    """The first exit a file writes that Freqtrade never runs, or None (scout_check.dead_exits, read from the code alone).
    Bots written from a description get this since 2026-12-25: that day one went out with a quick check of 5 trades in 45 days
    because its timed exit was switched off, so it bought five coins and never sold."""
    import ast, importlib.util
    try:
        spec = importlib.util.spec_from_file_location("scout_check", os.path.join(HERE, "scout_check.py"))
        sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)
        tree = ast.parse(code); cls = next(c for c in tree.body if isinstance(c, ast.ClassDef) and c.name == cls_name)
        return (sc.dead_exits(tree, cls) or [None])[0]
    except Exception as e: return "the exits could not be read: " + repr(e)[:160]

WITHDRAWN = os.environ.get("LAB_WITHDRAWN", os.path.join(HERE, "withdrawn.json"))

def withdrawn_of(n, meta):
    """Why one of our own files was taken off the Lab (withdrawn.json, 2026-12-22), or None. Only for code we wrote that did not
    do what its page says; a community, paid or league file named there is ignored."""
    src = str(meta.get("source") or "")
    if not src.startswith("tas-workers:strategy-lab/") or park_exempt(meta, n): return None
    try: w = (json.load(open(WITHDRAWN)).get("files") or {}).get(n)
    except Exception: return None
    if not isinstance(w, dict) or not w.get("why") or not w.get("replaced_by"): return None
    return f"withdrawn by us on {w.get('on')}: {w['why']}. Replaced by {w['replaced_by']}."

def install_scouted(reg, today):
    """Start up to SCOUT_PER_DAY scouted files a day (oldest card first). Each is read like a community file before it is
    copied in, never replaced once there, and refused if one of its classes already runs here."""
    files = reg.setdefault("files", {}); started = reg.setdefault("scout_started", {})
    day = str(today); n_today = len(started.get(day, [])); taken = class_files()
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    todo, refused, waiting = [], {}, []
    for f in glob.glob(os.path.join(SCOUTED, "*.py")):
        b = os.path.basename(f)
        if os.path.exists(os.path.join(UD, "strategies", b)): continue
        todo.append((str(scout_card(b).get("found") or "9999-12-31"), b, f))
    for _, b, f in sorted(todo):
        why, found = admit(open(f, errors="ignore").read())
        if not why and any(c in taken for c in found): why = "a strategy class with this name already runs here"
        if not why and not scout_card(b): why = "no card in " + os.path.basename(SCOUTED) + "/cards/"
        if not why: why = scout_static(f)
        if why: refused[b] = why; log("scouted file not started:", b, why); continue
        if n_today >= SCOUT_PER_DAY: waiting.append(b); continue
        shutil.copyfile(f, os.path.join(UD, "strategies", b))
        files[b] = "tas-workers:strategy-lab/" + os.path.basename(SCOUTED) + "/" + b
        started.setdefault(day, []).append(b); n_today += 1
        for c in found: taken[c] = b
        log("scouted file started:", b)
    try:
        save_json(os.path.join(PUB, "scout", "status.json"), {
            "as_of": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z", "board": BOARD, "per_day": SCOUT_PER_DAY,
            "about": ("Strategies the daily scout found and wrote as TAS bots. Up to " + str(SCOUT_PER_DAY) + " start each day, oldest first; "
                      "the code in tas-workers/strategy-lab/" + os.path.basename(SCOUTED) + "/ is what runs."),
            "started": {d: v for d, v in sorted(started.items())[-30:]}, "waiting": waiting, "refused": refused})
    except Exception as e:
        log("scout status not written:", repr(e)[:200])

def install_sealed(reg):
    """Sealed runs named in sealed.json whose bundle this lab has: installed once, never replaced, source "sealed:<file>"."""
    bundles = intake_bundles(); sealed = reg.setdefault("sealed", {})
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    started = {v.get("ref") for v in sealed.values()}
    for ref, s in sorted(sealed_list().items()):
        b = bundles.get(ref)
        if ref in started or not b or b.get("plan") != "sealed" or s.get("board", BOARD) != BOARD: continue
        dest = os.path.join(UD, "strategies", b["file"])
        if os.path.exists(dest) or b["class"] in class_files(): log("sealed run not started, its name is taken:", ref); continue
        why, found = admit(b["code"])
        if why or b["class"] not in found: log("sealed run not started:", ref, why or "no such class"); continue
        open(dest, "wb").write(b["code"].encode("utf-8"))
        reg.setdefault("files", {})[b["file"]] = "sealed:" + b["file"]
        sealed[b["class"]] = {"ref": ref, "token": b["token"], "account": b.get("account") or s.get("account"), "file": b["file"]}
        log("sealed run installed:", ref)

def sealed_hidden(reg):
    """The lab's sealed bots that are not unsealed: their results stay private."""
    sl = sealed_list()
    return {n for n, s in (reg.get("sealed") or {}).items() if not (sl.get(s.get("ref")) or {}).get("unseal")}

def private_sealed():
    try: return json.load(open(SEALED_PRIVATE))
    except Exception: return {}

def split_sealed(reg, results):
    """Leaves runs still sealed out of the public results. An unsealed run is shown as closed source with its sealed facts."""
    sl = sealed_list(); hidden = sealed_hidden(reg); out = []
    for r in results:
        s = (reg.get("sealed") or {}).get(r["strategy"])
        if s and r["strategy"] in hidden: continue
        if s:
            acct = s.get("account")
            r["source"] = "closed:" + s["file"]
            r["sealed"] = {"started": r.get("added"), "unsealed": sl[s["ref"]]["unseal"], "account": acct,
                           "account_sealed_runs": sum(1 for v in sl.values() if acct and v.get("account") == acct)}
        out.append(r)
    return out

def publish_sealed(reg, results, sealed_curves, today):
    """Each run still sealed: its report at PUB/sealed/<token>.json (private address). Every sealed run: a line in the public
    registry, PUB/sealed/registry.json, from its first run on."""
    sl = sealed_list(); by = {r["strategy"]: r for r in results}; hashes = reg.get("sha256") or {}
    runs, keep = [], {}
    for n, s in sorted((reg.get("sealed") or {}).items()):
        added = (reg.get("strategies", {}).get(n) or {}).get("added")
        if not added: continue
        unseal = (sl.get(s["ref"]) or {}).get("unseal")
        fp = hashes.get(s["file"])
        runs.append({"fingerprint": fp, "started": added, "board": BOARD, "account": s.get("account"), "unsealed": unseal or None,
                     **({"strategy": n} if unseal else {})})
        r = by.get(n)
        if r is not None and not unseal:
            keep[n] = r
            save_json(os.path.join(PUB, "sealed", s["token"] + ".json"), {
                "ref": s["ref"], "strategy": n, "fingerprint": fp, "started": added, "board": BOARD, "as_of": str(today),
                "about": ("A sealed Strategy Lab run: the same daily forward test as every bot, kept private until its owner unseals it. "
                          "Paper money, no real orders. Unsealing publishes the whole record from its first day."),
                "result": r, "curve": sealed_curves.get(n)})
    save_json(SEALED_PRIVATE, keep)
    save_json(os.path.join(PUB, "sealed", "registry.json"), {"as_of": str(today), "board": BOARD, "about": (
        "Every sealed Strategy Lab run on this board, public from its first day: the SHA-256 of its frozen code, the day it started, "
        "and an opaque id for the account that paid for it (never a name or an email), so a start can't be moved later and an owner "
        "can't show only the sealed runs that worked. Results stay private until the owner unseals the run; then its whole record is "
        "in results.json from the day it started."), "runs": runs})

def quick_check(b, today, end):
    """One bundle's quick check (see above). Returns the answer published at its private address."""
    fp = hashlib.sha256(b["code"].encode("utf-8")).hexdigest()
    out = {"ref": b["ref"], "plan": b.get("plan"), "board": BOARD, "strategy": b["class"], "fingerprint": fp,
           "checked_at": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z",
           "about": ("A quick check on past prices, before the strategy runs forward: a hint, not a record. Paper money on the lab's "
                     "20 coins and rules ($1,000 wallet, 5 open trades, exchange fees), replayed candle by candle.")}
    why, found = admit(b["code"])
    if why or b["class"] not in found:
        return dict(out, status="not_admitted", reason=why or f"no strategy class named {b['class']} in the file")
    dead = dead_exit(b["code"], b["class"])
    if dead and b["class"].startswith("TASd"):  # our own file, written from a description: a fault to fix, not a result to send
        return dict(out, status="not_admitted", reason=dead)
    if dead: out["exit_note"] = dead            # the author's own file runs as it is, and the answer says so
    taken = class_files().get(b["class"])
    if taken and code_sig(os.path.join(UD, "strategies", taken)) != fp:
        return dict(out, status="name_taken", reason=f"the lab already runs another strategy class named {b['class']}")
    folder = os.path.join(CHECK_DIR, b["ref"]); shutil.rmtree(folder, ignore_errors=True); os.makedirs(folder)
    open(os.path.join(folder, b["file"]), "wb").write(b["code"].encode("utf-8"))
    n = b["class"]; start = end - dt.timedelta(days=BACKTEST_DAYS)
    try:
        bt = backtest(n, start, end=end, keep=True, bdir=os.path.join(folder, "bt"), spath=folder)
        raw = bt.pop("_raw", None)
        if bt.get("status") != "ok" or raw is None:
            return dict(out, status=bt.get("status") or "error", reason=bt.get("error") or "the backtest gave no result")
        market = bool(bt.get("orders_note")); pairs = lab_pairs(); w = float(raw.get("starting_balance") or 1000.0)
        usd = lambda p: None if p is None else round(w * (1 + float(p)), 2)
        res = {"status": "ok", "window": {"from": str(start), "to": str(end), "days": BACKTEST_DAYS}, "timeframe": bt.get("timeframe"),
               "trades": bt.get("trades"), "wallet_usd": w, "worth_usd": usd(bt.get("profit_total")),
               "holding_usd": usd(bt.get("market_change")), "max_drawdown": bt.get("max_drawdown_marked") or bt.get("max_drawdown"),
               "winrate": bt.get("winrate"),
               **{k: bt[k] for k in ("orders_note", "timeframe_note", "callback_errors", "leverage", "liquidations", "shorts", "funding_fees") if k in bt}}
        try:
            costs = realism.cost_model(COST_DIR); ticks = realism.fetch_ticks(pairs, FUT, COST_DIR)
            candles = realism.Candles(os.path.join(UD, "data", "binance"), FUT)
            checked = realism.check_fills(raw, ticks, candles, market)
            ac = realism.after_costs(raw, costs, ticks, candles, market, checked=checked)
            if ac: res.update(after_costs_usd=usd(ac.get("profit_total")), stressed_usd=usd(ac.get("profit_total_stressed")))
            mh = realism.matched_holding(raw, candles, pairs)
            if mh: res.update(holding_matched_usd=usd(mh["holding_matched"]), avg_exposure=mh["avg_exposure"])
            res["twins"] = realism.twins(n, raw, candles, day=str(today)) or {"note": "fewer than 5 trades to compare with random entries"}
        except Exception as e:
            res["realism_error"] = repr(e)[:200]
        v, d = la_run(n, end - dt.timedelta(days=LA_WINDOWS[0]), end, lab_pairs(), market, os.path.join(folder, "lookahead.csv"), spath=folder)
        res["lookahead"] = "flagged" if v is True else "clean" if v is False else "not_run"
        res["lookahead_detail"] = dict(d, window_days=LA_WINDOWS[0])
        return dict(out, **res)
    finally:
        shutil.rmtree(folder, ignore_errors=True)

def intake_round(deadline):
    """Quick checks between daily runs, one bundle at a time. True if it did one (call again at once), False if none is waiting
    or there is no time before the next run. A try counts before it runs, so a check that brings the lab down cannot loop."""
    errs = {}
    for p in glob.glob(os.path.join(INTAKE, "S-*.error.json")):  # bundles the intake service could not open: refs only
        try: e = json.load(open(p)); errs[e["ref"]] = e.get("error")
        except Exception: pass
    if errs or os.path.exists(os.path.join(PUB, "intake", "errors.json")):
        save_json(os.path.join(PUB, "intake", "errors.json"), {"board": BOARD, "about": "Sealed files the lab could not open, by ref.", "refs": errs})
    if time.time() + 2 * BT_TIMEOUT + 300 > deadline: return False
    try: st = json.load(open(INTAKE_STATE))
    except Exception: st = {}
    bundles = intake_bundles(); todo = []
    for ref, b in sorted(bundles.items()):
        s = st.get(ref) or {}
        if s.get("envelope") != b.get("envelope_sha256"): s = st[ref] = {"envelope": b.get("envelope_sha256"), "tries": 0}
        if not s.get("status"): todo.append(b)
    if not todo: return False
    b = todo[0]; s = st[b["ref"]]; today = dt.datetime.utcnow().date()
    if s.get("tries", 0) >= INTAKE_TRIES:
        res = {"ref": b["ref"], "board": BOARD, "strategy": b.get("class"), "status": "error",
               "reason": f"the check stopped {INTAKE_TRIES} times before it finished", "fingerprint": hashlib.sha256(b["code"].encode("utf-8")).hexdigest()}
    else:
        s["tries"] = s.get("tries", 0) + 1; save_json(INTAKE_STATE, st)
        try: res = quick_check(b, today, check_end(load_reg()))
        except Exception as e:
            res = {"ref": b["ref"], "board": BOARD, "strategy": b.get("class"), "status": "error", "reason": "the check failed: " + repr(e)[:200]}
    save_json(os.path.join(PUB, "intake", b["token"] + ".json"), res)
    st[b["ref"]].update(status=res["status"], at=str(today), fingerprint=res.get("fingerprint")); save_json(INTAKE_STATE, st)
    log("quick check", b["ref"], res["status"])
    return True

def record_hashes(reg):
    """Keep the SHA-256 of every strategy file as first seen. A later mismatch means the file changed, which must not happen."""
    hashes = reg.setdefault("sha256", {})
    for f in glob.glob(os.path.join(UD, "strategies", "*.py")):
        b = os.path.basename(f); h = sha256(f)
        if b not in hashes: hashes[b] = h
        elif hashes[b] != h: log("WARNING: strategy file changed since it was added:", b)
    return hashes

def admit(src, extra=()):
    """Read one strategy file without running it. Returns (reason it is not admitted or None, the strategy classes it defines)."""
    try: tree = ast.parse(src)
    except (SyntaxError, ValueError): return "does not parse", []
    allow = ALLOW_IMPORTS | set(extra); bad_calls = BAD_CALLS - set(extra); bad_attrs = BAD_ATTRS - set(extra)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] not in allow: return "imports " + a.name.split(".")[0], []
                if a.name.startswith("logging.") or any(p in bad_attrs for p in a.name.split(".")[1:]): return "imports " + a.name, []
        elif isinstance(n, ast.ImportFrom):
            if n.level: return "imports a file next to it", []
            if (n.module or "").split(".")[0] not in allow: return "imports " + (n.module or "").split(".")[0], []
            if (n.module or "").startswith("logging.") or any(p in bad_attrs for p in (n.module or "").split(".")[1:]): return "imports " + n.module, []
            for a in n.names:  # "from pandas import read_csv as rc" would get round the attribute check below (2026-12-12)
                if a.name in bad_attrs or a.name in bad_calls: return "imports " + a.name, []
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in bad_calls: return "calls " + n.func.id, []
        elif isinstance(n, ast.Attribute) and n.attr in bad_attrs: return "uses " + n.attr, []
    # FreqAI strategies need a trained model and a FreqAI config the Lab doesn't run, so they could only error until retired
    # (two of the first collection files did, 2026-12-22). Refused at intake instead: self.freqai, or FreqAI's hooks.
    for n in ast.walk(tree):
        if (isinstance(n, ast.Attribute) and n.attr == "freqai") or (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and (n.name.startswith("feature_engineering_") or n.name == "set_freqai_targets")):
            return "needs FreqAI (a trained model the Lab doesn't run)", []
    strat = {"IStrategy"}; found = []  # strategy classes: IStrategy's children in this file, and their children
    for _ in range(8):
        for n in tree.body:
            if isinstance(n, ast.ClassDef) and n.name not in strat and any(getattr(b, "id", getattr(b, "attr", "")) in strat for b in n.bases):
                strat.add(n.name); found.append(n.name)
    return (None, found) if found else ("no strategy class", [])

def new_collections(reg):
    """Collections from strategy-lab/collections/ this board hasn't read yet."""
    done = set(reg.get("pinned_done") or [])
    return [(r, c, f, x, b) for r, c, f, x, b in load_collections() if b in ("both", "futures" if FUT else "spot") and r + "@" + c not in done]

def fetch_pinned(reg, pinned=True, collections=None):
    """Admit each pinned community collection once. A file gets in only if it passes admit(), none of its classes is here
    already and its code isn't a copy of one here. Collections from strategy-lab/collections/ wait in the queue (2026-12-21)."""
    done = reg.setdefault("pinned_done", []); rejected = reg.setdefault("rejected", {})
    have = set(class_files()) | set(reg.get("queued_classes") or [])
    ck = code_keys(reg); known = set(reg["files"].values()) | {i.get("label") for i in (reg.get("queue") or {}).values()}
    srcs = [(r, c, f, x, "pinned") for r, c, f, x in (PINNED if pinned and not FUT else [])]
    if collections is None: collections = [c for c in load_collections() if c[4] in ("both", "futures" if FUT else "spot")]
    srcs += collections  # between the runs, gate_round reads the new ones; the daily run then only its own pinned sources
    for repo, sha, folders, extra, board in srcs:
        key = repo + "@" + sha
        # Done means its files were actually read: a source marked done with nothing admitted and nothing refused is fetched again.
        if key in done and key not in (reg.get("reread") or []) and any(v.startswith(key + ":") for v in list(reg["files"].values()) + list(rejected)): continue
        try:
            req = urllib.request.Request(f"https://codeload.github.com/{repo}/zip/{sha}", headers={"User-Agent": "TradingAgentStack-strategy-lab/1.0"})
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(req, timeout=120).read()))
        except Exception as e:
            log("pinned source not fetched, will retry next run:", key, repr(e)[:200]); continue
        names = z.namelist(); added = seen = 0
        prefix = names[0].split("/")[0] + "/" if names else ""  # the archive's own top folder, whatever GitHub names it
        for n in sorted(names):
            if not n.startswith(prefix) or not n.endswith(".py"): continue
            rel = n[len(prefix):]
            skip = PINNED_SKIP if board == "pinned" else tuple(w for w in PINNED_SKIP if w != "futures")
            if not any(rel.startswith(f) for f in folders) or any(w in rel.lower() for w in skip): continue
            seen += 1; raw = z.read(n)
            if b"IStrategy" not in raw: continue
            if board != "pinned" and bool(_SHORTS.search(raw)) != FUT: continue  # each file to the board it can run on
            label = key + ":" + rel
            if label in known or label in rejected: continue  # read before
            why, classes = admit(raw.decode("utf-8", "replace"), extra); was = None
            k = code_key(raw, classes) if not why else None
            if k and k in ck: why = "the same code as " + ck[k] + ", already here"
            if not why and have & set(classes):  # the name is taken by other code (2026-12-29): it runs under a name of its own
                names_ = own_names(repo, classes, have) if board != "pinned" else {}
                new = rename_classes(raw, names_) if names_ else None
                if new is None or admit(new.decode("utf-8", "replace"), extra) != (None, [names_.get(c, c) for c in classes]):
                    why = "a strategy with the same name is already in the lab (" + sorted(have & set(classes))[0] + ")"
                else: was = {names_[c]: {"class": c, "sha256": hashlib.sha256(raw).hexdigest()} for c in names_}; raw = new; classes = [names_.get(c, c) for c in classes]
            if why: rejected[label] = why; continue
            name = re.sub(r"[^A-Za-z0-9_]", "_", repo) + "__" + re.sub(r"[^A-Za-z0-9_.]", "_", os.path.basename(rel))
            if board == "pinned":
                dest = os.path.join(UD, "strategies", name)
                if os.path.exists(dest): continue
                open(dest, "wb").write(raw); reg["files"][name] = label
            else:  # a collection from strategy-lab/collections/: queued, started COLLECTION_PER_DAY a run
                if os.path.exists(os.path.join(UD, "strategies", name)) or name in reg.setdefault("queue", {}):
                    # two files of one repo with the same file name in different folders: until 2026-12-29 the second was lost without a word
                    name = name[:-3] + "__" + hashlib.sha256(rel.encode()).hexdigest()[:8] + ".py"
                if was: reg.setdefault("renamed", {}).update(was)
                os.makedirs(os.path.join(UD, "queue"), exist_ok=True)
                open(os.path.join(UD, "queue", name), "wb").write(raw)
                reg["queue"][name] = {"label": label, "queued": str(dt.date.today()), "priority": _PRIORITY.get(key, 0), "classes": classes}
                reg.setdefault("queued_classes", []).extend(classes)
            have |= set(classes); ck[k] = name; added += 1
        if not seen:
            log("pinned source had no files in the listed folders, will retry next run:", key); continue
        if key not in done: done.append(key)
        if key in (reg.get("reread") or []): reg["reread"].remove(key)
        log("pinned source", key, "files read", seen, "admitted", added)

def gate_jobs(reg, today):
    """What the lab still has to backtest between the runs: (kind, class, file), files that never had one first (highest
    priority, then oldest), then parked bots due a retest by tomorrow, then waiting files whose backtest is getting old."""
    new, old, again = [], [], []
    read_queue(reg)
    for name, item in reg["queue"].items():
        ps = item.get("pretest") or {}
        for c in item.get("classes") or []:
            p = ps.get(c)
            if pretest_fresh(p, today + dt.timedelta(days=1)): continue
            (old if p else new).append((-int(item.get("priority") or 0), item.get("queued", ""), name, c))
    for n, m in reg.get("strategies", {}).items():
        pk = m.get("parked")
        if pk and not m.get("retired") and m.get("retest_tries", 0) < GATE_TRIES and dt.date.fromisoformat(pk["retest_on"]) <= today + dt.timedelta(days=1) and not pretest_fresh(m.get("pretest"), today):
            again.append((pk["retest_on"], n))
    return [("new", c, f) for _, _, f, c in sorted(new)] + [("retest", n, None) for _, n in sorted(again)] + [("new", c, f) for _, _, f, c in sorted(old)]

def gate_test(kind, n, file, meta, end):
    """One 45-day backtest as the daily run would do it: (its result, what the run would have remembered about the bot)."""
    folder = os.path.join(UD, "gate", re.sub(r"[^A-Za-z0-9_.-]", "_", n)); shutil.rmtree(folder, ignore_errors=True); os.makedirs(folder)
    start = end - dt.timedelta(days=BACKTEST_DAYS); keep = {}
    try:
        if kind == "retest":
            return backtest(n, start, market=bool(meta.get("market_orders")), end=end, bdir=os.path.join(folder, "bt"), warm=meta.get("warmup")), keep
        shutil.copy(os.path.join(UD, "queue", file), os.path.join(folder, file))  # alone in its folder: a file that can't load stops nothing else
        bt = backtest(n, start, end=end, detail=DETAIL_TF or None, bdir=os.path.join(folder, "bt"), spath=folder)
        if bt.get("status") == "timeout" and DETAIL_TF:
            keep["detail_off"] = f"minute by minute was too slow for it (stopped after {BT_TIMEOUT} seconds on {dt.datetime.utcnow().date()})"
            bt = backtest(n, start, end=end, bdir=os.path.join(folder, "bt"), spath=folder)
        if bt.get("orders_note"): keep["market_orders"] = True
        return bt, keep
    finally:
        shutil.rmtree(folder, ignore_errors=True)

def gate_public(reg):
    """queue.json: how many strategies wait, how many were backtested each day, and where each waiting one stands."""
    rows = []; today = dt.datetime.utcnow().date()
    for name, item in reg.get("queue", {}).items():
        for c in item.get("classes") or []:
            p = (item.get("pretest") or {}).get(c); bt = (p or {}).get("bt") or {}
            rows.append({"strategy": c, "source": item.get("label"), "queued": item.get("queued"),
                         **({"tested_on": p["on"], "backtest": bt.get("profit_total"), "trades": bt.get("trades"),
                             "next": "parked" if park_new(bt, today, long_of(reg, c, name), past_lost(reg, c, name)) else "starts a record"} if p else {})})
    save_json(os.path.join(PUB, "queue.json"), {
        "at": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z", "board": BOARD,
        "about": "Community strategies waiting for the Lab. Each gets a 45-day backtest between the daily runs; the ones past the gate start a forward record, best first.",
        "sources_to_read": len(new_collections(reg)), "waiting_for_a_backtest": sum("tested_on" not in r for r in rows),
        "past_the_gate_waiting_to_start": sum(r.get("next") == "starts a record" for r in rows), "starts_per_day": starts_allowed(),
        "by_day": reg.get("gate_days") or {}, "strategies": sorted(rows, key=lambda r: (r.get("backtest") is None, -(r.get("backtest") or 0), r["strategy"]))})

def gate_round(deadline):
    """The gate between the daily runs (2026-12-23, see GATE_BETWEEN): reads collections that are new, then backtests up to
    CHECK_WORKERS strategies at once. True if it did something (call again), False if there is nothing to do or no time."""
    if not GATE_BETWEEN or time.time() + 2 * BT_TIMEOUT + 300 > deadline: return False
    reg = load_reg()
    if not reg.get("data_through"): return False  # no candles yet: the first daily run comes first
    today = dt.datetime.utcnow().date(); end = check_end(reg)
    reread_same_names(reg)
    tried = reg.setdefault("source_tried", {})  # one that can't be fetched is tried once a day
    fresh = [c for c in new_collections(reg) if tried.get(c[0] + "@" + c[1]) != str(today)][:GATE_SOURCES]
    if fresh:
        for c in fresh: tried[c[0] + "@" + c[1]] = str(today)
        save_json(REG, reg); fetch_pinned(reg, pinned=False, collections=fresh); save_json(REG, reg); gate_public(reg)
        return True
    jobs = gate_jobs(reg, today)[:CHECK_WORKERS]
    if not jobs: save_json(REG, reg); return False
    dead = []
    for kind, n, f in jobs:  # a try counts before it runs, so a backtest that brings the lab down cannot loop
        if kind == "retest": reg["strategies"][n]["retest_tries"] = reg["strategies"][n].get("retest_tries", 0) + 1; continue
        t = reg["queue"][f].setdefault("tries", {}); t[n] = t.get(n, 0) + 1
        if t[n] > GATE_TRIES: dead.append((kind, n, f))
    save_json(REG, reg)
    from concurrent.futures import ThreadPoolExecutor
    def run(job):
        kind, n, f = job
        if job in dead: return job, {"status": "killed", "error": f"its backtest stopped {GATE_TRIES} times before it finished"}, {}
        try: return (job, *gate_test(kind, n, f, reg["strategies"].get(n) or {}, end))
        except Exception as e: return job, {"status": "error", "error": "the backtest failed: " + repr(e)[:160]}, {}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool: done = list(pool.map(run, jobs))
    reg = load_reg()
    if not reg.get("data_through"): return False  # the registry can't be read: write nothing over it
    day = reg.setdefault("gate_days", {}).setdefault(str(today), {"tested": 0, "past_the_gate": 0, "parked": 0, "did_not_run": 0, "same_as_another": 0, "retests": 0})
    seen = reg.setdefault("gate_seen", {})
    for k in [k for k in seen if k != str(end)]: seen.pop(k)
    seen = seen.setdefault(str(end), {})
    for (kind, n, f), bt, keep in done:
        asks = bt.pop("asks_for", None)
        p = {"on": str(today), "bt": dict(bt, as_of=str(end)), "asks": asks, **keep}
        if kind == "retest":
            m = reg["strategies"].get(n)
            if m is not None and bt.get("status") == "ok": m["pretest"] = p; m["retest_tries"] = 0; day["retests"] += 1
            log("retest between runs", n, bt.get("status"), bt.get("profit_total")); continue
        item = reg["queue"].get(f)
        if item is None: continue
        if bt.get("status") == "killed" and item.get("tries", {}).get(n, 0) < GATE_TRIES:
            log("gate: killed, tried again later:", n); continue
        first = n not in (item.get("pretest") or {}); day["tested"] += first
        why = None
        if bt.get("status") != "ok" or bt.get("profit_total") is None: why = "its 45-day backtest didn't run: " + str(bt.get("error") or bt.get("status") or "no result"); day["did_not_run"] += first
        elif (bt.get("trades") or 0) >= SAME_MIN_TRADES:  # the same trades to the last digit: the same bot under another name
            key = f"{bt.get('timeframe')}|{bt.get('trades')}|{bt.get('profit_total'):.12g}|{bt.get('max_drawdown')}"
            if seen.setdefault(key, n) != n: why = f"its 45-day backtest made exactly the same trades and result as {seen[key]}"; day["same_as_another"] += first
        if why:  # this strategy is out; the file goes too once none of its strategies is left
            item["classes"] = [c for c in item.get("classes") or [] if c != n]; item.setdefault("out", {})[n] = why
            (item.get("pretest") or {}).pop(n, None)
            if n in (reg.get("queued_classes") or []): reg["queued_classes"].remove(n)  # its name is free for a file that works
            if not item["classes"]: drop_queued(reg, f, "; ".join(sorted(set(item["out"].values()))))
            log("gate: not admitted", n, why[:200]); continue
        item.setdefault("pretest", {})[n] = p; item.get("tries", {}).pop(n, None)
        pk = park_new(p["bt"], today, long_of(reg, n, f), past_lost(reg, n, f)); day["parked" if pk else "past_the_gate"] += first
        log("gate:", n, "parked" if pk else "past the gate", bt.get("profit_total"), bt.get("trades"), "trades")
    for k in sorted(reg["gate_days"])[:-60]: reg["gate_days"].pop(k)
    save_json(REG, reg); gate_public(reg)
    return True

def strike(meta, why):
    meta["strikes"] = meta.get("strikes", 0) + 1
    if meta["strikes"] >= STRIKES:
        meta["retired"] = f"retired after {STRIKES} runs in a row that could not finish under the lab's limits ({why})"

def fetch_sources(reg_files):
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    stamp = os.path.join(UD, ".sources_at")
    if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < 7 * 86400: return
    for label, url, prefix in SOURCES:
        req = urllib.request.Request(url, headers={"User-Agent": "TradingAgentStack-strategy-lab/1.0"})
        data = urllib.request.urlopen(req, timeout=60).read()
        z = zipfile.ZipFile(io.BytesIO(data))
        for n in z.namelist():
            if not n.startswith(prefix) or not n.endswith(".py"): continue
            rel = n[len(prefix):]
            if any(rel.startswith(s) for s in SKIP_DIRS) or "/" in rel and rel.split("/")[0].startswith("__"): continue
            dest = os.path.join(UD, "strategies", os.path.basename(rel))
            if os.path.exists(dest): continue  # frozen: a strategy's code never changes after the day it was added (new files still arrive)
            open(dest, "wb").write(z.read(n)); reg_files[os.path.basename(rel)] = label + rel
    open(stamp, "w").write(dt.datetime.utcnow().isoformat())

# Strategies that need shorting, moved here from the spot Lab's list (audit of 2026-12-01), where they could not run.
# Each is the same file, byte for byte, that the spot Lab read: its SHA-256 must match, or it is not taken.
FUT_EXTRA = [
    ("freqtrade/freqtrade-strategies:", _OFFICIAL, "user_data/strategies/", {
        "AlmgrenChrissStrategy.py": "b336a714198174b8e652a4115423b37915ee8eacbd89cc412c090b61f4043522",
        "TWAPStrategy.py": "cb565aef94b39b2a716994868ce069cfa169023122f0f1e9fafdb524beb9365b"}),
    ("ssssi/freqtrade_strs@3ed699f6773bd3db4526eb31bd6d459b95fd2bc2:",
     "https://codeload.github.com/ssssi/freqtrade_strs/zip/3ed699f6773bd3db4526eb31bd6d459b95fd2bc2", "binance/Archive/", {
        "ConsensusShort.py": "2ebf30205492d6fb84a40cf516473e534ce1748d834edd63ebfecb83780a07a5"}),
]

def fetch_fut_extra(reg_files):
    """Copy in the FUT_EXTRA files once. A file that is already here, or whose bytes differ from the spot Lab's, is left."""
    os.makedirs(os.path.join(UD, "strategies"), exist_ok=True)
    for label, url, folder, files in FUT_EXTRA:
        want = {f: h for f, h in files.items() if not os.path.exists(os.path.join(UD, "strategies", f))}
        if not want: continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TradingAgentStack-strategy-lab/1.0"})
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(req, timeout=120).read()))
        except Exception as e:
            log("moved strategies not fetched, will retry next run:", label, repr(e)[:200]); continue
        for n in z.namelist():
            rel = n.split("/", 1)[1] if "/" in n else n
            f = rel[len(folder):] if rel.startswith(folder) else None
            if f not in want: continue
            raw = z.read(n)
            if hashlib.sha256(raw).hexdigest() != want[f]:
                log("moved strategy differs from the spot Lab's copy, not taken:", label + rel); continue
            why, _ = admit(raw.decode("utf-8", "replace"))
            if why and not label.startswith("freqtrade/"):
                log("moved strategy not admitted:", label + rel, why); continue
            open(os.path.join(UD, "strategies", f), "wb").write(raw); reg_files[f] = label + rel
            log("moved from the spot Lab:", f)

def list_strategies():
    code, out = sh(["freqtrade", "list-strategies", "-c", CFG, "--userdir", UD, "-1"], 300)
    names = [l.strip() for l in out.splitlines() if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", l.strip())]
    if code != 0: log("list-strategies failed", out[-800:])
    return names, (None if code == 0 else ("list-strategies failed: " + (short_error(out) or "no error line in its output")))

def class_files():
    m = {}
    for f in glob.glob(os.path.join(UD, "strategies", "*.py")):
        for c in re.findall(r"^class\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", open(f, errors="ignore").read(), re.M): m[c] = os.path.basename(f)
    return m

def inside_of(fname, name):
    """What the strategy's code contains, read from the frozen file without running it (inside.py). Never stops a run."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path: sys.path.insert(0, here)
        import inside
        path = fname if os.path.isabs(fname) else os.path.join(UD, "strategies", fname)
        return inside.describe(open(path, errors="ignore").read(), name)
    except Exception as e:
        return {"error": repr(e)[:200]}

def parse_last_backtest(bdir=None):
    bdir = bdir or os.path.join(UD, "backtest_results")
    last = json.load(open(os.path.join(bdir, ".last_result.json")))["latest_backtest"]
    path = os.path.join(bdir, last)
    if path.endswith(".zip"):
        z = zipfile.ZipFile(path)
        name = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n and "market_change" not in n][0]
        return json.loads(z.read(name))
    return json.load(open(path))

_PRICES = {}

def hourly_prices(pair):
    """(time each hourly close became known in ms, close) for one pair, from the candles on disk."""
    if pair not in _PRICES:
        import pandas as pd
        f = os.path.join(UD, "data", "binance", *(["futures"] if FUT else []),
                         pair.replace("/", "_").replace(":", "_") + ("-1h-futures.feather" if FUT else "-1h.feather"))
        d = pd.read_feather(f, columns=["date", "close"])
        known = ((d["date"] - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy("int64") + 3600000
        _PRICES[pair] = (known, d["close"].to_numpy("float64"))
    return _PRICES[pair]

def marked_equity(s):
    """(hours in ms, the wallet at each hour with open positions valued at that hour's price). Raises if it cannot be worked out."""
    import numpy as np
    hours = np.arange(-(-int(s["backtest_start_ts"]) // 3600000) * 3600000, int(s["backtest_end_ts"]) + 1, 3600000, dtype="int64")
    if len(hours) < 2: raise ValueError("under two hours of record")
    eq = np.full(len(hours), float(s.get("starting_balance") or 1000.0))
    for t in s.get("trades") or []:
        fills = sorted((o for o in t.get("orders") or [] if o.get("order_filled_timestamp")), key=lambda o: o["order_filled_timestamp"])
        i0 = int(np.searchsorted(hours, t["open_timestamp"], "left")); i1 = int(np.searchsorted(hours, t["close_timestamp"], "left"))
        eq[i1:] += float(t.get("profit_abs") or 0.0)  # once closed: the trade's real result, fees and funding included
        if i1 <= i0 or not fills: continue
        sign = -1.0 if t.get("is_short") else 1.0
        ft = np.array([o["order_filled_timestamp"] for o in fills], dtype="int64")
        amt = np.array([(1.0 if o["ft_is_entry"] else -1.0) * float(o["amount"]) for o in fills])
        cash = np.array([(-sign if o["ft_is_entry"] else sign) * float(o["amount"]) * float(o["safe_price"]) for o in fills])
        h = hours[i0:i1]
        k = np.searchsorted(ft, h, "right") - 1; ok = k >= 0; k = np.clip(k, 0, None)
        known, close = hourly_prices(t["pair"])
        pk = np.searchsorted(known, h, "right") - 1; ok &= pk >= 0; pk = np.clip(pk, 0, None)
        value = sign * np.cumsum(amt)[k] * close[pk] + np.cumsum(cash)[k]
        if FUT: value = np.maximum(value, -float(t.get("max_stake_amount") or t.get("stake_amount") or 0.0))  # isolated margin: a position cannot lose more than its margin
        eq[i0:i1] += np.where(ok, value, 0.0)
    return hours, eq

def marked_drawdown(s):
    """Worst drop of the wallet with open positions valued at each hour's price.
    Freqtrade's own drawdown only moves when a trade closes, so a bot that sits on a losing position (holding, a grid,
    a DCA bot, anything with leverage) looks safer than it was. Returns None when it cannot be worked out."""
    try:
        import numpy as np
        hours, eq = marked_equity(s)
        peak = np.maximum.accumulate(eq)
        return round(float(np.max((peak - eq) / np.where(peak > 0, peak, 1.0))), 6)
    except Exception as e:
        log("marked drawdown not worked out:", repr(e)[:200]); return None

def exposure(s):
    """Time in market and money in the market, from the trade list (audit of 2026-12-01): the share of hours with at least
    one open position, and the average share of the starting wallet that open positions held, at cost. A bot that sits in
    cash most of the time cannot be compared with holding the coins all the time. Returns None if it cannot be worked out."""
    try:
        import numpy as np
        h0 = -(-int(s["backtest_start_ts"]) // 3600000) * 3600000; n = (int(s["backtest_end_ts"]) - h0) // 3600000 + 1
        if n < 2: return None
        inm = np.zeros(n, bool); inv = np.zeros(n)
        for t in s.get("trades") or []:
            k0 = max(0, (int(t["open_timestamp"]) - h0) // 3600000); k1 = min(n - 1, (int(t["close_timestamp"]) - h0) // 3600000)
            if k1 < k0: continue
            inm[k0:k1 + 1] = True; inv[k0:k1 + 1] += float(t.get("max_stake_amount") or t.get("stake_amount") or 0.0)
        start = float(s.get("starting_balance") or 1000.0)
        return {"time_in_market": round(float(inm.mean()), 4), "avg_invested": round(float(inv.mean() / start), 4)}
    except Exception as e:
        log("exposure not worked out:", repr(e)[:200]); return None

# Fixed past trades, and frozen records (2026-12-20, owner: engine fix 1, "fixed past trades and replay from the last flat
# point"). Every bot used to be replayed from its first day every day: the run grew with every day and every bot, and a
# changed input could move a past number (it happened once, on Dec 8). Now:
#  - The cut. After each replay the lab looks for the latest UTC midnight at least CKPT_MIN_AGE_DAYS old at which the bot
#    held nothing, opened nothing in the two candles after it and closed nothing in the CKPT_QUIET_H hours before it (so a
#    cooldown or protection that looks back at recent trades sees nothing either way). Trades closed by then are fixed:
#    they are kept, as they were, in <the lab's data folder>/checkpoints/<bot>.json with the wallet at that midnight.
#  - The next day's replay starts at the cut with that wallet, and its trades are joined to the fixed ones. Only bots that
#    passed the warm-up check (recursive_ok) are cut: their indicators settle within their warm-up, so a replay that starts
#    later sees the same signals. A cut is dropped (and the bot replayed from its first day once) if its code, its replay
#    method (minute by minute or not), Freqtrade's version or its first day changed.
#  - Frozen. A spot bot that fell more than 30% from a peak (the site's graveyard, which never empties) and a bot flagged
#    by the lookahead check (a replay of it can't be trusted) are not replayed any more: their last record stays published,
#    with the day and the reason (r["frozen"]).
CKPT_MIN_AGE_DAYS = int(os.environ.get("LAB_CKPT_MIN_AGE_DAYS", "2"))
CKPT_QUIET_H = int(os.environ.get("LAB_CKPT_QUIET_H", "24"))
GRAVE_DD = 0.30
DAY_MS = 86400000

def _tf_ms(tf):
    m = re.fullmatch(r"(\d+)([mhdw])", str(tf or "5m"))
    return int(m.group(1)) * {"m": 60000, "h": 3600000, "d": DAY_MS, "w": 7 * DAY_MS}[m.group(2)] if m else 300000

def _ck_path(n):
    return os.path.join(UD, "checkpoints", re.sub(r"[^A-Za-z0-9_.-]", "_", n) + ".json")

def load_ck(n):
    try: return json.load(open(_ck_path(n)))
    except Exception: return None

def drop_ck(n):
    try: os.remove(_ck_path(n))
    except OSError: pass

def ck_valid(ck, meta, code_sha, detail, ftv):
    """Why a cut can't be used, or None."""
    if not ck: return "none"
    if ck.get("added") != meta.get("added"): return "first day changed"
    if ck.get("code") != code_sha: return "code changed"
    if (ck.get("detail") or None) != (detail or None): return "replay method changed"
    if ftv and ck.get("ft") and ck.get("ft") != ftv: return "Freqtrade version changed"
    if meta.get("recursive_ok") is not True: return "warm-up check not passed"
    if ck.get("warmup") != (meta.get("warmup") or {}).get("used"): return "warm-up changed"
    return None

def flat_point(s, added, today, after_ms=None):
    """The latest UTC midnight (ms) to cut a record at, or None (see above). after_ms: only later than this."""
    trades = s.get("trades") or []; tfm = _tf_ms(s.get("timeframe")); quiet = CKPT_QUIET_H * 3600000
    first = int(dt.datetime(added.year, added.month, added.day, tzinfo=dt.timezone.utc).timestamp() * 1000) + DAY_MS
    m = int(dt.datetime(today.year, today.month, today.day, tzinfo=dt.timezone.utc).timestamp() * 1000) - CKPT_MIN_AGE_DAYS * DAY_MS
    end = int(s.get("backtest_end_ts") or m)
    while m >= first and m > (after_ms or 0):
        if m <= end and not any((int(t["open_timestamp"]) < m < int(t["close_timestamp"])) or (m <= int(t["open_timestamp"]) < m + 2 * tfm)
                                or (m - quiet < int(t["close_timestamp"]) <= m) for t in trades):
            return m
        m -= DAY_MS
    return None

def make_ck(n, s, m_ms, meta, code_sha, detail, ftv):
    """The fixed past of a record at the cut m_ms: every trade closed by then, and the wallet after them."""
    start = float(s.get("starting_balance") or 1000.0)
    fixed = [t for t in s.get("trades") or [] if int(t["close_timestamp"]) <= m_ms]
    return {"bot": n, "day": dt.datetime.utcfromtimestamp(m_ms / 1000).strftime("%Y-%m-%d"), "ms": m_ms, "added": meta.get("added"),
            "code": code_sha, "detail": detail or None, "ft": ftv, "timeframe": s.get("timeframe"), "starting_balance": start,
            **({"warmup": meta["warmup"]["used"]} if meta.get("warmup") else {}),
            "balance": round(start + sum(float(t.get("profit_abs") or 0.0) for t in fixed), 10),
            "backtest_start": s.get("backtest_start"), "backtest_start_ts": s.get("backtest_start_ts"), "trades": fixed}

def market_change_of(tf, start_ts, end_ts, pairs):
    """Holding the coins over the record, as Freqtrade reports it: the mean over the pairs of the last close in the record
    over the first, on the strategy's own candles. None if the candles aren't on disk."""
    import pandas as pd
    out = []
    for p in pairs:
        f = os.path.join(UD, "data", "binance", *(["futures"] if FUT else []),
                         p.replace("/", "_").replace(":", "_") + (f"-{tf}-futures.feather" if FUT else f"-{tf}.feather"))
        try: d = pd.read_feather(f, columns=["date", "close"])
        except Exception: continue
        ms = (d["date"] - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)
        w = d.loc[(ms >= int(start_ts)) & (ms <= int(end_ts)), "close"]
        if len(w) >= 2 and float(w.iloc[0]) > 0: out.append(float(w.iloc[-1]) / float(w.iloc[0]) - 1)
    return sum(out) / len(out) if out else None

def stitch(ck, seg, pairs):
    """The whole record: the fixed past from the cut, then the replay that started at the cut with its wallet."""
    s = dict(seg)
    trades = list(ck["trades"]) + list(seg.get("trades") or [])
    start = float(ck.get("starting_balance") or 1000.0)
    final = float(seg.get("final_balance") or (float(seg.get("starting_balance") or ck["balance"]) + float(seg.get("profit_total_abs") or 0)))
    wins = sum(1 for t in trades if float(t.get("profit_abs") or 0) > 0); losses = sum(1 for t in trades if float(t.get("profit_abs") or 0) < 0)
    bal, peak, dd = start, start, 0.0
    for t in sorted(trades, key=lambda t: int(t["close_timestamp"])):  # the account's drawdown on closed trades, as Freqtrade counts it
        bal += float(t.get("profit_abs") or 0.0); peak = max(peak, bal); dd = max(dd, (peak - bal) / peak if peak > 0 else 0.0)
    s.update(trades=trades, total_trades=len(trades), starting_balance=start, final_balance=final,
             profit_total=final / start - 1, profit_total_abs=final - start, wins=wins, losses=losses,
             draws=len(trades) - wins - losses, winrate=(wins / len(trades)) if trades else 0.0,
             max_drawdown_account=dd, max_relative_drawdown=dd,
             backtest_start=ck.get("backtest_start"), backtest_start_ts=ck.get("backtest_start_ts"), fixed_through=ck["day"])
    mc = market_change_of(s.get("timeframe") or ck.get("timeframe"), ck.get("backtest_start_ts"), seg.get("backtest_end_ts"), pairs)
    if mc is not None: s["market_change"] = mc
    return s

def freeze_reason(r):
    """Why a record stops being replayed, or None (see above)."""
    if r.get("lookahead_bias") is True: return "flagged by the lookahead check, so a replay of it can't be trusted"
    lv = r.get("live") or {}
    dd = lv.get("max_drawdown_marked", lv.get("max_drawdown"))
    if not FUT and r.get("status") == "ok" and dd is not None and float(dd) > GRAVE_DD:
        return "fell more than 30% from a peak (the graveyard, which a bot never leaves)"
    return None

# The gate before the forward test (2026-12-21, owner: "we should only run strategies where the backtest is positive"; on the
# lab's own data he chose a bar of -15% instead). Of 182 bots, the 45-day backtest on Nov 28 ranked what each did from Nov 28
# to Dec 21 well (rank correlation 0.75): the bots whose backtest was below about -20% went up 1% of the time, median -16%.
# A cut at 0% kept 12 of the 25 best and mostly bots that rarely trade (median 9 trades in 45 days), so the bar is -15%:
#   - a new bot starts its forward record only if its 45-day backtest made more than PARK_BAR;
#   - a running bot whose own forward record is at or below PARK_BAR after PARK_AFTER_DAYS days stops being replayed;
#   - a parked bot stays listed with its numbers and the reason, and every PARK_RETEST_DAYS days gets a fresh 45-day backtest.
#     Above the bar it starts again: a new forward record from that day, and an earlier record stays on its page as it was.
# Paid runs (closed: and sealed: files, and described/ files listed in described/paid.json, which since 2026-12-25 also names the
# free public tests we promised someone for 30 days) are never parked, nor the AI
# league's or the prompt tool's bots (their own seasons, run elsewhere), nor the yardsticks (holding the coins, and the leverage
# ladder). The graveyard and the lookahead freeze come first.
# The bar follows the market (2026-12-24, owner: "this is too strict"). The numbers above were measured in weeks when the coins only
# fell, and there a low bar for losses picks the bots that sit in cash. Tested again on every bot with a record, by its 45-day
# backtest on the first day of each stretch (result over the stretch, median and share up):
#   Nov 28 to Dec 21, coins -15%: above the bar -0.8%, 25% up; -15% to -25%: -12%, 8% up. The bar helps when prices fall.
#   Nov 21 to Dec 3,  coins +8%:  above the bar  0.0%, 45% up; -15% to -25%: +1.3%, 77% up; -25% to -40%: +2.7%, 69% up.
#   Dec 7 to Dec 21,  coins +1%:  above the bar  0.0%, 31% up; -15% to -25%: +1.2%, 52% up.
# On Dec 24, 131 of the 237 spot bots refused for their backtest had lost less than the coins they trade (which fell 32%). So the
# bar is PARK_BAR or what the bot's own coins did over the same days, whichever is lower, and never below PARK_FLOOR.
PARK_BAR = float(os.environ.get("LAB_PARK_BAR", "-0.15"))
PARK_FLOOR = float(os.environ.get("LAB_PARK_FLOOR", "-0.40"))
RELEASE_PER_DAY = int(os.environ.get("LAB_RELEASE_PER_DAY", "60"))  # parked bots a day whose retest is brought forward because the bar moved
PARK_AFTER_DAYS = int(os.environ.get("LAB_PARK_AFTER_DAYS", "30"))
PARK_RETEST_DAYS = int(os.environ.get("LAB_PARK_RETEST_DAYS", "30"))
# Too quiet to test (2026-12-22): of the 100 bots above the bar on Dec 21, 37 had made fewer than 10 trades in 45 days and 17 none
# at all, so the bar alone mostly rewards sitting still while the coins fell 39%. At that pace a record needs months to say
# anything. So a new bot also needs PARK_MIN_TRADES trades in its 45-day backtest (PARK_MIN_TRADES_SLOW on 4h candles; daily bots
# are exempt, because a daily trend filter is meant to sit in cash through a falling market), and a running bot that has made no
# trade at all after PARK_QUIET_DAYS days is parked, the same 60 days after which the site takes it off the board. Both get the
# same retest as the rest.
# The rule about too few trades was the wrong way round (2026-12-30, owner: "we have very strict rules which are limiting our ability
# to find the best strategies"). Tested on 762 spot bots at 18 moments between mid 2023 and mid 2026, with only what was known then
# (long records, both coin lists), and what each made over the next 180 days:
#   past the old gate (above -15% and 10 trades in 45 days):   middle -13%, 25% up, 47% lost over 15%
#   turned away for few trades only:                           middle   0%, 51% up, 11% lost over 15%
#   up over its years so far on at least one coin list:        middle   0%, 48% up, 11% lost over 15%   (1,435 of 2,892 turned away)
#   past the old gate, but down on both lists:                 middle -24%, 16% up, 62% lost over 15%
#   more than 150 trades per 45 days:                          middle -75%,  1% up, 98% lost over 15%, also when its last 45 days were up
# Of 273 bots that trade that often none is up over its years on either list; of 260 that trade less than 20 times in 45 days 28% are
# up on both. Trading costs, so trading often loses. So on the spot board:
#   - the years decide (long_entry): better than LONG_NEAR on at least one coin list, it starts; worse on both, it doesn't;
#   - a file too young or too quiet for that needs one trade in 45 days instead of ten, and at most PARK_MAX_TRADES;
#   - the ones with the steadiest years start first;
#   - a running bot that is up on both lists is parked at LONG_PARK, not at the bar: after 90 days down over 15% such bots made a
#     middle +6% over the next 180 days (37 cases). The leverage board has no long records and keeps its rules.
# Fifteen versions of these rules were compared the same day (948 bots, 27 moments, "winner": up over 2% on both lists over the next
# 180 days). Share of winners among the bots let in, and share of all winners caught: the old gate 14.6% and 49%; up on one list and
# young files up to 150 trades 25.9% and 63%; near misses down to -15% and young files up to 50 trades 26.3% and 70%. A score learned
# from ten measures did no better on moments it had not seen (14.6% against 14.0%). Of 471 bots over 50 trades per 45 days, 2 are up
# over their years on both lists.
PARK_MIN_TRADES = int(os.environ.get("LAB_PARK_MIN_TRADES", "10" if FUT else "1"))
PARK_MIN_TRADES_SLOW = int(os.environ.get("LAB_PARK_MIN_TRADES_SLOW", "5" if FUT else "1"))
PARK_MAX_TRADES = int(os.environ.get("LAB_PARK_MAX_TRADES", "0" if FUT else "50"))  # in 45 days; 0: no limit
PARK_QUIET_DAYS = int(os.environ.get("LAB_PARK_QUIET_DAYS", "60"))
SAME_MIN_TRADES = 10  # two backtests with this many trades and the same result to the last digit are the same bot

YARDSTICK = re.compile(r"^TAS(Hold|Lev)")  # holding the coins, and the leverage ladder (one rule at 1x to 10x): the yardsticks

def park_exempt(meta, name=""):
    """Paid runs are never parked, nor the yardsticks every record is compared with (holding Bitcoin or five coins, and the
    leverage ladder): parking them would leave the comparisons without their control."""
    if YARDSTICK.match(name or ""): return True
    src = str(meta.get("source") or "")
    if src.startswith(("closed:", "sealed:")): return True
    if src.startswith("tas-workers:strategy-lab/" + os.path.basename(DESCRIBED) + "/"):
        try: paid = json.load(open(os.path.join(DESCRIBED, "paid.json")))
        except Exception: paid = {}
        return os.path.basename(src) in paid
    return False

def too_quiet(bt):
    """Why a 45-day backtest has too few trades to start a forward record, or None."""
    n = bt.get("trades"); want = {"1d": 0, "4h": PARK_MIN_TRADES_SLOW}.get(bt.get("timeframe"), PARK_MIN_TRADES)
    if n is None or int(n) >= want: return None
    made = "no trade" if not n else f"only {n} trade{'s' if n != 1 else ''}"
    return f"its 45-day backtest made {made}; a bot needs {want} to start a forward record"

def too_busy(bt):
    """Why a 45-day backtest has too many trades to start a forward record, or None."""
    n = int(bt.get("trades") or 0)
    if not PARK_MAX_TRADES or n <= PARK_MAX_TRADES: return None
    return (f"its 45-day backtest made {n:,} trades; of 471 bots that trade more than 50 times in 45 days, "
            "2 made money on both of our coin lists over the years after their author last changed them, because every trade costs money")

def park_bar(market):
    """The bar for a result made while the bot's coins moved by market (a fraction, Freqtrade's market_change): PARK_BAR, or the
    coins' own result when that is lower, and never below PARK_FLOOR."""
    try: m = float(market)
    except (TypeError, ValueError): return PARK_BAR
    return PARK_BAR if m != m else max(min(PARK_FLOOR, PARK_BAR), min(PARK_BAR, m))

def bar_words(market):
    """The bar in words, for the reason on a parked bot's page."""
    b = park_bar(market)
    if b >= PARK_BAR: return f"the {PARK_BAR * 100:+.0f}% bar"
    return f"the {b * 100:+.1f}% bar" + (" (what its coins did over the same days)" if b == float(market) else f" (its coins made {float(market) * 100:+.1f}%, and the bar stops there)")

# The long record (2026-12-29, engine audit). A public file has a date: the day its author last changed it. Every price after that
# day is new to the author, so a test over those years is as honest as a forward test, and it is years long instead of weeks.
# since/ in this repo runs it once per file: from that day (2022 at the earliest) to Nov 7, 2026, when the Lab's own records begin,
# one calendar year at a time, same 20 coins, fees and rules, with another 0.2% taken off every round trip. On 309 bots it ranked the
# 45 days after Nov 7 a little better than the 45 days before did (rank correlation 0.85 against 0.79). Two numbers written here on
# December 29 were wrong: 0.26 for the 45 days (losses measured against $1,000 instead of what each bot had left) and 0.77 for the
# long record (a day's losses added up instead of compounded). The long record also has a verdict on bots that trade too rarely for
# 45 days, and enough days to tell skill from luck. It is best at the losers: of 142 bots that lost more than half their money a year
# over two years or more, 2% were up in the next 45 days. And the "10 trades in 45 days" rule turns away bots
# that simply trade less often: of 108 that are up over two years or more, 83 made fewer than 10 trades in their first backtest. So:
#   - a new bot that lost more than LONG_BAD a year over at least a year (two years if only settled candle by candle) does not start
#     a forward record;
#   - one that is up over two years or more, settled minute by minute and not caught reading future prices, starts one, however quiet
#     or poor its last 45 days were, and isn't parked for being quiet;
#   - every other bot goes through the 45-day backtest as before. Bots that already run keep running.
# October 10 and 11, 2025 are left out: in that crash some coins printed a fraction of their price for a minute, and dip buyers made
# up to four times their money at prices nobody could count on. Minute by minute matters too: MultipleOTTStrategy made 254 times its
# money candle by candle and lost all of it minute by minute, so a good verdict needs the minutes. The other way round, some bots
# do better minute by minute, up to 2.7 times (ActionZone: $583 by candles, $1,551 by minutes), which is why LONG_BAD is as low as
# half the money a year: 2.7 times what is left after two such years is still a loss.
# The Lab's coins are today's 20, so the ones that died on the way are missing, and that flatters every bot that buys dips. So every
# file is also run on the 20 coins that were the most traded when each year began, LUNA and other dead ones included ("then" in the
# file). Of the bots up on today's coins about half are still up there, and none beats luck any more. Starting a record costs little,
# so today's coins are enough for that; the Proven stage (realism.stage) needs both.
# The leverage board has a file of its own (2027-01-02): the same author's file, run there with shorts, leverage and funding, is another bot.
# Until that day it read the spot file, and two bots showed years they had made on spot.
LONG_FILE = os.environ.get("LAB_LONG_RECORDS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "long-records-futures.json" if FUT else "long-records.json"))
LONG_BAD, LONG_BAD_DAYS, LONG_GOOD_DAYS, LONG_TRADES = -0.50, 365, 730, 50
_LONG = {"at": None, "rows": {}, "past": {}}
# Half of the Lab's public files are too young for a record of their own: their author changed them this year (2026-12-30). They were
# run from 2022 to November 7, 2026 all the same. The author could see those prices, so being up proves nothing and changes nothing.
# But of 444 files that ran on both coin lists, 300 lost over 15% on both, most of them nearly everything: a file that fails even on the
# years its author could look at has no reason to start. "past" in long-records.json; never published, never a point in its favour.

def long_records():
    """{"<SHA-256 of the author's file>:<the author's class name>": its long record}, read again when the file changes."""
    try:
        at = os.path.getmtime(LONG_FILE)
        if at != _LONG["at"]: j = json.load(open(LONG_FILE)); _LONG.update(rows=j.get("records") or {}, past=j.get("past") or {}, at=at)
    except Exception: _LONG.update(at=None, rows={}, past={})
    return _LONG["rows"]

def file_of(reg, n, queued=None):
    """The key of the very file the Lab holds for this strategy (or of its author's, if we renamed it), or None."""
    was = (reg.get("renamed") or {}).get(n) or {}
    sha = was.get("sha256") or (reg.get("sha256") or {}).get((reg.get("strategies", {}).get(n) or {}).get("file") or "")
    if not sha and queued:
        try: sha = sha256(os.path.join(UD, "queue", queued))
        except OSError: sha = None
    return f"{sha}:{was.get('class') or n}" if sha else None

def long_of(reg, n, queued=None):
    """The long record of this strategy, or None."""
    return (long_records().get(file_of(reg, n, queued)) if long_records() else None)

def past_lost(reg, n, queued=None):
    """What a file without a long record made over the years its author could see, if it lost on both coin lists; None otherwise."""
    p = _LONG["past"].get(file_of(reg, n, queued)) if long_records() or _LONG["past"] else None
    if not p or int(p["days"]) < LONG_ENTRY_DAYS or int(p["trades"]) < LONG_ENTRY_TRADES or max(float(p["result"]), float(p["then"])) > LONG_NEAR: return None
    return p

def long_yearly(r):
    """What the long record comes to per year."""
    return max(1 + float(r["result"]), 0.0) ** (365 / max(int(r["days"]), 1)) - 1

def long_verdict(r):
    """"good", "bad" or None (it says too little, or it can't be trusted)."""
    if not r or r.get("peeks") or int(r.get("trades") or 0) < LONG_TRADES: return None
    if int(r["days"]) >= (LONG_BAD_DAYS if r.get("minute_by_minute") else LONG_GOOD_DAYS) and long_yearly(r) <= LONG_BAD: return "bad"
    if int(r["days"]) >= LONG_GOOD_DAYS and float(r["result"]) > 0 and r.get("minute_by_minute"): return "good"
    return None

LONG_ENTRY_DAYS, LONG_ENTRY_TRADES, LONG_PARK, LONG_NEAR = 365, 30, -0.30, -0.15

def long_entry(r):
    """Do its years say that this bot may start (2026-12-30)? True: up, or down by less than 15%, on at least one of the two coin lists. False: worse on both.
    None: too young, too few trades, not run on both lists, or it reads future prices."""
    then = (r or {}).get("then") or {}
    if not r or r.get("peeks") or then.get("result") is None: return None
    if int(r.get("days") or 0) < LONG_ENTRY_DAYS or int(r.get("trades") or 0) < LONG_ENTRY_TRADES: return None
    return max(float(r["result"]), float(then["result"])) > LONG_NEAR

def long_solid(r):
    """Up over two years or more on both coin lists, settled minute by minute: the best the long record can say."""
    then = (r or {}).get("then") or {}
    return long_verdict(r) == "good" and bool(then.get("minute_by_minute")) and float(then.get("result") or 0) > 0

def start_rank(bt, long):
    """Who starts first: solid years, then good ones, then the others whose years let them in, each by how steady they were, then the best 45 days."""
    pt = float((bt or {}).get("profit_total") or 0); st = float((long or {}).get("steady") or 0)
    if long_solid(long): return (3, st, pt)
    if long_verdict(long) == "good": return (2, st, pt)
    return (1, st, pt) if long_entry(long) else (0, 0.0, pt)

def park_new(bt, today, long=None, past=None):
    """A new bot whose years say no (past: those of past_lost(), for a file too young for a record), or, without a long record, whose 45-day backtest is at or below the bar or has too few or too
    many trades: parked before its forward record starts. None otherwise."""
    pt = bt.get("profit_total")
    if bt.get("status") != "ok" or pt is None: return None
    v, may = long_verdict(long), long_entry(long)
    if v == "good" or (may and v != "bad"): return None
    if may is False and v != "bad":
        y = round(int(long["days"]) / 365, 1)
        return {"on": str(today), "kind": "backtest", "long": True, "backtest": round(float(pt), 4),
                "why": f"over the {y:g} years after its author last changed it, it turned $1,000 into ${max(1 + float(long['result']), 0) * 1000:,.0f} on today's coins "
                       f"and into ${max(1 + float(long['then']['result']), 0) * 1000:,.0f} on the coins that were big at the time",
                "retest_on": str(today + dt.timedelta(days=365))}
    if v == "bad":
        return {"on": str(today), "kind": "backtest", "long": True, "backtest": round(float(pt), 4),
                "why": f"it turned $1,000 into ${max(1 + float(long['result']), 0) * 1000:,.0f} from {dt.date.fromisoformat(long['since']):%B %-d, %Y}, just after its author last changed it, to November 7, 2026",
                "retest_on": str(today + dt.timedelta(days=365))}
    if past:
        return {"on": str(today), "kind": "backtest", "long": True, "past": True, "backtest": round(float(pt), 4),
                "why": f"even over the years its author could look at, 2022 to November 2026, it turned $1,000 into ${max(1 + float(past['result']), 0) * 1000:,.0f} on today's coins "
                       f"and into ${max(1 + float(past['then']), 0) * 1000:,.0f} on the coins that were big at the time",
                "retest_on": str(today + dt.timedelta(days=365))}
    if float(pt) > park_bar(bt.get("market_change")):
        why, busy = too_quiet(bt), too_busy(bt)
        if busy: return {"on": str(today), "kind": "backtest", "busy": True, "backtest": round(float(pt), 4), "why": busy, "retest_on": str(today + dt.timedelta(days=180))}
        return why and {"on": str(today), "kind": "backtest", "quiet": True, "backtest": round(float(pt), 4), "why": why,
                        "retest_on": str(today + dt.timedelta(days=PARK_RETEST_DAYS))}
    return {"on": str(today), "kind": "backtest", "backtest": round(float(pt), 4),
            "bar": round(park_bar(bt.get("market_change")), 4),
            "why": f"its 45-day backtest made {float(pt) * 100:+.1f}%, at or below {bar_words(bt.get('market_change'))} for starting a forward record",
            "retest_on": str(today + dt.timedelta(days=PARK_RETEST_DAYS))}

def park_running(live, days, today, long=None):
    """A running bot whose own forward record is at or below the bar after PARK_AFTER_DAYS days, or has no trade at all after
    PARK_QUIET_DAYS. None otherwise."""
    pt = (live or {}).get("profit_total")
    if (live or {}).get("status") != "ok" or pt is None or days < PARK_AFTER_DAYS: return None
    if live.get("trades") == 0 and days >= PARK_QUIET_DAYS and long_verdict(long) != "good":
        return {"on": str(today), "kind": "record", "quiet": True, "record": round(float(pt), 4), "record_days": days,
                "why": f"it made no trade in {days} days", "retest_on": str(today + dt.timedelta(days=PARK_RETEST_DAYS))}
    if float(pt) > park_bar(live.get("market_change")) or (long_solid(long) and float(pt) > LONG_PARK): return None
    return {"on": str(today), "kind": "record", "record": round(float(pt), 4), "record_days": days, "bar": round(park_bar(live.get("market_change")), 4),
            "why": f"its forward record was {float(pt) * 100:+.1f}% after {days} days, at or below {bar_words(live.get('market_change'))}",
            "retest_on": str(today + dt.timedelta(days=PARK_RETEST_DAYS))}

def bar_moved(reg, prev, today):
    """Parked bots that today's bar would not have parked (2026-12-24), judged on the numbers they were parked with.
      - a record: it goes on from its own first day, and the days it missed are replayed like any others, because it should never
        have stopped (meta["resumed"] says when and why it had);
      - a backtest: its retest is brought forward to tomorrow, RELEASE_PER_DAY a run, the ones furthest above their coins first.
        A fresh backtest then decides, as for every parked bot.
    A bot parked for its years is left alone unless they say something else now. Returns (records resumed, retests brought forward)."""
    resumed, near = [], []
    for n, m in reg.get("strategies", {}).items():
        pk = m.get("parked"); p = prev.get(n) or {}
        if not pk or m.get("retired") or m.get("frozen"): continue
        lr = long_of(reg, n)
        if pk.get("kind") == "record":
            if not pk.get("quiet") and (p.get("live") or {}).get("status") == "ok" and park_running(p["live"], int(pk.get("record_days") or PARK_AFTER_DAYS), today, lr) is None: resumed.append(n)
            continue
        if dt.date.fromisoformat(pk["retest_on"]) <= today + dt.timedelta(days=1): continue
        bt = p.get("backtest") or {}; up = bool(long_entry(lr)) or long_verdict(lr) == "good"
        if pk.get("long") and not up: continue
        if up or (bt.get("status") == "ok" and bt.get("profit_total") is not None and park_new(bt, today, lr, past_lost(reg, n)) is None):
            gap = float(bt.get("market_change") or 0) - float(bt.get("profit_total") or 0)
            near.append((tuple(-x for x in start_rank(bt, lr)[:2]), gap, n))
    for n in resumed:
        m = reg["strategies"][n]; pk = m.pop("parked"); m.pop("pretest", None); m.pop("retest_tries", None)
        m["resumed"] = {"on": str(today), "parked_on": pk["on"], "why": pk.get("why")}
    near = [n for *_, n in sorted(near)][:RELEASE_PER_DAY]  # the steadiest years first, then the ones furthest above their coins
    for n in near:
        reg["strategies"][n]["parked"] = dict(reg["strategies"][n]["parked"], retest_on=str(today + dt.timedelta(days=1)), brought_forward=str(today))
        reg["strategies"][n]["retest_tries"] = 0
    if resumed or near: log("the bar moved:", len(resumed), "records go on,", len(near), "parked bots retested tomorrow")
    return resumed, near

TRADE_FIELDS = ("pair", "is_short", "open_timestamp", "close_timestamp", "open_rate", "close_rate", "amount", "stake_amount",
                "max_stake_amount", "profit_ratio", "profit_abs", "fee_open", "fee_close", "leverage", "exit_reason", "enter_tag",
                "funding_fees", "nr_of_successful_entries")

def save_trades(name, s, label):
    """Every trade of a forward record, published next to results.json (2026-12-02), so that time in market, costs and
    random-entry comparisons can be worked out from the trades themselves. Paper trades only."""
    try:
        rows = [{k: t.get(k) for k in TRADE_FIELDS if t.get(k) is not None} for t in s.get("trades") or []]
        save_json(os.path.join(PUB, "trades", re.sub(r"[^A-Za-z0-9_.-]", "_", name) + ".json"),
                  {"strategy": name, "record": label, "start": s.get("backtest_start"), "end": s.get("backtest_end"),
                   "starting_balance": s.get("starting_balance"), "trades": rows})
    except Exception as e:
        log("trade list not saved:", name, repr(e)[:200])

def refusal(out):
    """Freqtrade's reason when it will not run a strategy with this config, or None.
    It logs "Configuration error: ..." and then exits with code 0 (2026.10 sets no exit code for that case), so a zero
    exit code alone does not mean a backtest ran. Until 2026-11-12 the lab took it to mean that, read the previous
    strategy's result file, found no entry and published "ok" with every number empty: 18 bots, for three days."""
    m = re.search(r"Configuration error: (.+)", out or "")
    return m.group(1).strip() if m else None

def short_error(out):
    """What went wrong, in one line, for the open data: the exception Python ended with, or else Freqtrade's last ERROR
    line, with file paths cut to the file name. Until 2026-11-19 the last 600 characters of Freqtrade's output were
    published as they were: a Python traceback with the runner's paths. The full output stays in the server's log."""
    lines = [l.strip() for l in (out or "").splitlines() if l.strip()]
    pick = next((l for l in reversed(lines) if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Exit)\b", l)), None)
    if pick is None:
        pick = next((m.group(1) for m in (re.search(r" - ERROR - (.+)", l) for l in reversed(lines)) if m), None)
    if not pick:
        return None
    pick = re.sub(r"(?:[A-Za-z]:)?(?:[/\\][\w.\-]+)+[/\\]([\w.\-]+)", r"\1", pick)
    return pick[:240]

def wants_market(why):
    """The refusal a strategy with market orders gets from a config priced for limit orders ("same" side of the book)."""
    return bool(why) and why.startswith("Market ") and "price_side" in why

def backtest(name, start, tf=None, market=False, end=None, keep=False, detail=None, bdir=None, timeout=None, spath=None, wallet=None, warm=None):
    """One Freqtrade backtest. detail: a finer timeframe to settle each candle with ("1m"), or None. bdir: the folder its
    result goes to (one per worker when several run at once). timeout: seconds, BT_TIMEOUT if None. spath: another folder
    to find the strategy in (a quick check, 2026-12-18), or None for the lab's own strategies. wallet: the paper wallet to
    start with instead of $1,000 (a replay from a fixed point, 2026-12-20), or None. warm: the bot's meta["warmup"], to start
    with as many candles as a live bot has (2026-12-22), or None for what its file asks for."""
    timeout = timeout or BT_TIMEOUT
    if bdir: os.makedirs(bdir, exist_ok=True)
    wcfg = []
    if wallet is not None:
        wpath = os.path.join(bdir or UD, "wallet-" + re.sub(r"[^A-Za-z0-9_.-]", "_", name) + ".json")
        save_json(wpath, {"dry_run_wallet": round(float(wallet), 8)}); wcfg = ["-c", wpath]
    code, out = sh(["freqtrade", "backtesting", "-c", CFG] + (["-c", MARKET_CFG] if market else []) + wcfg + warm_args(warm, start)
                   + ["--userdir", UD, "--strategy", name,
                      "--timerange", start.strftime("%Y%m%d") + "-" + (end.strftime("%Y%m%d") if end else ""), "--export", "trades", "--cache", "none"]
                   + (["--timeframe", tf] if tf else []) + (["--timeframe-detail", detail] if detail else [])
                   + (["--backtest-directory", bdir] if bdir else []) + (["--strategy-path", spath] if spath else []), timeout)
    if detail and code != 124 and "Detail timeframe must be smaller" in (out or ""):
        # it runs on candles as fine as the detail: run it as it is, and remember why it was not settled minute by minute
        return dict(backtest(name, start, tf, market, end, keep, None, bdir, timeout, spath, wallet, warm), detail_note="it runs on 1-minute candles already")
    if code == 124: return {"status": "timeout", "error": f"did not finish in {timeout} seconds"}
    if code < 0: return {"status": "killed", "error": "stopped by the system, most likely for using too much memory"}
    why = refusal(out)
    if why:
        # Its author chose market orders, so it is run with the pricing those need. A backtest fills at candle prices
        # either way; the note travels with the result so the site can show the same extra config in "run it yourself".
        # Of the 18 strategies this hid, 15 set market orders (13 in their own class, 2 through a parent class), one
        # sets a stoploss of 0, and two were not explained by reading their files: their reason is in the next run's data.
        if not market and wants_market(why): return backtest(name, start, tf, True, end, keep, detail, bdir, timeout, spath, wallet, warm)
        return {"status": "error", "error": "Freqtrade will not run this strategy with the lab's settings: " + why}
    if code != 0:
        if not tf and "Timeframe needs to be set" in out:  # example strategies that leave the timeframe to the user
            return dict(backtest(name, start, "5m", market, end, keep, detail, bdir, timeout, spath, wallet, warm), timeframe_note="not set by the strategy; run on 5m")
        if not FUT and "can_short" in out:  # the spot lab lists futures-only strategies but does not run them
            return {"status": "not_spot", "error": "futures-only strategy (it needs shorting); the lab runs spot"}
        log("backtest error", name, out[-600:])
        return {"status": "error", "error": "Freqtrade stopped on this strategy: " + (short_error(out) or "no error line in its output")}
    s = parse_last_backtest(bdir)["strategy"].get(name)
    if not s:
        # Freqtrade ended without an error code but the newest result file has nothing for this strategy, so what was
        # read is another strategy's file (or an empty entry). It is an error, with the end of Freqtrade's output kept
        # so the open data says why.
        log("no result", name, out[-500:])
        e = short_error(out)
        return {"status": "error", "error": "the run ended without a result for this strategy" + (f". Last error: {e}" if e else "")}
    # A callback that raises (custom_stake_amount, adjust_trade_position ...) is logged by Freqtrade and skipped, so the
    # run finishes without that part of the strategy. The record says which parts did not run (2026-12-03).
    cb = sorted(set(re.findall(r"Unexpected error .{0,200}? calling <bound method \w+\.(\w+)", out or "")))
    r = summary_of(s, detail, market, cb, keep)
    if not warm and not keep: r["asks_for"] = asked_for(out)[0]  # the warm-up its own file asks for
    return r

def summary_of(s, detail=None, market=False, cb=(), keep=False):
    """The record's numbers from a Freqtrade result (one backtest, or a fixed past joined to a replay)."""
    trades = s.get("trades", [])
    extra = {"leverage": max([t.get("leverage") or 1 for t in trades] or [1]),
             "liquidations": sum(1 for t in trades if t.get("exit_reason") == "liquidation"),
             "shorts": sum(1 for t in trades if t.get("is_short")), "funding_fees": round(sum(t.get("funding_fees") or 0 for t in trades), 4)} if FUT else {}
    return {**extra, "status": "ok", "timeframe": s.get("timeframe"), "trades": s.get("total_trades", len(trades)),
            "profit_total": s.get("profit_total"), "profit_abs": s.get("profit_total_abs"),
            "max_drawdown": s.get("max_drawdown_account", s.get("max_relative_drawdown")), "max_drawdown_marked": marked_drawdown(s),
            "winrate": s.get("winrate"), "wins": s.get("wins"), "losses": s.get("losses"),
            "market_change": s.get("market_change"), "start": s.get("backtest_start"), "end": s.get("backtest_end"),
            **({"orders_note": MARKET_NOTE} if market else {}), **({"callback_errors": cb} if cb else {}), **({"_raw": s} if keep else {}),
            "detail": detail}

LA_DETAIL = {}  # the last lookahead-analysis row: what it found (biased signals, biased indicators) or why it could not decide

def _range(start, end):
    return start.strftime("%Y%m%d") + "-" + (end.strftime("%Y%m%d") if end else "")

def la_run(name, start, end=None, pairs=None, market=False, out_csv="/tmp/lookahead.csv", spath=None, tf=None, min_trades=None, timeout=None):
    """Freqtrade's lookahead analysis of one strategy from `start` to `end` (whole UTC days; open-ended when end is None)
    on `pairs`. Returns (True if it reads candles that had not closed yet, False if not, None if Freqtrade could not
    decide; its row: signals checked, biased signals and indicators, or why it could not decide). Safe to run several at
    once with different out_csv files."""
    if os.path.exists(out_csv): os.remove(out_csv)
    detail = {}
    code, out = sh(["freqtrade", "lookahead-analysis", "-c", CFG] + (["-c", MARKET_CFG] if market else [])
                   + ["--userdir", UD, "--strategy", name, "--timerange", _range(start, end), "-p", *(pairs or LA_PAIRS),
                      "--lookahead-analysis-exportfilename", out_csv] + (["--strategy-path", spath] if spath else [])
                   + (["--timeframe", tf] if tf else []) + (["--minimum-trade-amount", str(min_trades)] if min_trades else []), timeout or BT_TIMEOUT)
    if min_trades: detail["min_trades"] = min_trades
    if tf: detail["timeframe"] = tf
    if os.path.exists(out_csv):
        for row in csv.DictReader(open(out_csv)):
            if row.get("strategy") == name or len(row) and name in json.dumps(row):
                detail.update({k: (row.get(k) or "").strip() for k in ("has_bias", "total_signals", "biased_entry_signals",
                                                                        "biased_exit_signals", "biased_indicators")})
                if (row.get("total_signals") or "").strip().isdigit(): detail["trades_checked"] = int(row["total_signals"])
                v = (row.get("has_bias") or "").strip().lower()
                if v in ("true", "false"): return v == "true", detail
    m = re.search(re.escape(name) + r".*?\|\s*(True|False)\s*\|", out or "")
    few = re.search(r"found (\d+) trades which is less than minimum_trade_amount (\d+)", out or "")
    if not m and few and not detail.get("has_bias"):  # Freqtrade leaves the file empty when it can't decide
        detail["has_bias"] = f"not decided: {few.group(1)} trades in the test window, the check needs {few.group(2)}"
        detail["trades_found"] = int(few.group(1))
    if code == 124: detail["has_bias"] = f"not decided: the check did not finish in {timeout or BT_TIMEOUT} seconds"
    elif not m and not detail.get("has_bias"):
        e = short_error(out)
        if e: detail["has_bias"] = "not decided: " + e
    return ((m.group(1) == "True") if m else None), detail

def lookahead(name, start, market=False):
    """The AI league's lookahead check, as it has run since 2026-11-22 (3 coins, open-ended), with its row in LA_DETAIL."""
    v, d = la_run(name, start, None, LA_PAIRS, market)
    LA_DETAIL.clear(); LA_DETAIL.update(d)
    return v

RECURSIVE_LIMIT = 1.0  # percent: an indicator may differ by at most this much from its value with 499 candles of warm-up
RC_DETAIL = {}

def own_column(out, declared):
    """[(indicator, its difference in percent at the strategy's own warm-up, or None if that can't be told)] from Freqtrade's
    recursive-analysis table, whose columns are in number order (see "Warm-up as a live bot has it")."""
    head = None; rows = []
    for line in (out or "").splitlines():
        c = [x.strip() for x in re.split(r"[│┃]", line)[1:-1]]
        if len(c) < 2: continue
        if any("from strategy" in x for x in c[1:]): head = next(i for i, x in enumerate(c) if i and "from strategy" in x)
        elif c[0].lower() in ("indicator", "indicators"):
            if head is None and str(declared) in c[1:]: head = c.index(str(declared))
        elif all(re.fullmatch(r"-?[\d.]+%|nan%|-|", x) for x in c[1:]): rows.append(c)
    k = head or 1; res = []
    for c in rows:
        v = None
        for x in c[k:]:  # "nan%": the two values differ but one is 0, empty or not a number; the next longer warm-up decides
            if x == "-": v = 0.0; break
            if x and x != "nan%": v = float(x[:-1]); break
        res.append((c[0], v))
    return res

def wu_run(name, start, end=None, market=False, warm=None):
    """Freqtrade's recursive analysis (the warm-up check, 2026-12-03): are the strategy's indicators the same with its own
    startup candles as with 499? An indicator that needs more history than the strategy asks for (a long EMA, anything
    recursive) gives different values, and so different trades, depending on where a backtest starts. Returns (True if
    every indicator is within RECURSIVE_LIMIT percent, False if one is not, None if Freqtrade could not decide; what it
    found). A file that declares no warm-up candles is checked as if it asked for WARMUP_IF_NONE (2026-12-06), and says so.
    warm: the bot's meta["warmup"], if its record is replayed with a live bot's warm-up; then that is what is checked."""
    detail = {}
    base = ["freqtrade", "recursive-analysis", "-c", CFG] + (["-c", MARKET_CFG] if market else [])
    tail = ["--userdir", UD, "--strategy", name, "--timerange", _range(start, end), "-p", *LA_PAIRS, "--startup-candle", "199", "499"]
    if warm: detail.update(declared_startup=warm.get("declared"), checked_with=warm_n(warm, start))
    code, out = sh(base + warm_args(warm, start) + tail, BT_TIMEOUT)
    asked, tf = asked_for(out)
    if asked is not None and not warm: detail.update(startup=asked, timeframe=tf)
    if "invalid startup candle count of 0" in (out or ""):
        detail.update(declared_startup=0, checked_with=WARMUP_IF_NONE)
        code, out = sh(base + ["-c", WARMUP_CFG] + tail, BT_TIMEOUT)
        asked = WARMUP_IF_NONE
    table = own_column(out, asked); rows = [r for r in table if r[1] is not None]
    if "Recursive Analysis" in (out or "") and rows:
        worst = max(rows, key=lambda r: abs(r[1]))
        detail.update({"worst_indicator": worst[0], "worst_diff_pct": worst[1], "indicators": len(table)})
        if len(table) > len(rows): detail["not_comparable"] = [r[0] for r in table if r[1] is None][:10]
        if "lookahead bias on indicators" in out.lower() and "no lookahead bias on indicators" not in out.lower():
            detail["indicator_lookahead"] = True
        return abs(worst[1]) <= RECURSIVE_LIMIT, detail
    if code == 0 and "Recursive Analysis" not in (out or "") and "No variance" in (out or ""):
        return True, detail
    if code == 124: detail["error"] = f"did not finish in {BT_TIMEOUT} seconds"
    else:
        e = short_error(out)
        if e: detail["error"] = e
    return None, detail

def recursive(name, start, market=False):
    """wu_run() for one caller at a time, with what it found in RC_DETAIL."""
    v, d = wu_run(name, start, None, market)
    RC_DETAIL.clear(); RC_DETAIL.update(d)
    return v

# ---- AI league --------------------------------------------------------------------------------------------------------
SHIM = '''"""Written by the Strategy Lab (tas-workers strategy-lab/lab.py), not by the model. AI league, {season}.

It loads the model's file exactly as it came, {rel} (SHA-256 {sha}), and runs its class {model_class}
under the name {cls}, with one change the league's rules make for every bot: leverage is cut to {cap:g}x.
"""
import importlib.util as _iu
from freqtrade.strategy import IStrategy  # noqa: F401
_spec = _iu.spec_from_file_location({modname!r}, {path!r})
_mod = _iu.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


class {cls}(_mod.{model_class}):
    def leverage(self, *args, **kwargs):
        return min({cap!r}, float(super().leverage(*args, **kwargs)))
'''

def league_seasons():
    """Every season with a league.json, sorted. Empty on the spot lab and until the first answers are committed."""
    if not LEAGUE_DIR or not os.path.isdir(LEAGUE_DIR): return []
    out = []
    for f in sorted(glob.glob(os.path.join(LEAGUE_DIR, "*", "league.json"))):
        try: m = json.load(open(f)); m["_dir"] = os.path.dirname(f); out.append(m)
        except Exception as e: log("league.json not read:", f, repr(e)[:200])
    return out

def league_load_error(path):
    """Why the model's file does not import, in one line (its own code, run the way Freqtrade would load it)."""
    code, out = sh([sys.executable, "-c", "import importlib.util as u,sys; s=u.spec_from_file_location('m', sys.argv[1]); "
                    "m=u.module_from_spec(s); s.loader.exec_module(m)", path], 180)
    if code == 0: return None
    return "the file does not load: " + (short_error(out) or ("timeout" if code == 124 else "no error line"))

def install_league(reg):
    """Copy each season's model files in once, unchanged, check them with admit(), and write the wrapper each bot runs as.
    Returns {class name: (season, bot)} for the bots that can be run; the others carry their reason in the registry."""
    runnable = {}
    lg = reg.setdefault("league", {})
    for m in league_seasons():
        season = m["season"]; st = lg.setdefault(season, {"bots": {}, "start": None})
        frozen_dir = os.path.join(UD, "league", season); os.makedirs(frozen_dir, exist_ok=True)
        for b in m.get("bots", []):
            cls = b["class"]; meta = st["bots"].setdefault(cls, {})
            meta.update(lab=b.get("lab"), model=b.get("model"), model_id=b.get("model_id"), answered_at=b.get("answered_at"),
                        answered_model=b.get("answered_model"), file=b.get("file"))
            if not b.get("file"):
                meta["status"] = "did_not_run"; meta["reason"] = b.get("note") or "no Python file in the answer"; continue
            src = os.path.join(m["_dir"], b["file"]); dest = os.path.join(frozen_dir, b["file"])
            if not os.path.exists(dest): shutil.copyfile(src, dest)
            sha = sha256(dest); meta.setdefault("code_sha256", sha)
            if meta["code_sha256"] != sha or sha256(src) != sha:
                log("WARNING: league file changed since it was added:", season, b["file"])
            shim = os.path.join(UD, "strategies", f"{LEAGUE_PREFIX}{season}_{cls}.py")
            why, found = admit(open(dest, errors="ignore").read())
            model_class = cls if cls in found else (found[0] if len(found) == 1 else None)
            if why: why = "the lab's checker refused the file: it " + why
            elif league_imports_outside(open(dest, errors="ignore").read()):
                why = "it imports " + ", ".join(league_imports_outside(open(dest, errors="ignore").read())) + ", which the prompt did not allow"
            elif not model_class: why = f"no class named {cls}, and {len(found)} other strategy classes to choose from"
            else: why = league_load_error(dest)  # loaded once on its own first, so a file that hangs or crashes cannot stall the board's listing
            if why:
                meta["status"] = "did_not_run"; meta["reason"] = why
                if os.path.exists(shim): os.remove(shim)
                continue
            if model_class != cls: meta["named"] = model_class  # it named its class differently: run as written, noted on the page
            else: meta.pop("named", None)
            open(shim, "w").write(SHIM.format(
                season=season, rel=f"league/{season}/{b['file']}", sha=sha, model_class=model_class, cls=cls,
                cap=float(m.get("leverage_cap", 3.0)), modname=f"tas_league_{season}_{cls}", path=dest))
            meta["status"] = "ready"; meta.pop("reason", None)
            runnable[cls] = (season, b)
        if m.get("bots") and not st.get("start"):
            st["start"] = str(dt.datetime.utcnow().date())  # the first day all its bots are in: the season's days count from here
    return runnable

def league_outcome(s, cap_dd):
    """What the $1,000 became, the worst drop beside it, and the hour and reason the bot was retired, if it was.
    Retired at the first liquidation of any position, or at the first hour the wallet (open positions at that hour's
    price) is more than cap_dd below its peak so far. Its value is then the wallet at that hour; nothing after counts."""
    import numpy as np
    hours, eq = marked_equity(s)
    peak = np.maximum.accumulate(eq); dd = (peak - eq) / np.where(peak > 0, peak, 1.0)
    events = []
    liq = [t for t in s.get("trades") or [] if t.get("exit_reason") == "liquidation"]
    if liq:
        t = min(liq, key=lambda t: t["close_timestamp"])
        events.append((int(np.searchsorted(hours, t["close_timestamp"], "left")),
                       f"liquidated: {t['pair']} " + ("short" if t.get("is_short") else "long")))
    over = np.nonzero(dd > cap_dd)[0]
    if len(over): events.append((int(over[0]), f"fell more than {cap_dd:.0%} from its peak"))
    if events:
        i, why = min(events); i = min(i, len(eq) - 1)
        return {"value": round(float(eq[i]), 2), "worst_drop": round(float(np.max(dd[:i + 1])), 6), "retired": why,
                "retired_at": dt.datetime.utcfromtimestamp(int(hours[i]) / 1000).strftime("%Y-%m-%d %H:%M")}
    return {"value": round(float(eq[-1]), 2), "worst_drop": round(float(np.max(dd)), 6)}

def league_counts(s, retired_at=None):
    """A bot's trades as the league counts them (2026-12-22). The daily backtest keeps trading after a bot is retired, so
    for a retired bot only the trades opened before that hour count, and only what had happened by then (DeepSeek was shown
    with 1,267 trades when it was out after about 740). fees: what the exchange charged on every order, in dollars.
    out_within_hour: trades closed within the hour they opened, which is how a stop set too close to the price shows up."""
    until = None
    if retired_at:
        until = int(dt.datetime.strptime(retired_at, "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    trades = [t for t in s.get("trades") or [] if until is None or t["open_timestamp"] < until]
    closed = [t for t in trades if until is None or t["close_timestamp"] <= until]
    fees = 0.0
    for t in trades:
        for o in t.get("orders") or []:
            ts = o.get("order_filled_timestamp")
            if not ts or (until is not None and ts > until): continue
            fees += float(o["amount"]) * float(o["safe_price"]) * float(t.get("fee_open" if o["ft_is_entry"] else "fee_close") or 0.0)
    return {"trades": len(trades), "shorts": sum(1 for t in trades if t.get("is_short")),
            "winrate": (sum(1 for t in closed if (t.get("profit_abs") or 0) > 0) / len(closed)) if closed else 0.0,
            "funding_fees": round(sum(t.get("funding_fees") or 0 for t in closed), 4), "fees": round(fees, 2),
            "out_within_hour": sum(1 for t in closed if t["close_timestamp"] - t["open_timestamp"] < 3600000)}

def run_league(reg, names, runnable, today):
    """One table per season: every bot, run on the leverage board from the season's start for its days (30)."""
    out = {}
    for m in league_seasons():
        season = m["season"]; st = reg["league"][season]; days_total = int(m.get("days", 30))
        start = dt.date.fromisoformat(st["start"]); end = start + dt.timedelta(days=days_total); day = (today - start).days
        if st.get("final_table"):  # over: the result stays as it was worked out, and its bots are not replayed any more (2026-12-23)
            out[season] = st["final_table"]; continue
        rows = []
        for b in m.get("bots", []):
            cls = b["class"]; meta = st["bots"][cls]
            r = {k: meta.get(k) for k in ("lab", "model", "model_id", "answered_model", "answered_at", "file", "code_sha256", "named")}
            r["class"] = cls
            if meta.get("file") and meta.get("code_sha256"):
                r["inside"] = inside_of(os.path.join(UD, "league", season, meta["file"]), meta.get("named") or cls)
            if meta.get("status") == "did_not_run":
                r.update(status="did_not_run", reason=meta.get("reason")); rows.append(r); continue
            if cls not in names:
                r.update(status="did_not_run", reason=league_load_error(os.path.join(UD, "league", season, meta["file"])) or
                         "Freqtrade did not list the strategy: its file loads, but Freqtrade could not read the class")
                rows.append(r); continue
            if meta.get("retired_lab"):
                r.update(status="did_not_run", reason=meta["retired_lab"]); rows.append(r); continue
            if meta.get("lookahead_bias") is None and meta.get("lookahead_tries", 0) < LOOKAHEAD_TRIES:
                meta["lookahead_tries"] = meta.get("lookahead_tries", 0) + 1
                reg["running"] = cls; save_json(REG, reg)
                meta["lookahead_bias"] = lookahead(cls, today - dt.timedelta(days=20), bool(meta.get("market_orders")))
                meta["lookahead_detail"] = dict(LA_DETAIL) or None  # shown on the league page as found, e.g. which indicators
                reg["running"] = None
            r["lookahead_bias"] = meta.get("lookahead_bias")
            r["lookahead_detail"] = meta.get("lookahead_detail")
            r["lookahead_tries"] = meta.get("lookahead_tries", 0)
            if day < 1:
                r.update(status="waiting", reason=f"its record starts on {start}"); rows.append(r); continue
            reg["running"] = cls; save_json(REG, reg)
            bt = backtest(cls, start, market=bool(meta.get("market_orders")), end=end if today >= end else None, keep=True)
            reg["running"] = None
            if bt.get("orders_note"): meta["market_orders"] = True
            if bt.get("status") in ("timeout", "killed"):
                meta["strikes"] = meta.get("strikes", 0) + 1
                if meta["strikes"] >= STRIKES:
                    meta["retired_lab"] = f"did not finish under the lab's limits {STRIKES} days in a row ({bt.get('error')})"
                r.update(status="did_not_run", reason=bt.get("error")); rows.append(r); continue
            meta["strikes"] = 0
            if bt.get("status") != "ok":
                r.update(status="did_not_run", reason=bt.get("error")); rows.append(r); continue
            raw = bt.pop("_raw")
            try: oc = league_outcome(raw, float(m.get("retire_drawdown", 0.30)))
            except Exception as e:
                log("league outcome not worked out:", cls, repr(e)[:200])
                oc = {"value": round(1000.0 * (1 + float(bt.get("profit_total") or 0)), 2), "worst_drop": bt.get("max_drawdown_marked")}
            r.update(status="retired" if oc.get("retired") else "ok", **oc,
                     **{k: bt.get(k) for k in ("trades", "leverage", "liquidations", "shorts", "funding_fees", "winrate",
                                               "market_change", "start", "end", "orders_note") if bt.get(k) is not None})
            try: r.update(league_counts(raw, oc.get("retired_at")))
            except Exception as e: log("league counts not worked out:", cls, repr(e)[:200])
            rows.append(r)
        # A bot Freqtrade's lookahead check flags is shown with its numbers but not ranked (2026-12-02): it reads candles
        # that had not closed yet, so its value is not comparable with the others'.
        for r in rows:
            if r["status"] in ("ok", "retired") and r.get("lookahead_bias") is True:
                r["unranked"] = "lookahead: Freqtrade's check found it reads candles that had not closed yet"
        ranked = sorted([r for r in rows if r["status"] in ("ok", "retired") and not r.get("unranked")], key=lambda r: -r["value"])
        for i, r in enumerate(ranked): r["rank"] = i + 1
        out[season] = {"season": season, "title": m.get("title"), "start": str(start), "end": str(end),
                       "day": max(0, min(day, days_total)), "days": days_total, "final": today >= end + dt.timedelta(days=1),
                       "leverage_cap": m.get("leverage_cap", 3.0), "retire_drawdown": m.get("retire_drawdown", 0.30), "bots": rows}
        # The first full result after the last day is the season's result for good. Until 2026-12-23 every bot would have been replayed
        # each day for ever, so a corrected candle could have moved a finished season. A day on which a bot didn't run doesn't count.
        if out[season]["final"] and rows and not any(r["status"] == "waiting" or (r["status"] == "did_not_run" and st["bots"][r["class"]].get("status") != "did_not_run"
                                                                                  and not st["bots"][r["class"]].get("retired_lab")) for r in rows):
            st["final_table"] = dict(out[season], final_on=str(today)); out[season] = st["final_table"]; save_json(REG, reg)
    return out

LOOKAHEAD_BETWEEN = os.environ.get("LAB_LOOKAHEAD_BETWEEN", "1") == "1"

# 2026-12-21: the two labs share the server's cores. On Dec 21 the leverage board's checks between its runs (the third round's
# longer windows) ran through the spot run, and every spot bot took about 29% longer (the run went from 2.2 to 3.0 hours).
# No check between runs starts in this window of UTC hours, in either lab: it covers both daily runs (spot 02:00, leverage
# board 04:00) and the time they take. "" turns it off. The quick checks of newly submitted strategies are not held.
def _quiet(v):
    try:
        a, b = (int(x) for x in v.split("-")); return (a, b) if 0 <= a < b <= 24 else None
    except Exception: return None
CHECK_QUIET = _quiet(os.environ.get("LAB_CHECK_QUIET", "2-6"))

def check_deadline(now=None):
    """The time by which a check between runs must be done: this lab's next run, or the next quiet window if it comes
    first. Inside the window it is now, so no check starts."""
    now = now or dt.datetime.utcnow()
    d = next_run_epoch(now)
    if CHECK_QUIET:
        a, b = CHECK_QUIET
        epoch = lambda t: (t - dt.datetime(1970, 1, 1)).total_seconds()
        if a <= now.hour < b: return epoch(now)
        q = now.replace(hour=a, minute=0, second=0, microsecond=0)
        if now >= q: q += dt.timedelta(days=1)
        d = min(d, epoch(q))
    return d

def next_run_epoch(now=None):
    """When the next daily run starts (RUN_HOUR, UTC), in seconds."""
    now = now or dt.datetime.utcnow()
    t = now.replace(hour=RUN_HOUR, minute=0, second=0, microsecond=0)
    if now >= t: t += dt.timedelta(days=1)
    return (t - dt.datetime(1970, 1, 1)).total_seconds()

def lab_pairs():
    return json.load(open(CFG))["exchange"]["pair_whitelist"]

def check_end(reg):
    """The last day the lab has candles for: the day of its last successful download (the morning run), else yesterday.
    A check that ends at "now" finds no candles for its last hours (2026-12-06), so every check ends here."""
    try: return dt.date.fromisoformat(reg["data_through"])
    except Exception: return dt.datetime.utcnow().date() - dt.timedelta(days=1)

def new_check_round(reg):
    """Once per CHECK_ROUND: a strategy still without a lookahead or warm-up verdict gets its tries back. True if any did."""
    changed = False
    for meta in reg.get("strategies", {}).values():
        if meta.get("check_round", 1) >= CHECK_ROUND: continue
        if meta.get("lookahead_bias") is None: meta["lookahead_tries"] = 0
        if meta.get("recursive_ok") is None: meta["recursive_tries"] = 0
        meta["check_round"] = CHECK_ROUND; changed = True
    for meta in reg.get("strategies", {}).values():  # 2026-12-22: every failed warm-up check was read again, see WARMUP_ROUND
        if meta.get("warmup_round", 0) >= WARMUP_ROUND: continue
        if meta.get("recursive_ok") is False: meta["recursive_ok"] = None; meta["recursive_tries"] = 0
        meta["warmup_round"] = WARMUP_ROUND; changed = True
    return changed

def la_job(n, meta, end, prev=None):
    """The arguments of a strategy's next lookahead check: all the lab's coins, LA_WINDOWS[try] days to `end`; from the
    third round (see above), longer windows for slow strategies, the backtest's timeframe for a strategy that leaves it to
    the user, a lower trade minimum for one that trades rarely, and more time on fewer coins for one that ran out of it.
    prev: the strategy's last published result (its timeframe), or None."""
    tries = meta.get("lookahead_tries", 0)
    days = LA_WINDOWS[min(tries, len(LA_WINDOWS) - 1)]
    args = {"name": n, "start": None, "end": end, "pairs": lab_pairs(), "market": bool(meta.get("market_orders"))}
    if meta.get("check_round", 1) >= 3:
        r = prev or {}; bt = r.get("backtest") or {}
        tf = (r.get("live") or {}).get("timeframe") or bt.get("timeframe")
        last = meta.get("lookahead_detail") or {}; why = str(last.get("has_bias") or "")
        if tf in ("1h", "4h", "1d"): days = LA_WINDOWS_SLOW[min(tries, len(LA_WINDOWS_SLOW) - 1)]
        elif last.get("trades_found") is not None or tries: days = LA_WINDOW_FAST_MAX
        if last.get("trades_found") is not None or "trades in the test window" in why or tries: args["min_trades"] = LA_MIN_TRADES
        if bt.get("timeframe_note") and tf: args["tf"] = tf
        if "did not finish" in why: args["timeout"] = 2 * BT_TIMEOUT; args["pairs"] = lab_pairs()[:LA_SLOW_PAIRS]
    args["start"] = end - dt.timedelta(days=days)
    return args, days

def apply_lookahead(meta, v, detail, days, today, coins=None):
    meta["lookahead_bias"] = v; meta["lookahead_detail"] = dict(detail, window_days=days, coins=coins or len(lab_pairs())) if detail or days else None
    meta["lookahead_checked"] = str(today)

def settle_lookahead(meta, today):
    """2026-12-27: Freqtrade's warm-up check also reports when an indicator itself uses later candles. When the lookahead
    check couldn't decide in all its tries, that report settles it: the bot is flagged like any other that uses future
    data. Three bots built on a cycle length worked out from the whole price history sat in the spot board's top ten that
    week, because their lookahead check always crashed. On that day 38 of the 39 bots with such a report and a finished
    lookahead check had failed it; a lookahead check that passed still wins. Returns True if it flagged the bot."""
    rd = meta.get("recursive_detail") or {}
    if meta.get("lookahead_bias") is not None or meta.get("lookahead_tries", 0) < LOOKAHEAD_TRIES or not rd.get("indicator_lookahead"): return False
    was = dict(meta.get("lookahead_detail") or {})
    meta["lookahead_bias"] = True; meta["lookahead_checked"] = str(today)
    meta["lookahead_detail"] = dict(was, has_bias="True", undecided=was.get("has_bias"), found_by="recursive-analysis")
    return True

def apply_warmup(meta, v, detail, today):
    meta["recursive_ok"] = v; meta["recursive_detail"] = detail or None; meta["recursive_checked"] = str(today)
    if v is False and not meta.get("frozen") and set_warmup(meta, (detail or {}).get("startup"), (detail or {}).get("timeframe"), today,
                                                            "its indicators had not settled with the candles its file asks for"):
        meta["recursive_ok"] = None; meta["recursive_tries"] = 0  # checked again with the warm-up its record now gets

CHECK_NEEDS = ("lookahead", "warm-up", "days of forward record", " trades (")

def check_priority(n, prev):
    """Strategies the checks stand between and a stage first: fewest other rules unmet, then the ones that are up, then
    the most trades. The other rules come from the last run's stage_needs."""
    r = prev.get(n) or {}; lv = r.get("live") or {}
    other = sum(1 for x in r.get("stage_needs") or [] if not any(k in x for k in CHECK_NEEDS))
    return (other, 0 if (lv.get("profit_total") or 0) > 0 else 1, -(lv.get("trades") or 0), n)

def lookahead_backlog(deadline):
    """The checks between daily runs (since 2026-12-02): lookahead and warm-up checks for every strategy still without a
    verdict, up to CHECK_WORKERS at a time (2026-12-06; one at a time before, which on Dec 6 had decided 3 warm-up checks
    in 3 days). The lab is idle about 22 hours a day. Returns True if it ran checks (call again at once), False if there
    is nothing to check or no time before the next run."""
    if time.time() + 2 * BT_TIMEOUT + 300 > deadline: return False  # a retried check may take 2x BT_TIMEOUT (round 3)
    reg = load_reg(); strategies = reg.get("strategies", {})
    if new_check_round(reg): save_json(REG, reg)
    try: prev = {r["strategy"]: r for r in json.load(open(os.path.join(PUB, "results.json"))).get("results", [])}
    except Exception: prev = {}
    prev.update(private_sealed())  # runs still sealed get their checks too (2026-12-18)
    live = lambda n, m: not m.get("retired") and not m.get("parked") and (prev.get(n) or {}).get("status") == "ok"  # parked: no checks (2026-12-21)
    la = [("lookahead", n) for n, m in strategies.items()
          if m.get("lookahead_bias") is None and m.get("lookahead_tries", 0) < LOOKAHEAD_TRIES and live(n, m)]
    wu = [("warmup", n) for n, m in strategies.items()
          if m.get("recursive_ok") is None and m.get("recursive_tries", 0) < LOOKAHEAD_TRIES and live(n, m)]
    todo = sorted(la + wu, key=lambda j: (check_priority(j[1], prev), j[0]))[:CHECK_WORKERS]
    if not todo: return False
    end = check_end(reg); today = dt.datetime.utcnow().date(); jobs = []
    for kind, n in todo:  # a try counts before it runs, so a check that brings the lab down cannot loop
        meta = strategies[n]
        if kind == "lookahead":
            args, days = la_job(n, meta, end, prev.get(n)); meta["lookahead_tries"] = meta.get("lookahead_tries", 0) + 1
            jobs.append((kind, n, days, args))
        else:
            meta["recursive_tries"] = meta.get("recursive_tries", 0) + 1
            jobs.append((kind, n, 20, {"name": n, "start": end - dt.timedelta(days=20), "end": end, "market": bool(meta.get("market_orders")),
                                  **({"warm": meta["warmup"]} if meta.get("warmup") else {})}))
    reg["checking"] = [f"{k}:{n}" for k, n, _, _ in jobs]; save_json(REG, reg)
    from concurrent.futures import ThreadPoolExecutor
    def run(job):
        kind, n, days, args = job
        try:
            if kind == "lookahead": return job, la_run(**args, out_csv=f"/tmp/lookahead-{os.getpid()}-{re.sub(r'[^A-Za-z0-9_.-]', '_', n)}.csv")
            return job, wu_run(**args)
        except Exception as e:
            return job, (None, {"error": "the check failed: " + repr(e)[:160]})
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        done = list(pool.map(run, jobs))
    reg = load_reg(); strategies = reg.get("strategies", {})  # the registry as it is now, with the tries counted above
    left = len(la) + len(wu) - len(jobs)
    for (kind, n, days, _), (v, detail) in done:
        meta = strategies.get(n)
        if meta is None: continue
        if kind == "lookahead": apply_lookahead(meta, v, detail, days, today, len(_["pairs"]) if isinstance(_, dict) and _.get("pairs") else None)
        else: apply_warmup(meta, v, detail, today)
        log(("lookahead" if kind == "lookahead" else "warm-up check") + " between runs", n, v, f"({left} left)")
    reg["checking"] = []; save_json(REG, reg)
    return True

def ft_version():
    code, out = sh(["freqtrade", "--version"], 120)
    m = re.search(r"freqtrade\s+([0-9][\w.\-]*)", out or "", re.I)
    return m.group(1) if m else None

ADJUSTS = re.compile(r"position_adjustment_enable\s*(?::\s*bool\s*)?=\s*True")

def detail_plan(meta, prev):
    """(the finer timeframe to replay a strategy with, or None; why not, or None; seconds that run may take) from its
    registry entry and its last result. See DETAIL_TF."""
    if not DETAIL_TF: return None, None, None
    if meta.get("detail_off"): return None, meta["detail_off"], None
    if meta.get("strikes"):  # it did not finish under the lab's limits last time: no slower run on top
        return None, "it did not finish under the lab's limits on its last run", None
    tf = (prev.get("live") or {}).get("timeframe") or (prev.get("backtest") or {}).get("timeframe")
    try:
        if tf and realism.tf_ms(tf) <= realism.tf_ms(DETAIL_TF): return None, "it runs on 1-minute candles already", None
    except (ValueError, KeyError):
        pass
    try: src = open(os.path.join(UD, "strategies", meta.get("file") or "_"), encoding="utf-8", errors="replace").read()
    except OSError: src = ""
    secs = int(prev.get("seconds") or 0)  # a new strategy has no last run: it gets the lab's whole time limit
    if ADJUSTS.search(src):
        last = prev.get("live") or prev.get("backtest") or {}
        stays = last.get("status") == "ok" and last.get("detail") == DETAIL_TF  # its last run was minute by minute, and finished
        if secs > DCA_DETAIL_MAX_SECS and not stays:
            return None, f"it adds to its positions (a grid or DCA bot) and its last run took {secs} seconds, so minute by minute would be too slow", None
        return DETAIL_TF, None, (min(BT_TIMEOUT, max(DETAIL_MIN_BUDGET, DCA_BUDGET_X * secs)) if secs else BT_TIMEOUT)
    return DETAIL_TF, None, (min(BT_TIMEOUT, max(DETAIL_MIN_BUDGET, DETAIL_BUDGET_X * secs)) if secs else BT_TIMEOUT)

def price_at(pair, ms):
    """The last hourly close known at `ms`, or None."""
    try:
        import numpy as np
        known, close = hourly_prices(pair)
        i = int(np.searchsorted(known, ms, "right")) - 1
        return float(close[i]) if i >= 0 else None
    except Exception:
        return None

def live_copies():
    """{strategy: (start as a date, its fill events)} for every live paper copy the runner has started (runner/hub.py).
    A copy starts at a UTC midnight, so the lab's replay from that day starts as empty as the copy did."""
    out = {}
    try: names = sorted(os.listdir(RUNNER_DIR))
    except OSError: return out
    for n in names:
        try:
            st = json.load(open(os.path.join(RUNNER_DIR, n, "started.json")))
            day = dt.date.fromisoformat(str(st["started"])[:10])
            if time.time() - os.path.getmtime(os.path.join(RUNNER_DIR, n, "heartbeat")) > 2 * 3600: continue  # not running now
        except Exception:
            continue
        ev = []
        try:
            for line in open(os.path.join(RUNNER_DIR, n, "events.jsonl")):
                try: ev.append(json.loads(line))
                except ValueError: pass
        except OSError:
            pass
        out[n] = (day, ev)
    return out

def realism_of(n, raw, meta, costs, ticks, candles, pairs, dstats, today, keep=None):
    """The realism block of one forward record (realism.py). Each part is worked out on its own; one that fails is left
    out and the run goes on. `keep`, if given, receives the per-trade cost adjustments for the curve file."""
    out = {}; checked = []
    def ac():
        checked.append(realism.check_fills(raw, ticks, candles, bool(meta.get("market_orders"))))
        return realism.after_costs(raw, costs, ticks, candles, bool(meta.get("market_orders")), per_trade=True, checked=checked[0])
    for key, fn in (("after_costs", ac),
                    ("size_limit", lambda: realism.size_limit(raw, costs, checked[0]) if checked else None),
                    ("holding", lambda: realism.matched_holding(raw, candles, pairs)),
                    ("twins", lambda: realism.twins(n, raw, candles, day=str(today)))):
        try:
            v = fn()
            if v and "_adj" in v:
                adj = v.pop("_adj")
                if keep is not None: keep["adj"] = adj
            if v: out[key] = v
        except Exception as e:
            log("realism", key, "not worked out for", n, repr(e)[:200])
    try:
        hours, eq = marked_equity(raw)
        st = realism.daily_stats(hours, eq)
        if st: dstats[n] = st
    except Exception as e:
        log("daily returns not worked out for", n, repr(e)[:200])
    return out

def earlier_curve(n, k): return f"{n}.record{k}"

def keep_earlier_curve(n, k):
    """Keep the curve of a record that is about to be replaced by a new one (a parked bot started again), so it stays a try."""
    at = lambda x: os.path.join(PUB, "curves", re.sub(r"[^A-Za-z0-9_.-]", "_", x) + ".json")
    try: shutil.copyfile(at(n), at(earlier_curve(n, k)))
    except Exception as e: log("earlier record's curve not kept:", n, repr(e)[:160])

def frozen_stats(n, today):
    """Daily stats for the luck adjustment of a frozen bot: its saved curve, flat (no trades, nothing held) from the day it
    froze to today, so every bot ever tried still counts as a try. None if its curve is not on disk."""
    try: c = json.load(open(os.path.join(PUB, "curves", re.sub(r"[^A-Za-z0-9_.-]", "_", n) + ".json")))
    except Exception: return None, None
    eq = [float(x) for x in ((c.get("daily") or {}).get("equity") or [])]
    if not eq: return None, c
    last = dt.date.fromisoformat(c["daily"]["t"][-1]); eq += [eq[-1]] * max(0, (today - last).days)
    if len(eq) < 11: return None, c
    r = [b / a - 1 for a, b in zip(eq[:-1], eq[1:]) if a > 0]
    mu = sum(r) / len(r); sd = statistics.stdev(r) if len(r) > 1 else 0.0
    if not sd > 0: return None, c
    sd0 = statistics.pstdev(r); z = [(x - mu) / sd0 for x in r]
    return {"sr": mu / sd, "skew": sum(x ** 3 for x in z) / len(z), "kurt": sum(x ** 4 for x in z) / len(z), "days": len(r), "r": r}, c

def saved_shape(n, out, c):
    """What a record that is no longer replayed is made of, from its saved trades and curve: records that stopped before these
    numbers existed get them too (2026-12-23). Changes nothing if they are there already or the files aren't."""
    lv = out.get("live") or {}
    if not lv or "best_week_usd" in (lv.get("shape") or {}): return
    try:
        s = json.load(open(os.path.join(PUB, "trades", re.sub(r"[^A-Za-z0-9_.-]", "_", n) + ".json")))
        if not s.get("trades") or not s.get("end") or len(s["trades"]) != lv.get("trades"): return  # not this record's trades
        end = dt.datetime.fromisoformat(s["end"]).replace(tzinfo=dt.timezone.utc)
        out["live"] = dict(lv, shape=dict(realism.record_shape(s["trades"], end.timestamp() * 1000), median_day_usd=realism.median_day(c)))
    except Exception as e: log("record shape not worked out for", n, repr(e)[:160])

def finish_realism(results, dstats, phases):
    """After every strategy has run: the luck adjustment across all of them, then each one's stage."""
    try: dsr, sr0, tried, how = realism.deflated_sharpe(dstats)
    except Exception as e: dsr, sr0, tried, how = {}, None, len(dstats), {}; log("luck adjustment failed:", repr(e)[:200])
    for r in results:
        n = r["strategy"]
        if n in dsr:
            st = dstats[n]
            r.setdefault("realism", {})["luck"] = {"deflated_sharpe": dsr[n], "sharpe_daily": round(st["sr"], 5), "days": st["days"]}
        if r.get("status") == "ok" and r.get("live"):
            try:
                r["stage"], r["stage_needs"] = realism.stage(r, phases.get(r.get("added")))
            except Exception as e:
                log("stage not worked out for", n, repr(e)[:200])
    return {"strategies_in_luck_adjustment": tried, "sharpe_expected_from_luck_daily": sr0,
            **{k: how[k] for k in ("distinct_tries", "window_days", "spread", "spread_from") if k in (how or {})}}

CURVE_HOURS = 30 * 24

def curve_of(n, raw, adj, candles, pairs, sha, today):
    """One strategy's forward record as curves for charts (2026-12-06): the paper wallet with open positions at each hour's
    price, the same with costs and the trade-through rule applied as each trade closes, holding the coins with the same
    exposure, holding BTC, and the drop from the peak. Daily values are the wallet at 00:00 UTC on each date; "last" is
    the end of the record; the last 30 days are also given hour by hour. None if it cannot be worked out."""
    import numpy as np
    hours, eq = marked_equity(raw)
    start = float(raw.get("starting_balance") or 1000.0)
    # the end of the record is the backtester's own result: trades still open there are closed at the last price, as
    # Freqtrade does, so the last point matches the record's published profit (exit fees included)
    eq[-1] = start + sum(float(t.get("profit_abs") or 0.0) for t in raw.get("trades") or [])
    peak = np.maximum.accumulate(eq); dd = (peak - eq) / np.where(peak > 0, peak, 1.0)
    series = {"equity": eq, "drawdown": dd}
    if adj is not None:
        ac = eq.copy()
        for ts, d in adj: ac[min(int(np.searchsorted(hours, ts, "left")), len(ac) - 1):] += d
        series["after_costs"] = ac
    try:
        hs = realism.holding_series(raw, candles, pairs)
        if hs:
            he, v = hs; k = np.searchsorted(he, hours, "right") - 1
            series["holding_matched"] = start * np.where(k >= 0, v[np.clip(k, 0, None)], 1.0)
    except Exception as e: log("holding curve not worked out for", n, repr(e)[:160])
    btc = "BTC/USDT:USDT" if FUT else "BTC/USDT"
    try:
        known, close = hourly_prices(btc)
        k = np.searchsorted(known, hours, "right") - 1
        if k[0] >= 0: series["btc"] = start * close[np.clip(k, 0, None)] / close[k[0]]
    except Exception as e: log("btc curve not worked out for", n, repr(e)[:160])
    rnd = lambda key, x: [round(float(v), 4 if key == "drawdown" else 2) for v in x]
    mid = np.nonzero(hours % 86400000 == 0)[0]
    daily = {"t": [dt.datetime.utcfromtimestamp(int(hours[i]) // 1000).strftime("%Y-%m-%d") for i in mid]}
    daily.update({k: rnd(k, v[mid]) for k, v in series.items()})
    tail = slice(max(0, len(hours) - CURVE_HOURS), len(hours))
    return {"strategy": n, "code_sha256": sha, "start": dt.datetime.utcfromtimestamp(int(hours[0]) // 1000).strftime("%Y-%m-%d"),
            "as_of": str(today), "start_balance": start, "unit": "usd",
            "last": {"at": dt.datetime.utcfromtimestamp(int(hours[-1]) // 1000).strftime("%Y-%m-%dT%H:%MZ"), **{k: rnd(k, v[-1:])[0] for k, v in series.items()}},
            "daily": daily,
            "hourly_30d": {"t0": int(hours[tail][0]) // 1000, "step": 3600, "equity": rnd("equity", eq[tail]), "drawdown": rnd("drawdown", dd[tail])}}

def save_curves(curves, today):
    """curves/<strategy>.json for each strategy with a forward record, and curves/index.json listing them."""
    idx = []
    for c in curves:
        f = re.sub(r"[^A-Za-z0-9_.-]", "_", c["strategy"]) + ".json"
        save_json(os.path.join(PUB, "curves", f), c)
        idx.append({"strategy": c["strategy"], "file": f, "start": c["start"], "days": len(c["daily"]["t"]), **c["last"]})
    save_json(os.path.join(PUB, "curves", "index.json"), {
        "as_of": str(today), "schema": 1, "about": (
            "Each strategy's forward paper record as curves for charts, in US dollars from a $1,000 paper wallet. daily: the "
            "wallet at 00:00 UTC on each date; last: the end of the record; hourly_30d: the last 30 days hour by hour (t0 in "
            "Unix seconds, step in seconds). equity values open positions at each hour's price; after_costs applies the cost "
            "model and the trade-through rule to each trade when it closes; holding_matched holds the 20 coins with the "
            "strategy's own exposure; btc holds BTC; drawdown is the drop from the peak so far, as a fraction. Paper trades only."),
        "strategies": idx})

def costs_public(costs, ticks, today):
    """What the cost model charged on this run, per coin, for the open data."""
    coins = {}
    for pair, m in sorted(costs.items()):
        coins[pair] = {"samples": m["samples"], "half_spread_bps": m["half_spread_bps"], "tick": ticks.get(pair),
                       "per_side_bps": {side: m.get(side, {}) for side in ("buy", "sell")}}
    return {"as_of": str(today), "model_days": realism.MODEL_DAYS, "sample_every_seconds": realism.SAMPLE_EVERY,
            "about": ("What crossing Binance's order book cost, per side, in basis points of the order, for orders of each size: "
                      "the median (typical) and 90th percentile (stressed) of samples taken every 15 minutes over the last 7 days. "
                      "Market orders pay the typical cost after the exchange fee; under stress every fill pays the 90th percentile. "
                      "A limit order counts as filled only when the price traded at least one tick (the coin's price step) through it."),
            "coins": coins}

def engine_counts(results):
    """How many forward records were replayed minute by minute, how many candle by candle and why, and the live copies."""
    ok = [r for r in results if r.get("status") == "ok" and r.get("live")]
    why = {}
    for r in ok:
        if not r.get("detail"):
            k = (r.get("detail_note") or "not replayed minute by minute").removeprefix("it ").split(" (")[0].split(",")[0]
            why[k] = why.get(k, 0) + 1
    gaps = sorted(r["live_copy"]["gap_points"] for r in results if (r.get("live_copy") or {}).get("gap_points") is not None)
    hl_gaps = sorted(r["live_copy_hl"]["gap_points"] for r in results if (r.get("live_copy_hl") or {}).get("gap_points") is not None)
    return {"records": len(ok), "minute_by_minute": sum(bool(r.get("detail")) for r in ok), "candle_by_candle": why,
            "size_limits": sum(((r.get("realism") or {}).get("size_limit") or {}).get("limit_usd") is not None for r in ok),
            "live_copies": len(gaps), "live_copy_median_gap_points": gaps[len(gaps) // 2] if gaps else None,
            "live_copies_hyperliquid": len(hl_gaps), "live_copy_hl_median_gap_points": hl_gaps[len(hl_gaps) // 2] if hl_gaps else None,
            "copy_ready": sum(1 for r in results if (r.get("copy_ready") or {}).get("ok"))}

def run_once():
    t0 = time.time(); today = dt.datetime.utcnow().date()
    reg = load_reg(); reg.setdefault("files", {}); reg.setdefault("strategies", {})
    ftv = ft_version()  # a fixed past is kept only while Freqtrade's version stays the same (2026-12-20)
    if reg.get("running") in reg["strategies"]:  # the lab stopped part-way through this strategy last time: count it against the strategy
        strike(reg["strategies"][reg["running"]], "the lab stopped while it was running")
    try: was_running = json.load(open(RUNNING)).get("running") or []  # several at once since 2026-12-09
    except Exception: was_running = []
    for n in was_running:
        if n in reg["strategies"]: strike(reg["strategies"][n], "the lab stopped while it was running")
    reg["running"] = None; save_json(RUNNING, {"running": []})
    install_baselines(reg["files"])
    install_private(reg["files"])
    install_described(reg["files"])
    install_scouted(reg, today)
    install_sealed(reg)
    runnable = install_league(reg) if FUT else {}
    fetch_sources(reg["files"])
    if FUT: fetch_fut_extra(reg["files"])
    fetch_pinned(reg, collections=[] if GATE_BETWEEN else None)
    start_queued(reg, today)
    if GATE_BETWEEN: gate_public(reg)
    hashes = record_hashes(reg)
    names, list_err = list_strategies()
    if not names: raise RuntimeError("no strategies loaded: " + (list_err or "")[-400:])
    cf = class_files()
    league_names = {n for n, f in cf.items() if f.startswith(LEAGUE_PREFIX)}  # league bots get their own table, never the board
    for n in names:
        if n in league_names: continue
        if n not in reg["strategies"]:
            f = cf.get(n, ""); reg["strategies"][n] = {"added": str(today), "file": f, "source": reg["files"].get(f, ""), "lookahead_bias": None}
            p = (reg.get("pretests") or {}).get(n)
            if p and p.get("file") == f: reg["strategies"][n]["pretest"] = p  # its 45-day backtest, done between the runs
    reg.pop("pretests", None)
    save_json(REG, reg)
    code, out = sh(["freqtrade", "download-data", "-c", CFG, "--userdir", UD, "--timeframes", *TFS, "--days", "60"], 3600)
    if code != 0: log("download-data failed", out[-600:])
    else: reg["data_through"] = str(today)  # the checks end on this day (2026-12-06)
    dl_err = None if code == 0 else ("download-data failed: " + (short_error(out) or "no error line in its output"))
    deep = os.path.join(UD, ".deep_history_v1")
    if not os.path.exists(deep):  # once: long history on the slow timeframes, so strategies with long indicators get real values
        code, out = sh(["freqtrade", "download-data", "-c", CFG, "--userdir", UD, "--timeframes", "1h", "4h", "1d", "--days", "900", "--prepend"], 3600)
        if code == 0: open(deep, "w").write(str(today))
        else: log("deep history not downloaded, will retry:", out[-300:])
    new_check_round(reg)
    checked = 0; end = check_end(reg)
    for n, meta in sorted(reg["strategies"].items()):  # a check that cannot finish is tried twice, then left, so it never holds up the others
        if (meta.get("lookahead_bias") is None and meta.get("lookahead_tries", 0) < LOOKAHEAD_TRIES and checked < LOOKAHEAD_PER_DAY
                and n in names and not meta.get("retired")):
            reg["running"] = n; save_json(REG, reg)
            args, days = la_job(n, meta, end); meta["lookahead_tries"] = meta.get("lookahead_tries", 0) + 1
            v, detail = la_run(**args); apply_lookahead(meta, v, detail, days, today); checked += 1
            reg["running"] = None; save_json(REG, reg)
            log("lookahead", n, meta["lookahead_bias"])
    settled = [n for n, meta in reg["strategies"].items() if settle_lookahead(meta, today)]
    if settled: save_json(REG, reg); log("lookahead settled by the warm-up check:", *settled)
    results = []
    pairs = json.load(open(CFG))["exchange"]["pair_whitelist"]
    try: costs = realism.cost_model(COST_DIR)
    except Exception as e: costs = {}; log("cost model not read:", repr(e)[:200])
    try: ticks = realism.fetch_ticks(pairs, FUT, COST_DIR)
    except Exception: ticks = {}
    candles = realism.Candles(os.path.join(UD, "data", "binance"), FUT)
    dstats, phases, curves = {}, {}, []
    try: prev = {x["strategy"]: x for x in json.load(open(os.path.join(PUB, "results.json"))).get("results", [])}
    except Exception: prev = {}
    prev.update(private_sealed())  # runs still sealed are not in results.json (2026-12-18)
    try: bar_moved(reg, prev, today); save_json(REG, reg)
    except Exception as e: log("parked bots not looked at again:", repr(e)[:200])
    hidden = sealed_hidden(reg); sealed_curves = {}
    import queue, threading
    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock(); slots = queue.Queue(); now_running = set()
    for k in range(RUN_WORKERS): slots.put(os.path.join(UD, "backtest_results", f"w{k}"))
    def running(n, on):  # running.json names every strategy being replayed, so a crash part-way counts against each of them
        with lock:  # (its own small file: the registry is not written while the workers change it)
            (now_running.add if on else now_running.discard)(n)
            save_json(RUNNING, {"running": sorted(now_running)})

    def one(item, retry=False):
        n, meta = item
        added = dt.date.fromisoformat(meta["added"]); days = (today - added).days
        r = {"strategy": n, "source": meta.get("source"), "added": meta["added"], "days_live": days, "lookahead_bias": meta.get("lookahead_bias"),
             "recursive_ok": meta.get("recursive_ok"), "code_sha256": hashes.get(meta.get("file") or "")}
        lr = long_of(reg, n)
        if lr: r["long_record"] = dict(lr, verdict=long_verdict(lr))  # the years since its author last changed the file (2026-12-29)
        if n in (reg.get("renamed") or {}): r["renamed_from"] = reg["renamed"][n]  # {class, sha256}: its author's class name and file (2026-12-29)
        if meta.get("recursive_detail"): r["recursive_detail"] = meta["recursive_detail"]
        if meta.get("warmup"): r["warmup"] = meta["warmup"]  # 2026-12-22: replayed with as many candles as a live bot has
        if meta.get("lookahead_detail"): r["lookahead_detail"] = meta["lookahead_detail"]  # 2026-12-06: why a check is undecided, for the site
        if str(meta.get("source") or "").startswith("tas-workers:strategy-lab/" + os.path.basename(SCOUTED) + "/"):  # who found it, and where (2026-12-20)
            card = scout_card(meta.get("file") or "")
            if card: r["scout"] = {k: card[k] for k in SCOUT_CARD_PUBLIC if k in card}
        if meta.get("file") and not str(meta.get("source") or "").startswith(("closed:", "sealed:")):  # a closed or sealed file's summary stays private
            r["inside"] = inside_of(meta["file"], n)
        if n not in names: r.update(status="not_loadable"); return r
        wd = None if meta.get("retired") else withdrawn_of(n, meta)
        if wd: meta["retired"] = wd; log("result", n, wd)
        if meta.get("retired"): r.update(status="retired", error=meta["retired"]); return r
        if meta.get("earlier_records"):
            r["earlier_records"] = meta["earlier_records"]
            for k in range(1, len(meta["earlier_records"]) + 1):  # 2026-12-22: a bot that failed, was parked and started again is
                st, _ = frozen_stats(earlier_curve(n, k), today)  # more than one try: its earlier records stay in the luck adjustment
                if st:
                    with lock: dstats[earlier_curve(n, k)] = st
        pk = meta.get("parked")
        if pk and park_exempt(meta, n): meta.pop("parked", None); pk = None  # paid after it was parked
        if pk:  # parked (2026-12-21): no replay until its retest day; then a fresh 45-day backtest decides
            p = prev.get(n) or {}
            if today < dt.date.fromisoformat(pk["retest_on"]):
                out = {k: v for k, v in p.items() if k not in ("seconds", "_retry")} if p.get("status") == "ok" else dict(r, status="ok")
                out.update({k: r[k] for k in ("source", "lookahead_bias", "recursive_ok", "code_sha256", "renamed_from", "long_record", "inside", "scout",
                                              "lookahead_detail", "recursive_detail", "earlier_records") if k in r})
                out["parked"] = pk
                if pk.get("kind") == "backtest": out["days_live"] = 0; out.pop("live", None)
                elif p.get("live"):
                    st, c = frozen_stats(n, today)  # a parked record still counts as tried, flat from the day it stopped
                    with lock:
                        if st: dstats[n] = st
                        if c and n not in hidden: curves.append(c)
                    if n not in hidden: saved_shape(n, out, c)
                log("result", n, "parked", pk.get("on"), "retest", pk.get("retest_on"))
                return out
            bdir = slots.get(); running(n, True); t1 = time.time(); pre = meta.pop("pretest", None); meta.pop("retest_tries", None)
            try:
                if pretest_fresh(pre, today): bt = dict(pre["bt"], asks_for=pre.get("asks"))  # done between the runs (2026-12-23)
                else: bt = backtest(n, today - dt.timedelta(days=BACKTEST_DAYS), market=bool(meta.get("market_orders")), bdir=bdir, warm=meta.get("warmup"))
            finally:
                running(n, False); slots.put(bdir)
            if bt.get("status") == "ok": meta["labelled_on"] = str(today); bt.setdefault("as_of", str(today))
            asks = bt.pop("asks_for", None)
            pt = bt.get("profit_total")
            if bt.get("status") == "ok" and pt is not None and park_new(bt, today, long_of(reg, n), past_lost(reg, n)) is None:  # above the bar: a new forward record from today
                if pk.get("kind") == "record" and p.get("live"):
                    lv = p["live"]
                    meta.setdefault("earlier_records", []).append({"from": meta["added"], "to": pk["on"], "profit_total": lv.get("profit_total"),
                                                                   "trades": lv.get("trades"), "max_drawdown": lv.get("max_drawdown_marked", lv.get("max_drawdown")),
                                                                   "why_stopped": pk.get("why")})
                    if n not in hidden: keep_earlier_curve(n, len(meta["earlier_records"]))
                    drop_ck(n)
                meta["unparked"] = {"on": str(today), "backtest": round(float(pt), 4), "after": pk.get("why")}
                meta["added"] = str(today); meta.pop("parked", None)
                if set_warmup(meta, asks, bt.get("timeframe"), today, "every new record starts with what a live bot has"): meta["warmup"]["before"] = None
                out = dict(r, status="ok", added=str(today), days_live=0, backtest=dict(bt, days=BACKTEST_DAYS, label="backtest"),
                           unparked=meta["unparked"], seconds=round(time.time() - t1))
                if meta.get("earlier_records"): out["earlier_records"] = meta["earlier_records"]
                if meta.get("warmup"): out["warmup"] = meta["warmup"]
                log("result", n, "unparked: backtest", pt)
                return out
            pk = dict(pk, retest_on=str(today + dt.timedelta(days=PARK_RETEST_DAYS)), retested_on=str(today),
                      retest_backtest=(round(float(pt), 4) if pt is not None else None))
            meta["parked"] = pk
            out = {k: v for k, v in p.items() if k not in ("seconds", "_retry")} if p.get("status") == "ok" else dict(r, status=bt.get("status") or "ok")
            out.update(parked=pk, backtest=dict(bt, days=BACKTEST_DAYS, label="backtest"), seconds=round(time.time() - t1))
            if pk.get("kind") == "backtest": out["days_live"] = 0; out.pop("live", None)
            log("result", n, "still parked: backtest", pt)
            return out
        fz = meta.get("frozen")
        if fz and fz.get("kind") == "lookahead" and meta.get("lookahead_bias") is not True:
            meta.pop("frozen", None); fz = None  # a later check cleared it: replayed again from its first day
        p = prev.get(n) or {}
        if fz and p.get("status") == "ok" and p.get("live"):  # frozen: its last record stays, as published (2026-12-20)
            out = {k: v for k, v in p.items() if k not in ("seconds", "_retry")}
            out.update({k: r[k] for k in ("source", "lookahead_bias", "recursive_ok", "code_sha256", "renamed_from", "long_record", "inside", "scout", "lookahead_detail", "recursive_detail") if k in r})
            out["frozen"] = fz
            st, c = frozen_stats(n, today)
            with lock:
                if st: dstats[n] = st
                if c and n not in hidden: curves.append(c)
            if n not in hidden: saved_shape(n, out, c)
            log("result", n, "frozen", fz.get("on"))
            return out
        if fz: meta.pop("frozen", None)  # no published record to keep: run it again
        bdir = slots.get(); running(n, True); t1 = time.time()
        try:
            pr = prev.get(n) or {}
            pre = meta.pop("pretest", None)  # a new bot's 45-day backtest, done between the runs (2026-12-23)
            if not pretest_fresh(pre, today) or pr.get("backtest"): pre = None
            else: meta.update({k: pre[k] for k in ("detail_off", "market_orders") if k in pre})
            det, why_not, budget = detail_plan(meta, pr)
            def run_bt(start, keep=False, wallet=None):
                nonlocal det, why_not
                if det:
                    x = backtest(n, start, market=bool(meta.get("market_orders")), keep=keep, detail=det, bdir=bdir, timeout=budget, wallet=wallet,
                                 warm=meta.get("warmup"))
                    if x.get("status") != "timeout":
                        if x.get("detail_note"): why_not, det = x["detail_note"], None
                        return x
                    meta["detail_off"] = f"minute by minute was too slow for it (stopped after {budget} seconds on {today})"
                    why_not, det = meta["detail_off"], None
                    log("minute by minute too slow:", n, budget, "s")
                return backtest(n, start, market=bool(meta.get("market_orders")), keep=keep, bdir=bdir, wallet=wallet, warm=meta.get("warmup"))
            # Labelled backtest on the last 45 days (never called a track record): refreshed every LABELLED_EVERY days since
            # 2026-12-09 rather than every day; the days in between show the last one, with the date it ran.
            pb = pr.get("backtest") or {}
            lab_on = meta.get("labelled_on")
            if pb.get("status") == "ok" and not lab_on:  # first run with weekly refreshes: spread them over the week
                lab_on = meta["labelled_on"] = str(today - dt.timedelta(days=int(hashlib.sha256(n.encode()).hexdigest()[:6], 16) % LABELLED_EVERY))
            if pb.get("status") == "ok" and lab_on and (today - dt.date.fromisoformat(lab_on)).days < LABELLED_EVERY and not retry:
                bt = {k: v for k, v in pb.items() if k not in ("days", "label")}
                bt.setdefault("as_of", lab_on)
            elif pre:
                bt = dict(pre["bt"], asks_for=pre.get("asks")); meta["labelled_on"] = pre["bt"]["as_of"]
            else:
                bt = run_bt(today - dt.timedelta(days=BACKTEST_DAYS))
                if bt.get("status") == "ok": meta["labelled_on"] = str(today); bt["as_of"] = str(today)
            if bt.get("orders_note") and not meta.get("market_orders"):
                # Remembered, so later runs skip the refused first attempt; its lookahead check was refused the same way
                # and gets its tries back.
                meta["market_orders"] = True; meta["lookahead_tries"] = 0
            asks = bt.pop("asks_for", None)
            lv0 = pr.get("live") or {}
            if days <= 1 and not lv0 and bt.get("status") == "ok":  # a new bot (2026-12-22, see "Warm-up as a live bot has it")
                set_warmup(meta, asks, bt.get("timeframe"), today, "every new bot starts with what a live bot has")
            elif (meta.get("recursive_ok") is True and (meta.get("recursive_detail") or {}).get("declared_startup") == 0 and lv0.get("timeframe") in ("1h", "4h", "1d")
                  and set_warmup(meta, 0, lv0["timeframe"], today, "its file asks for no warm-up candles at all")):
                meta["recursive_ok"] = r["recursive_ok"] = None; meta["recursive_tries"] = 0
            wm = meta.get("warmup")
            if wm:
                if "before" not in wm:  # what the record said with the shorter warm-up stays in the open data
                    wm["before"] = {k: lv0.get(k) for k in ("profit_total", "trades", "max_drawdown")} if lv0.get("status") == "ok" else None
                r["warmup"] = wm if wm["used"] == warm_n(wm, added) else dict(wm, used=warm_n(wm, added))
            r["backtest"] = dict(bt, days=BACKTEST_DAYS, label="backtest")
            r["status"] = bt.get("status")
            # a bot not yet started (its first day or two, never had a record); a running bot that missed a day is not "new"
            if days <= 1 and not pr.get("live") and not meta.get("unparked") and not park_exempt(meta, n):  # the gate (2026-12-21)
                pk = park_new(bt, today, long_of(reg, n), past_lost(reg, n))
                if pk:
                    meta["parked"] = r["parked"] = pk
                    r["days_live"] = 0; r["seconds"] = round(time.time() - t1)
                    log("result", n, "parked before its forward record:", bt.get("profit_total"))
                    return r
            if meta.get("unparked"): r["unparked"] = meta["unparked"]
            if meta.get("resumed"): r["resumed"] = meta["resumed"]  # 2026-12-24: stopped under the old bar, then carried on from its own first day
            # The live, out-of-sample record that grows every day from the day the strategy was added.
            if days >= 1 and bt.get("status") == "ok":
                code_sha = hashes.get(meta.get("file") or "")
                ck = load_ck(n); why_ck = ck_valid(ck, meta, code_sha, det, ftv) if ck else None
                live, used_ck = None, None
                if ck and not why_ck and dt.date.fromisoformat(ck["day"]) < today:
                    seg = run_bt(dt.date.fromisoformat(ck["day"]), keep=True, wallet=ck["balance"])
                    sraw = seg.pop("_raw", None)
                    if seg.get("status") in ("timeout", "killed"):
                        live = seg  # counted like any run that could not finish; the fixed past stays
                    elif seg.get("status") == "ok" and sraw is not None and (seg.get("detail") or None) == (ck.get("detail") or None):
                        try:
                            joined = stitch(ck, sraw, pairs)
                            live = summary_of(joined, seg.get("detail"), bool(seg.get("orders_note")), seg.get("callback_errors") or (), True)
                            for k in ("detail_note", "timeframe_note"):
                                if seg.get(k): live[k] = seg[k]
                            live["fixed_through"] = ck["day"]; used_ck = ck
                        except Exception as e:
                            log("fixed past not joined for", n, repr(e)[:200]); live = None
                    if live is None:
                        drop_ck(n); log("fixed past dropped for", n, "(the replay from it did not give a result); replayed from its first day")
                elif ck and why_ck:
                    drop_ck(n); log("fixed past dropped for", n, why_ck)
                if live is None: live = run_bt(added, keep=True)
                raw = live.pop("_raw", None)
                if raw is not None and meta.get("recursive_ok") is True and live.get("status") == "ok":
                    try:
                        m = flat_point(raw, added, today, after_ms=(used_ck or {}).get("ms"))
                        if m: save_json(_ck_path(n), make_ck(n, raw, m, meta, code_sha, live.get("detail"), ftv))
                    except Exception as e:
                        log("no fixed past saved for", n, repr(e)[:200])
                if raw is not None:
                    live.update(exposure(raw) or {})
                    try: live["shape"] = realism.record_shape(raw.get("trades") or [], raw["backtest_end_ts"])  # 2026-12-22
                    except Exception as e: log("record shape not worked out for", n, repr(e)[:160])
                    if n not in hidden: save_trades(n, raw, "live since " + meta["added"])
                    kept = {}
                    r["realism"] = realism_of(n, raw, meta, costs, ticks, candles, pairs, dstats, today, kept)
                    try:
                        c = curve_of(n, raw, kept.get("adj"), candles, pairs, r.get("code_sha256"), today)
                        if live.get("shape"): live["shape"]["median_day_usd"] = realism.median_day(c)
                        with lock:
                            if n in hidden: sealed_curves[n] = {"daily": c.get("daily"), "last": c.get("last")}
                            else: curves.append(c)
                    except Exception as e: log("curve not worked out for", n, repr(e)[:200])
                    if meta["added"] not in phases:
                        try: ph = realism.month_phases(candles, pairs, int(raw["backtest_start_ts"]), int(raw["backtest_end_ts"]))
                        except Exception: ph = (0, 0)
                        with lock: phases.setdefault(meta["added"], ph)
                r["live"] = dict(live, label="live since " + meta["added"])
                r["detail"] = live.get("detail")
                was = pr.get("live") or {}
                if was.get("status") == "ok" and live.get("status") == "ok" and (was.get("detail") or None) != (live.get("detail") or None):
                    meta["method_changed"] = {"on": str(today), "from": was.get("detail") or "candle by candle", "to": live.get("detail") or "candle by candle"}
                if meta.get("method_changed"): r["method_changed"] = meta["method_changed"]
                if not live.get("detail") and why_not: r["detail_note"] = why_not
            why_fz = freeze_reason(r) if r.get("live") else None
            if why_fz:  # today's record is its last one (2026-12-20)
                meta["frozen"] = r["frozen"] = {"on": str(today), "why": why_fz, "kind": "lookahead" if "lookahead" in why_fz else "graveyard"}
                drop_ck(n)
            elif r.get("live") and not park_exempt(meta, n):  # the gate for running bots (2026-12-21)
                pk = park_running(r["live"], days, today, long_of(reg, n))
                if pk:
                    meta["parked"] = r["parked"] = pk
                    drop_ck(n)
            bad = [x.get("status") for x in (bt, r.get("live") or {}) if x.get("status") in ("timeout", "killed")]
            if bad == ["killed"] * len(bad) and bad and not retry and RUN_WORKERS > 1:
                r["_retry"] = True  # killed while others ran: tried again alone after the others, before it counts
            elif bad: strike(meta, bad[0])
            else: meta["strikes"] = 0
            r["seconds"] = round(time.time() - t1)
        finally:
            running(n, False); slots.put(bdir)
        log("result", n, r.get("status"), (r.get("live") or {}).get("profit_total"), r.get("detail") or "-", f"{r.get('seconds')}s")
        return r

    items = sorted(reg["strategies"].items())
    with ThreadPoolExecutor(max_workers=RUN_WORKERS) as pool:
        results = list(pool.map(one, items))
    for i, r in enumerate(results):  # memory runs short when several big replays run at once: those go again, one at a time
        if r.pop("_retry", False):
            log("again, alone:", r["strategy"]); results[i] = one(items[i], retry=True)
    if not FUT:  # the runner's live paper copies against the replay of the same days (2026-12-09)
        by = {r["strategy"]: r for r in results}
        base_of = lambda n: n[:-len(HL_COPY)] if n.endswith(HL_COPY) else n
        jobs = [(n, day, ev) for n, (day, ev) in live_copies().items() if (by.get(base_of(n)) or {}).get("status") == "ok" and not by[base_of(n)].get("frozen")]
        def copy_gap(job):
            n, day, ev = job; b = base_of(n); r = by[b]
            if day >= today:
                return n, {"since": str(day), "status": "its first full day is not over yet"}
            if n.endswith(HL_COPY):  # its pairs are Hyperliquid's: line them up with the replay's Binance pairs
                ev = [dict(e, pair=binance_pair(e.get("pair"))) for e in ev]
            meta = reg["strategies"][b]; bdir = slots.get()
            try:
                rep = backtest(b, day, market=bool(meta.get("market_orders")), keep=True, detail=r.get("detail"), bdir=bdir, warm=meta.get("warmup"))
                raw = rep.pop("_raw", None)
                if raw is None: return n, {"since": str(day), "status": "the replay of the same days did not run: " + str(rep.get("error"))[:160]}
                start_ms = int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
                return n, dict(realism.compare_live(raw, ev, start_ms, price_at), detail=r.get("detail"))
            except Exception as e:
                return n, {"since": str(day), "status": "not worked out: " + repr(e)[:160]}
            finally:
                slots.put(bdir)
        with ThreadPoolExecutor(max_workers=RUN_WORKERS) as pool:
            for n, v in pool.map(copy_gap, jobs):
                hl = n.endswith(HL_COPY)
                by[base_of(n)]["live_copy_hl" if hl else "live_copy"] = dict(v, venue="hyperliquid" if hl else "binance")
                log("live copy", n, v.get("gap_points"), v.get("status") or "")
    luck = finish_realism(results, dstats, phases)
    if not FUT:  # whether users may copy each bot at a stage (2026-12-20): realism.copy_ready
        for r in results:
            try:
                meta = (reg.get("strategies") or {}).get(r.get("strategy")) or {}
                cs = realism.candidate_since(meta.get("candidate_since"), r, today)  # kept in the registry; cleared if it loses the stage
                if cs: meta["candidate_since"] = r["candidate_since"] = cs
                else: meta.pop("candidate_since", None)
                cr = realism.copy_ready(r, today)
                if cr: r["copy_ready"] = cr
            except Exception as e:
                log("copy check not worked out for", r.get("strategy"), repr(e)[:160])
    try: publish_sealed(reg, results, sealed_curves, today)
    except Exception as e: log("sealed runs not published:", repr(e)[:200])
    results = split_sealed(reg, results)  # from here on, only what may be public
    save_json(os.path.join(PUB, "costs.json"), costs_public(costs, ticks, today))
    try: save_curves(curves, today)
    except Exception as e: log("curves not saved:", repr(e)[:200])
    save_json(REG, reg)
    league = run_league(reg, names, runnable, today) if FUT and league_seasons() else {}
    save_json(REG, reg)
    summary = {"at": dt.datetime.utcnow().isoformat() + "Z", "strategies": len(results), "freqtrade_version": ft_version(),
               "league_bots": sum(len(v["bots"]) for v in league.values()), "sealed_running": len(hidden),
               "ok": sum(r.get("status") == "ok" for r in results), "live_days": max([r.get("days_live", 0) for r in results] or [0]),
               "errors": sum(r.get("status") == "error" for r in results), "retired": sum(r.get("status") == "retired" for r in results),
               "timeouts": sum(r.get("status") in ("timeout", "killed") for r in results),
               "pinned_sources": len(reg.get("pinned_done", [])), "not_admitted": len(reg.get("rejected", {})),
               "lookahead_flagged": sum(r.get("lookahead_bias") is True for r in results),
               "lookahead_checked": sum(r.get("lookahead_bias") is not None for r in results),
               "inside_read": sum(bool((r.get("inside") or {}).get("sentence")) for r in results),
               "warmup_checked": sum(r.get("recursive_ok") is not None for r in results),
               "warmup_flagged": sum(r.get("recursive_ok") is False for r in results),
               "tried": sum(bool(r.get("live")) for r in results),
               "parked": {"bar": PARK_BAR, "floor": PARK_FLOOR, "follows_coins": True, "resumed": sum(bool(r.get("resumed")) for r in results), "before_a_record": sum((r.get("parked") or {}).get("kind") == "backtest" for r in results),
                          "record_below_bar": sum((r.get("parked") or {}).get("kind") == "record" for r in results),
                          "started_again": sum(bool(r.get("unparked")) for r in results),
                          "too_quiet": sum(bool((r.get("parked") or {}).get("quiet")) for r in results), "too_busy": sum(bool((r.get("parked") or {}).get("busy")) for r in results),
                          "by_years": sum(bool((r.get("parked") or {}).get("long")) for r in results), "max_trades": PARK_MAX_TRADES, "min_trades": PARK_MIN_TRADES, "min_trades_slow": PARK_MIN_TRADES_SLOW},
               "candidates": sum(r.get("stage") == "candidate" for r in results),
               "proven_paper": sum(r.get("stage") == "proven_paper" for r in results),
               "cost_model_coins": len(costs), "luck": luck,
               "workers": RUN_WORKERS, "minute_by_minute": engine_counts(results),
               "seconds": round(time.time() - t0), "list_error": list_err, "download_error": dl_err,
               "mode": MODE, "method": ("Leverage board. Two numbers per strategy, never mixed: a labelled backtest on the last 45 days, and the forward paper record from the day it was added here (out of sample; the backtester replayed over new candles each day, no real orders). Binance USDT perpetual futures, 20 pairs, isolated margin, $1,000 paper wallet, 5 open trades, exchange fees and funding fees included, liquidations as the exchange's published margin tiers would trigger them. Shorting is allowed. Each strategy's code is frozen on the day it is added (its SHA-256 is published with its result). Next to the backtester's number each record shows a result after costs (order-book costs on market orders, the trade-through rule on limit orders), a stressed version, holding for the same exposure, 1,000 random-entry twins, a luck adjustment and its stage. Since the engine fixes of December 2026, each forward record is replayed with 1-minute candles inside each of the strategy's own candles wherever the strategy allows it, so a candle that touches both the stop and the target is settled in the order the prices came instead of guessed; strategies on 1-minute candles, grid and DCA bots whose replay takes more than a minute, and any whose minute-by-minute run is too slow are replayed candle by candle, and each record says which. The labelled backtest is refreshed weekly. A record that is up after stressed costs also shows a size limit: the largest paper wallet, up to $100,000, at which it stays up when every order pays the stressed order-book cost of its larger size. The AI league keeps the method its season started with. Since Dec 20, 2026, the trades of a record are fixed up to its last quiet midnight (no position held, nothing opened just after it, nothing closed in the 24 hours before it) and each day's replay starts there with the wallet it had then, so a past number can't move; only bots that passed the warm-up check are cut, because their indicators settle within their warm-up and a later start sees the same signals. A bot that the lookahead check flagged is no longer replayed: its last record stays published, with the day it froze. Since Dec 21, 2026, a new strategy starts its forward record only if its 45-day backtest made more than -15%, and a strategy whose own record is at or below -15% after 30 days stops being replayed; a parked strategy stays listed with its numbers and the reason, and gets a fresh 45-day backtest every 30 days, starting a new record if it clears the bar (paid runs are never parked). Since Dec 25, 2026, that bar follows the market: when a strategy's own coins fell more than 15% over the same days, it passes if it did better than they did, but never below -40%, and records stopped under the fixed bar carry on from their own first day with the missed days filled in. Since Dec 23, 2026, community files get that 45-day backtest between the daily runs: those past the bar start a record, best first, and a file that doesn't run, or that makes exactly the same trades as another, is not admitted. Since Dec 22, 2026, a new bot's record starts with as many candles before its first day as a live Freqtrade bot gets from Binance (498 closed candles, whatever its file asks for), and so does the record of a bot whose indicators had not settled with the candles its file asks for, replayed from the same first day; each such record says what its file asks for, what it was given, and what the record said before. Never ranked together with the spot Strategy Lab." if FUT else "Two numbers per strategy, never mixed: a labelled backtest on the last 45 days, and the forward paper record from the day it was added here (out of sample; the backtester replayed over new candles each day, no real orders). Binance spot candles, 20 pairs, $1,000 paper wallet, 5 open trades, exchange fees included. Spot only: no leverage, no shorting. Each strategy's code is frozen on the day it is added (its SHA-256 is published with its result). Community collections are pinned to one commit, and a file is admitted only if a read of its code shows it imports nothing but the libraries a strategy needs. A strategy that cannot finish three runs in a row is retired. Strategies flagged by Freqtrade's lookahead analysis are marked. A compatibility layer puts back two names newer libraries removed (numpy.NAN and pandas fillna(method=)) so 15 older files can run, and lets Freqtrade find classes written with a space before the bracket; the files themselves are unchanged. The backtester fills at candle prices; next to that number each record shows a result after costs (market orders pay what crossing Binance's order book cost, sampled every 15 minutes; a limit order counts only when the price traded through it), a stressed version in which every fill pays the 90th-percentile cost, holding the coins for the same time in market, how it compares with 1,000 random-entry twins, a luck adjustment for the number of strategies tried, and the stage it has reached. Since the engine fixes of December 2026, each forward record is replayed with 1-minute candles inside each of the strategy's own candles wherever the strategy allows it, so a candle that touches both the stop and the target is settled in the order the prices came instead of guessed; strategies on 1-minute candles, grid and DCA bots whose replay takes more than a minute, and any whose minute-by-minute run is too slow are replayed candle by candle, and each record says which. The labelled backtest is refreshed weekly. A record that is up after stressed costs also shows a size limit: the largest paper wallet, up to $100,000, at which it stays up when every order pays the stressed order-book cost of its larger size. Bots the runner copies live (live paper copies on the same rules, trading as each candle closes) are compared each day with the replay of the same days, and the gap is published. Since Dec 20, 2026, the trades of a record are fixed up to its last quiet midnight (no position held, nothing opened just after it, nothing closed in the 24 hours before it) and each day's replay starts there with the wallet it had then, so a past number can't move; only bots that passed the warm-up check are cut, because their indicators settle within their warm-up and a later start sees the same signals. A bot that fell more than 30% from a peak (the graveyard, which it never leaves) or that the lookahead check flagged is no longer replayed: its last record stays published, with the day it froze. Since Dec 21, 2026, a new strategy starts its forward record only if its 45-day backtest made more than -15%, and a strategy whose own record is at or below -15% after 30 days stops being replayed; a parked strategy stays listed with its numbers and the reason, and gets a fresh 45-day backtest every 30 days, starting a new record if it clears the bar (paid runs are never parked). Since Dec 25, 2026, that bar follows the market: when a strategy's own coins fell more than 15% over the same days, it passes if it did better than they did, but never below -40%, and records stopped under the fixed bar carry on from their own first day with the missed days filled in. Since Dec 23, 2026, community files get that 45-day backtest between the daily runs: those past the bar start a record, best first, and a file that doesn't run, or that makes exactly the same trades as another, is not admitted. Since Dec 22, 2026, a new bot's record starts with as many candles before its first day as a live Freqtrade bot gets from Binance (999 closed candles, whatever its file asks for), and so does the record of a bot whose indicators had not settled with the candles its file asks for, replayed from the same first day; each such record says what its file asks for, what it was given, and what the record said before.")}
    save_json(os.path.join(PUB, "results.json"), {"as_of": str(today), "summary": summary, "results": results, **({"league": league} if league else {})})
    save_json(os.path.join(PUB, "not-admitted.json"), {"as_of": str(today), "about": "Files from the pinned community collections that were read and not admitted, with the reason.", "files": reg.get("rejected", {})})
    save_json(os.path.join(PUB, "status.json"), summary)
    open(os.path.join(UD, ".last_run_v4"), "w").write(str(today))
    open(os.path.join(UD, ".last_run_rev"), "w").write(CODE_REV)
    log("done", json.dumps(summary)[:400])

def code_sig(path):
    try: return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError: return None

def code_changed(path, loaded):
    """True when the file on disk is not the code this process loaded, and is whole enough to compile.
    The server pulls this repo every 10 minutes, but a running lab keeps the code it started with: the fix merged on
    2026-11-11 (#16) never ran because nothing restarted the container. Now the lab restarts itself between runs when
    its own file changes. It does not run at once for that; LAB_CODE_REV is still the way to ask for a run right away."""
    try:
        src = open(path, "rb").read()
        if not loaded or hashlib.sha256(src).hexdigest() == loaded: return False
        compile(src, path, "exec"); return True
    except (OSError, SyntaxError, ValueError):
        return False

if __name__ == "__main__":
    ME = os.path.abspath(__file__)
    # the lab's own files: a change to any of them restarts it between runs (inside.py is imported once and would stay stale)
    LOADED = {p: code_sig(p) for p in (ME, os.path.join(os.path.dirname(ME), "inside.py"), os.path.join(os.path.dirname(ME), "realism.py"))}
    os.makedirs(PUB, exist_ok=True)
    LAST_SAMPLE = [0.0]; TURN = [0]
    sh(["freqtrade", "create-userdir", "--userdir", UD], 120)
    while True:
        if any(code_changed(p, sig) for p, sig in LOADED.items()):
            log("new lab code on disk: restarting to load it")
            os.execv(sys.executable, [sys.executable, "-u", ME])
        last = open(os.path.join(UD, ".last_run_v4")).read().strip() if os.path.exists(os.path.join(UD, ".last_run_v4")) else ""
        rev = open(os.path.join(UD, ".last_run_rev")).read().strip() if os.path.exists(os.path.join(UD, ".last_run_rev")) else ""
        worked = False
        if time.time() - LAST_SAMPLE[0] >= realism.SAMPLE_EVERY:  # Binance's order book for the cost model (2026-12-03)
            LAST_SAMPLE[0] = time.time()
            try: realism.sample_books(json.load(open(CFG))["exchange"]["pair_whitelist"], FUT, COST_DIR)
            except Exception as e: log("order book sample failed:", repr(e)[:200])
        if due(last, rev, dt.datetime.utcnow()):
            try: run_once()
            except Exception as e:
                log("run failed:", repr(e))
                save_json(os.path.join(PUB, "status.json"), {"at": dt.datetime.utcnow().isoformat() + "Z", "run_failed": repr(e)[:600]})
                time.sleep(3600)
        else:
            try: worked = intake_round(next_run_epoch())  # quick checks of new strategies first (2026-12-18)
            except Exception as e: log("intake round failed:", repr(e)[:300])
            turns = [("gate", gate_round)] + ([("lookahead", lookahead_backlog)] if LOOKAHEAD_BETWEEN else [])
            TURN[0] += 1  # new strategies and checks take turns, so neither waits for the other (2026-12-23)
            for what, f in (turns if TURN[0] % 2 else turns[::-1]):
                if worked: break
                try: worked = f(check_deadline())
                except Exception as e: log(what, "between runs failed:", repr(e)[:300])
        if not worked: time.sleep(300)
