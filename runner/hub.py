"""TAS runner, part 1: the signal hub. Paper money, no keys.

The Strategy Lab replays each bot once a day. The runner needs each offered bot's trades as they happen, so the hub runs
a live dry-run copy of every strategy in runner/strategies.json, each in its own Freqtrade process, on the lab's own
frozen file (checked against the SHA-256 the lab recorded when it first saw the file) and the lab's own config. Every
fill is posted by Freqtrade's webhook to a small collector in this same process, kept on disk, and published read-only at
https://workers.tradingagentstack.com/runner/signals.json (status in runner/status.json).

Part 2, the executor that copies these signals into users' own exchange accounts, is NOT here and never runs on this
server: it needs keys. runner/DESIGN.md says how it will work and the rules it must follow.

Since 2026-12-09 (engine fixes) the hub also measures the lab itself: it copies every bot that has reached a stage
(proven on paper, then candidate), then the best records that are up after stressed costs with both checks passed, up to
RUNNER_MAX copies, plus any named in strategies.json. A new copy starts at the next 00:00 UTC (started.json), so the lab's
replay of the same days starts as empty as the copy did; the lab publishes the gap between the two every day. Each copy
touches a heartbeat file every loop; a copy whose heartbeat is older than STALE_HOURS when it is planned again starts over.
When the lab's results change which bots qualify, the hub exits and Docker starts it again with the new list.

Since 2026-12-20 (engine fix 2, owner: "live paper copies on Hyperliquid for every Candidate") every bot at a stage also
gets a second copy on Hyperliquid, the venue Pro users will copy on first: the same frozen file, dry run, on Hyperliquid's
USDC perpetuals at 1x (a spot bot's long is a 1x long perpetual there), so its prices, fees and hourly funding are the ones a
user would get. Its folder and name end in "__hl" (RUNNER_HL_MAX copies). The lab compares it with its replay every day
(live_copy_hl), and a bot can only be copied by users after 14 days of the two agreeing (copy_ready). A file that writes
Binance's USDT pairs into its code, or needs more history than Hyperliquid serves, can't run there and is listed as refused.

Run: python3 hub.py (inside the freqtrade image; compose.yaml service runner-signals, always on since 2026-12-09).
Tests, no Freqtrade and no network: python3 tests/test_runner_hub.py
"""
import datetime as dt, hashlib, http.server, json, os, re, shutil, subprocess, threading, time

APP = os.path.dirname(os.path.abspath(__file__))
LAB = os.environ.get("RUNNER_LAB_DIR", "/lab")                   # the lab's user_data, read-only: strategies/*.py, registry.json
LAB_PUB = os.environ.get("RUNNER_LAB_PUBLIC", "/labpub")         # the lab's published results.json, read-only
LAB_CFG = os.environ.get("RUNNER_LAB_CONFIG", "/labcfg")         # tas-workers strategy-lab/: config.json and market-orders.json
UD = os.environ.get("RUNNER_DATA_DIR", "/freqtrade/user_data")   # the hub's own folder: one sub-folder per strategy
PUB = os.environ.get("RUNNER_PUBLIC_DIR", "/public/runner")
PORT = int(os.environ.get("RUNNER_PORT", "8090"))
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")              # a Python class name; nothing else reaches a path or a URL
RECENT = 50                                                       # events per strategy in the public file
MAX_COPIES = int(os.environ.get("RUNNER_MAX", "4"))               # each copy is a Freqtrade process of about 250 MB (4 since 2026-12-12)
HL_MAX = int(os.environ.get("RUNNER_HL_MAX", "2"))               # copies on Hyperliquid, for bots at a stage (2026-12-20)
HL_SUFFIX = "__hl"                                                # a Hyperliquid copy's name: the bot's name plus this
HL_STARTUP_MAX = 4500                                             # Hyperliquid serves about 5,000 candles of history per request
STALE_HOURS = 1                                                   # a copy idle longer than this starts over, at the next midnight
STAGE_ORDER = {"proven_paper": 0, "candidate": 1}
KEYS = ("pair", "trade_id", "direction", "open_rate", "close_rate", "amount", "stake_amount", "open_date", "close_date",
        "profit_ratio", "exit_reason", "enter_tag", "order_type")


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def log(*a):
    print(dt.datetime.utcnow().strftime("%H:%M:%S"), *a, flush=True)


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


# ---------- which strategies, and how each one runs ----------

def named():
    """Names from strategies.json, valid class names only, in file order, no repeats."""
    cfg = load_json(os.path.join(APP, "strategies.json"), {}) or {}
    out = []
    for s in cfg.get("strategies", []):
        n = s.get("name") if isinstance(s, dict) else s
        if isinstance(n, str) and NAME.match(n) and n not in out:
            out.append(n)
    return out


def auto_picks(results, limit=MAX_COPIES):
    """The lab's bots worth copying live, best first: every bot at a stage (proven on paper, then candidate), then records
    that are up after stressed costs with a clean lookahead check and a clean warm-up check, by that result. Pure."""
    rows = []
    for r in (results or {}).get("results", []):
        n = r.get("strategy")
        if not isinstance(n, str) or not NAME.match(n) or r.get("status") != "ok":
            continue
        st = ((r.get("realism") or {}).get("after_costs") or {}).get("profit_total_stressed")
        tier = STAGE_ORDER.get(r.get("stage"))
        if tier is None and st is not None and st > 0 and r.get("lookahead_bias") is False and r.get("recursive_ok") is True:
            tier = 2
        if tier is not None:
            rows.append((tier, -(st if st is not None else -1e9), n))
    return [n for _, _, n in sorted(rows)][:limit]


def offered(results=None, limit=MAX_COPIES):
    """What the hub copies: the automatic picks, then the names in strategies.json while there is room."""
    out = auto_picks(results, limit)
    for n in named():
        if n not in out and len(out) < limit:
            out.append(n)
    return out


def hl_picks(results, limit=HL_MAX):
    """Bots that get a copy on Hyperliquid: every bot at a stage (proven on paper, then candidate), best first. Pure."""
    rows = []
    for r in (results or {}).get("results", []):
        n = r.get("strategy")
        if isinstance(n, str) and NAME.match(n) and len(n) + len(HL_SUFFIX) <= 80 and r.get("status") == "ok" and r.get("stage") in STAGE_ORDER:
            st = ((r.get("realism") or {}).get("after_costs") or {}).get("profit_total_stressed")
            rows.append((STAGE_ORDER[r["stage"]], -(st if st is not None else -1e9), n))
    return [n for _, _, n in sorted(rows)][:limit]


def offered_all(results=None):
    """Every copy the hub runs: the Binance copies (offered), then the Hyperliquid copies of bots at a stage."""
    return offered(results) + [n + HL_SUFFIX for n in hl_picks(results)]


# Setting names from before Freqtrade 2022.4. Spot still takes them with a warning; for perpetuals Freqtrade stops at the first one.
# ClucHAnix_hhll's Hyperliquid copy did that 688 times between 2026-12-24 and 2026-12-28, every ten minutes, and never ran.
OLD_SETTINGS = {"use_sell_signal", "sell_profit_only", "sell_profit_offset", "ignore_roi_if_buy_signal"}
QUICK_EXIT = 180        # seconds: a copy that stops sooner than this never got going
QUICK_EXITS_MAX = 5     # this many in a row and it is tried once a day from then on; status.json says so


def next_try(quick, restarts, t):
    """When a stopped copy starts again: later each time, up to 10 minutes; a day later once it keeps failing at the start."""
    return t + (86400 if quick >= QUICK_EXITS_MAX else min(600, 30 * 2 ** min(restarts, 5)))


def hl_refusal(src):
    """Why a strategy file can't run as written on Hyperliquid, or None. Reads it, never runs it."""
    import ast
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return "its file does not parse"
    docs = {id(b[0].value) for b in [tree.body] + [n.body for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and re.search(r"USDT|BUSD", n.value):
            return "it writes Binance's USDT pairs into its code, and Hyperliquid trades in USDC"
        old = next((t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []) if getattr(t, "id", None) in OLD_SETTINGS), None)
        if old:
            return f"it uses {old}, an old setting name that Freqtrade refuses for perpetuals"
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "startup_candle_count" for t in n.targets):
            v = n.value.value if isinstance(n.value, ast.Constant) else None
            if isinstance(v, int) and v > HL_STARTUP_MAX:
                return f"it needs {v} candles of history, more than Hyperliquid serves"
    return None


def to_hyperliquid(c):
    """The lab's config moved to Hyperliquid: the same coins as USDC perpetuals, isolated margin, at the strategy's own
    leverage (1x for a spot bot: no leverage() method). Same $1,000 paper wallet, 5 open trades and order rules."""
    coins = [p.split("/")[0] for p in c["exchange"]["pair_whitelist"]]
    c["exchange"] = {"name": "hyperliquid", "key": "", "secret": "", "pair_whitelist": [f"{b}/USDC:USDC" for b in coins], "pair_blacklist": []}
    c["stake_currency"] = "USDC"
    c["trading_mode"] = "futures"
    c["margin_mode"] = "isolated"
    return c


def next_midnight(t):
    """The next 00:00 UTC after Unix time t, in Unix seconds."""
    d = dt.datetime.fromtimestamp(t, dt.timezone.utc)
    return (d.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(days=1)).timestamp()


def copy_state(d, t):
    """("run", started) if the copy in folder d has started and is fresh; ("wait", when) if it starts at the next midnight
    (new, or idle for more than STALE_HOURS: its old folder is kept under another name, and it starts over)."""
    st = load_json(os.path.join(d, "started.json"))
    if st and st.get("started"):
        try:
            beat = os.path.getmtime(os.path.join(d, "heartbeat"))
        except OSError:
            beat = 0
        if t - beat <= STALE_HOURS * 3600:
            return "run", st["started"]
        old = d.rstrip("/") + "-until-" + dt.datetime.fromtimestamp(beat or t, dt.timezone.utc).strftime("%Y%m%d%H%M")
        os.replace(d, old)
        os.makedirs(os.path.join(d, "strategies"), exist_ok=True)
    return "wait", next_midnight(t)


def plan(name, registry, results):
    """How to run one strategy, or (None, why) if it can't be run as the lab ran it. Pure: reads only what it is given."""
    if name.endswith(HL_SUFFIX):
        p, why = plan(name[:-len(HL_SUFFIX)], registry, results)
        return (dict(p, name=name, cls=p["name"], venue="hyperliquid"), None) if p else (None, why)
    meta = (registry.get("strategies") or {}).get(name)
    if not meta or not meta.get("file"):
        return None, "not in the lab's registry"
    fname = meta["file"]
    if os.path.basename(fname) != fname or not fname.endswith(".py"):
        return None, "unexpected file name in the registry"
    sha = (registry.get("sha256") or {}).get(fname)
    if not sha:
        return None, "the lab recorded no SHA-256 for its file"
    r = next((x for x in (results or {}).get("results", []) if x.get("strategy") == name), {})
    if r.get("status") != "ok":
        return None, "the lab doesn't run it today"
    both = (r.get("backtest") or {}, r.get("live") or {})
    tf = next((b.get("timeframe") for b in both if b.get("timeframe_note") and b.get("timeframe")), None)
    market = bool(meta.get("market_orders")) or any(b.get("orders_note") for b in both)
    return {"name": name, "file": fname, "sha256": sha, "timeframe": tf, "market": market}, None


def config_for(p, base, market_cfg):
    """The lab's config, plus this strategy's own settings, plus the webhook to our collector. Always dry run, never a key."""
    c = json.loads(json.dumps(base))
    if p["market"]:
        for k, v in (market_cfg or {}).items():
            c[k] = {**c.get(k, {}), **v}
    if p["timeframe"]:
        c["timeframe"] = p["timeframe"]
    if p.get("venue") == "hyperliquid":
        c = to_hyperliquid(c)
    c["dry_run"] = True
    c["exchange"]["key"] = ""
    c["exchange"]["secret"] = ""
    # 2026-12-12: no websocket candle streams. Every copy was being killed by the out-of-memory killer (status.json on Dec 12:
    # 37 to 90 restarts each since Dec 10, exit -9, with "Exception in continuously_async_watch_ohlcv" in the logs before it).
    # REST polling is enough for 5-minute and 1-hour candles and keeps each copy's memory flat.
    c["exchange"]["enable_ws"] = False
    c["bot_name"] = f"tas-runner-{p['name']}"
    c["webhook"] = {"enabled": True, "url": f"http://127.0.0.1:{PORT}/event/{p['name']}", "format": "json",
                    "retries": 3, "retry_delay": 1, "timeout": 5,
                    "entry_fill": {"event": "entry_fill", **{k: "{" + k + "}" for k in ("pair", "trade_id", "direction", "open_rate", "amount",
                                                                                        "stake_amount", "open_date", "enter_tag", "order_type")}},
                    "exit_fill": {"event": "exit_fill", **{k: "{" + k + "}" for k in ("pair", "trade_id", "direction", "open_rate", "close_rate",
                                                                                      "amount", "stake_amount", "open_date", "close_date",
                                                                                      "profit_ratio", "exit_reason", "order_type")}}}
    return c


def prepare(p, base, market_cfg, lab=LAB, ud=UD):
    """Copy the lab's frozen file in (refusing it if its hash has changed) and write the config. Returns the folder or raises."""
    src = os.path.join(lab, "strategies", p["file"])
    with open(src, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != p["sha256"]:
        raise RuntimeError(f"{p['file']} has changed since the lab first saw it ({got[:12]} != {p['sha256'][:12]})")
    if p.get("venue") == "hyperliquid":
        with open(src, encoding="utf-8", errors="ignore") as f:
            why = hl_refusal(f.read())
        if why:
            raise RuntimeError("not on Hyperliquid: " + why)
    d = os.path.join(ud, p["name"])
    os.makedirs(os.path.join(d, "strategies"), exist_ok=True)
    shutil.copyfile(src, os.path.join(d, "strategies", p["file"]))
    save_json(os.path.join(d, "config.json"), config_for(p, base, market_cfg))
    return d


# ---------- the collector: fills in, state out ----------

class Book:
    """Every fill per strategy, kept as one JSON line each, and the state rebuilt from them."""

    def __init__(self, ud, names):
        self.ud, self.names, self.lock = ud, set(names), threading.Lock()
        self.open, self.recent, self.total, self.last = {}, {}, {}, {}
        for n in self.names:
            self.open[n], self.recent[n], self.total[n] = {}, [], 0
            for line in self._lines(n):
                try:
                    self._apply(n, json.loads(line))
                except Exception:
                    continue

    def _lines(self, n):
        try:
            with open(os.path.join(self.ud, n, "events.jsonl")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def _apply(self, n, ev):
        tid = str(ev.get("trade_id"))
        if ev["event"] == "entry_fill":
            self.open[n][tid] = {k: ev.get(k) for k in ("pair", "trade_id", "direction", "open_rate", "amount", "stake_amount", "open_date")}
        elif ev["event"] == "exit_fill":
            self.open[n].pop(tid, None)
        self.recent[n] = (self.recent[n] + [ev])[-RECENT:]
        self.total[n] += 1
        self.last[n] = ev.get("received")

    def add(self, n, payload):
        """Validate one webhook payload and record it. Returns (ok, why)."""
        if n not in self.names:
            return False, "unknown strategy"
        if not isinstance(payload, dict) or payload.get("event") not in ("entry_fill", "exit_fill"):
            return False, "not a fill"
        ev = {"event": payload["event"], "received": now()}
        for k in KEYS:
            v = payload.get(k)
            if v is None or v == "" or v == "None":
                continue
            v = str(v)[:64]
            if k in ("open_rate", "close_rate", "amount", "stake_amount", "profit_ratio"):
                try:
                    v = float(v)
                except ValueError:
                    continue
            ev[k] = v
        if "pair" not in ev or "trade_id" not in ev:
            return False, "missing pair or trade_id"
        with self.lock:
            os.makedirs(os.path.join(self.ud, n), exist_ok=True)
            with open(os.path.join(self.ud, n, "events.jsonl"), "a") as f:
                f.write(json.dumps(ev) + "\n")
            self._apply(n, ev)
        return True, "ok"

    def public(self, status=None):
        with self.lock:
            return {"as_of": now(),
                    "about": "TradingAgentStack runner: live paper copies of Strategy Lab bots, every fill as it happens. Paper money: no real "
                             "order is placed. Same 20 coins, rules and $1,000 paper wallet as the lab. A copy named <bot>__hl runs on "
                             "Hyperliquid's USDC perpetuals at the bot's own leverage (1x for spot bots), with Hyperliquid's prices, fees and "
                             "funding; the others on Binance spot prices, like the lab. Not financial advice.",
                    "strategies": {n: {"venue": "hyperliquid" if n.endswith(HL_SUFFIX) else "binance", "open": sorted(self.open[n].values(), key=lambda x: str(x.get("open_date"))),
                                       "recent": list(reversed(self.recent[n])), "fills": self.total[n], "last_fill": self.last.get(n),
                                       **({"process": status[n]} if status and n in status else {})}
                                   for n in sorted(self.names)}}


def make_handler(book, on_change):
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            m = re.fullmatch(r"/event/([A-Za-z_][A-Za-z0-9_]{0,79})", self.path)
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(min(n, 20000)) if n else b""
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                payload = None
            ok, why = book.add(m.group(1), payload) if m else (False, "bad path")
            self.send_response(200 if ok else 400)
            self.end_headers()
            self.wfile.write(why.encode())
            if ok:
                on_change()

        def log_message(self, *a):  # quiet: one line per fill is logged by the hub instead
            pass
    return H


# ---------- the supervisor ----------

def run_env():
    """The lab's environment for a strategy: its compatibility layer (strategy-lab/compat, numpy.NAN and fillna(method=) put
    back for older files) on the path, as the lab runs every backtest, so a copy runs the file as the lab ran it."""
    env = dict(os.environ)
    compat = os.path.join(LAB_CFG, "compat")
    if os.path.isfile(os.path.join(compat, "sitecustomize.py")):
        env["PYTHONPATH"] = compat + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).replace(microsecond=0).isoformat()


def touch(path):
    with open(path, "a"):
        os.utime(path, None)


def proc_rss_mb(pid, proc="/proc"):
    """Resident memory of one copy (the freqtrade process and its direct children), in MB, or None if it can't be read.
    2026-12-12: after #48 the 4 copies were still killed for memory every 1 to 2 hours, and nothing showed how big each was."""
    def rss(p):
        try:
            for line in open(os.path.join(proc, str(p), "status")):
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
        except (OSError, ValueError, IndexError):
            return None
        return None
    own = rss(pid)
    if own is None:
        return None
    kids = 0.0
    try:
        for t in os.listdir(os.path.join(proc, str(pid), "task")):
            for c in open(os.path.join(proc, str(pid), "task", t, "children")).read().split():
                kids += rss(c) or 0
    except OSError:
        pass
    return round(own + kids)


def container_memory(cg="/sys/fs/cgroup"):
    """The runner container's memory (cgroup v2): in use now, the cap, the highest since start and how many times the
    kernel's out-of-memory killer has fired, so status.json shows whether the cap or a copy is the problem."""
    def read(name):
        try:
            return open(os.path.join(cg, name)).read().strip()
        except OSError:
            return None
    out = {}
    for key, name in (("used_mb", "memory.current"), ("limit_mb", "memory.max"), ("peak_mb", "memory.peak")):
        v = read(name)
        if v and v.isdigit():
            out[key] = round(int(v) / 1048576)
    ev = read("memory.events") or ""
    for line in ev.splitlines():
        k, _, v = line.partition(" ")
        if k == "oom_kill" and v.isdigit():
            out["oom_kills"] = int(v)
    return out


_EXIT_SIG = {-9: "killed (SIGKILL: often the server running out of memory)", -15: "stopped (SIGTERM)", 1: "exited with an error", 2: "refused its arguments or config"}
_EXIT_LINE = re.compile(r"ERROR|CRITICAL|Traceback|Exception|OperationalException|MemoryError|Killed")


def exit_note(d, code, now_iso=None):
    """Why a copy stopped, for status.json (2026-12-10: copies restarted 1 to 5 times a day and nothing on the public page said
    why). The exit code in words, and the last few error lines of its freqtrade.log; no paths, keys or config."""
    lines = []
    try:
        with open(os.path.join(d, "freqtrade.log"), "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 200_000))
            tail = fh.read().decode("utf-8", "replace").splitlines()
        lines = [ln.strip()[:240] for ln in tail if _EXIT_LINE.search(ln)][-3:]
    except OSError:
        pass
    home = os.path.expanduser("~")
    lines = [ln.replace(d, "<copy>").replace(home, "~") for ln in lines]
    return {"at": now_iso or now(), "code": code, "meaning": _EXIT_SIG.get(code, "exited"), "log": lines}


def main():
    results = load_json(os.path.join(LAB_PUB, "results.json"), {}) or {}
    names = offered_all(results)
    registry = load_json(os.path.join(LAB, "registry.json"), {}) or {}
    base = load_json(os.path.join(LAB_CFG, "config.json"))
    market_cfg = load_json(os.path.join(LAB_CFG, "market-orders.json"), {})
    if not base:
        raise SystemExit("the lab's config.json is missing")
    runs, refused, waits, classes = {}, {}, {}, {}
    t0 = time.time()
    for n in names:
        p, why = plan(n, registry, results)
        if not p:
            refused[n] = why
            continue
        d = os.path.join(UD, n)
        kind, when = copy_state(d, t0) if os.path.isdir(d) else ("wait", next_midnight(t0))
        try:
            runs[n] = prepare(p, base, market_cfg)
            classes[n] = p.get("cls", n)
        except Exception as e:
            refused[n] = str(e)[:200]
            continue
        if kind == "wait":
            waits[n] = when
    book = Book(UD, list(runs))
    procs, state = {}, {n: {"restarts": 0, "next_start": 0.0, "since": None, "last_exit": None, "started": 0.0, "quick": 0} for n in runs}

    def status():
        out = {}
        for n in runs:  # called from the collector's threads too, while the loop below may replace a process: read once, with get
            p = procs.get(n)
            w = waits.get(n)
            alive = p is not None and p.poll() is None
            out[n] = {"running": alive, "since": state[n]["since"], "restarts": state[n]["restarts"],
                      **({"memory_mb": proc_rss_mb(p.pid)} if alive else {}),
                      **({"last_exit": state[n]["last_exit"]} if state[n]["last_exit"] else {}),
                      **({"does_not_start": f"it stopped within {QUICK_EXIT} seconds {state[n]['quick']} times in a row; tried once a day"} if state[n]["quick"] >= QUICK_EXITS_MAX else {}),
                      **({"starts_at": iso(w)} if w else {"record_since": (load_json(os.path.join(runs[n], "started.json"), {}) or {}).get("started")})}
        return out

    def publish():
        save_json(os.path.join(PUB, "signals.json"), book.public(status()))

    def write_status():
        save_json(os.path.join(PUB, "status.json"), {"as_of": now(), "offered": names, "running": status(), "memory": container_memory(), "refused": refused,
                                                      "picked_by": "the lab's stages, then records up after stressed costs with both checks passed "
                                                                   f"(up to {MAX_COPIES}), then runner/strategies.json; and on Hyperliquid "
                                                                   f"(<bot>__hl), every bot at a stage (up to {HL_MAX})",
                                                      "note": "Paper money only. The hub holds no exchange keys. A new copy starts at 00:00 UTC."})

    def stop_all():
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
        for p in procs.values():
            try:
                p.wait(timeout=30)
            except Exception:
                p.kill()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(book, publish))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("collector on", PORT, "| copies:", ", ".join(runs) or "-", "| waiting for 00:00 UTC:", ", ".join(waits) or "-", "| refused:", refused or "-")
    publish()
    checked = time.time()
    code_at = os.path.getmtime(os.path.abspath(__file__))
    while True:
        t = time.time()
        for n, d in runs.items():
            if n in waits:
                if t < waits[n]:
                    continue
                save_json(os.path.join(d, "started.json"), {"started": iso(waits[n]),
                                                            "about": "This live paper copy's record starts here; the lab replays the same days from this midnight."})
                waits.pop(n)
                log(n, "starts its live record")
            touch(os.path.join(d, "heartbeat"))
            p = procs.get(n)
            if p and p.poll() is None:
                continue
            if p is not None:  # it stopped: wait longer each time, up to 10 minutes
                state[n]["restarts"] += 1
                state[n]["quick"] = state[n]["quick"] + 1 if t - state[n]["started"] < QUICK_EXIT else 0
                state[n]["next_start"] = next_try(state[n]["quick"], state[n]["restarts"], t)
                state[n]["last_exit"] = exit_note(d, p.returncode)
                log(n, "exited with", p.returncode, "| restart", state[n]["restarts"], "|", " / ".join(state[n]["last_exit"]["log"]) or "-")
                procs.pop(n)
            if t >= state[n]["next_start"]:
                procs[n] = subprocess.Popen(["freqtrade", "trade", "--config", os.path.join(d, "config.json"), "--userdir", d,
                                             "--strategy-path", os.path.join(d, "strategies"), "--strategy", classes[n],
                                             "--db-url", f"sqlite:///{d}/paper.sqlite", "--logfile", os.path.join(d, "freqtrade.log")],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=run_env())
                state[n]["since"] = now()
                state[n]["started"] = t
        write_status()
        if t - checked >= 600:  # the lab's results move once a day: when its picks change, start again with the new list
            checked = t
            # 2026-12-14: signals.json was written only at start (before the copies run) and on a fill, so after a quiet
            # restart it showed every copy as not running with a two-day-old as_of. Refresh it every 10 minutes too.
            publish()
            want = offered_all(load_json(os.path.join(LAB_PUB, "results.json"), {}) or {})
            if want != names:
                log("the lab's picks changed:", names, "->", want, "| restarting")
                stop_all()
                raise SystemExit(0)  # compose restarts the service (restart: unless-stopped)
            if os.path.getmtime(os.path.abspath(__file__)) > code_at:  # deploy.sh does not restart a service whose code changed
                log("new hub code on disk: restarting")
                stop_all()
                raise SystemExit(0)
        time.sleep(15)


if __name__ == "__main__":
    main()
