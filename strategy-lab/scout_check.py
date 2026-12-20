#!/usr/bin/env python3
"""The scout's check (2026-12-20): run on every file the daily "Strategy scout" session writes, before it is committed to
strategy-lab/scouted/ (spot) or scouted-futures/ (the leverage board). Those files go straight into the Lab without a pull
request (owner's decision, Dec 20), so this is the gate, together with the Lab's own code read when it starts them.

  python3 strategy-lab/scout_check.py [--taken names.txt] [--smoke] scouted/TASFooBar1h.py [...]

For each file it checks:
  - the name: TAS + a CamelCase name, file = class + ".py", exactly one strategy class, not a name already in use
    (every class in this repo's strategy folders, plus the names in --taken: one per line, from the Lab's public results);
  - the Lab's code read (lab.admit): only the libraries a strategy needs, no files, network, eval or getattr;
  - the basics the Lab's rules need: INTERFACE_VERSION 3, a timeframe from 1m 5m 15m 30m 1h 4h 1d, a stoploss (or a custom
    one), minimal_roi, startup_candle_count, no shorting on the spot board, a docstring that names its source, and no quote
    currency written into the code (pair names built from the stake currency, so a copy can run on Hyperliquid's USDC);
  - a read for the common ways a strategy sees the future: shift() by a negative number, centered rolling windows, back-fill,
    and whole-column statistics (max, min, mean, rank ...) taken in signal code, populate_* and helpers (each of those uses
    candles that come later);
  - its card, scouted[-futures]/cards/<Class>.json: id, title, found, source (kind, url, author), rules, assumptions, why,
    timeframe and board, matching the file;
  - with --smoke: a real Freqtrade backtest on made-up candles (harness/gen_data.py, harness/ft_offline.py, no network) to
    prove the file loads and runs. It says how many trades it made; made-up candles say nothing about whether it works.

Exit code 0 only if every file passes. Warnings are printed but don't fail a file.
"""
import ast, datetime as dt, glob, importlib.util, json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEFRAMES = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
NAME_RE = re.compile(r"^TAS[A-Z][A-Za-z0-9]{2,59}$")
KINDS = {"x_post", "repo", "tradingview", "paper", "blog", "forum", "video", "submission", "reply", "own_variant"}
CARD_KEYS = ("id", "title", "found", "source", "rules", "assumptions", "why", "timeframe", "board")
REDUCERS = {"max", "min", "mean", "median", "std", "var", "sum", "quantile", "rank", "idxmax", "idxmin", "cummax", "cummin"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_lab = None


def lab():
    global _lab
    if _lab is None:
        spec = importlib.util.spec_from_file_location("lab", os.path.join(HERE, "lab.py"))
        _lab = importlib.util.module_from_spec(spec); spec.loader.exec_module(_lab)
    return _lab


def repo_classes(skip=None):
    """Every strategy class defined in this repo's strategy folders (except the file being checked)."""
    out = set()
    for d in ("baselines", "baselines-futures", "described", "described-futures", "scouted", "scouted-futures"):
        for f in glob.glob(os.path.join(HERE, d, "*.py")):
            if skip and os.path.abspath(f) == os.path.abspath(skip): continue
            try: tree = ast.parse(open(f, errors="ignore").read())
            except SyntaxError: continue
            out |= {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
    return out


def _const(node):
    try: return ast.literal_eval(node)
    except Exception: return None


CALLBACKS = ("custom_", "confirm_", "adjust_", "order_filled", "check_", "leverage", "bot_", "informative_pairs", "_entry")


def _in_populate(stack):
    """Inside code that builds signals: any function except Freqtrade's per-trade callbacks (which see only the past)."""
    fns = [n for n in stack if isinstance(n, ast.FunctionDef)]
    return bool(fns) and not fns[-1].name.startswith(CALLBACKS)


def lint(tree):
    """(failures, warnings) from reading the code for ways it could see later candles."""
    fails, warns = [], []
    def visit(node, stack):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            a = node.func.attr; line = getattr(node, "lineno", "?")
            if a == "shift":
                v = _const(node.args[0]) if node.args else next((_const(k.value) for k in node.keywords if k.arg == "periods"), None)
                if isinstance(v, (int, float)) and v < 0: fails.append(f"line {line}: shift({v}) reads a later candle")
            if a in ("rolling", "ewm") and any(k.arg == "center" and _const(k.value) is True for k in node.keywords):
                fails.append(f"line {line}: a centered window reads later candles")
            if a in ("bfill", "backfill"): fails.append(f"line {line}: {a}() fills from later candles")
            if a == "fillna" and any(k.arg == "method" and _const(k.value) in ("bfill", "backfill") for k in node.keywords):
                fails.append(f"line {line}: fillna(method=bfill) fills from later candles")
            if a == "interpolate": warns.append(f"line {line}: interpolate() can use later candles; check it")
            if a in REDUCERS and _in_populate(stack):
                recv = node.func.value
                windowed = isinstance(recv, ast.Call) and isinstance(recv.func, ast.Attribute) and recv.func.attr in ("rolling", "expanding", "ewm", "resample", "groupby")
                rowwise = any(k.arg == "axis" and _const(k.value) in (1, "columns") for k in node.keywords)
                on_frame = isinstance(recv, (ast.Subscript, ast.Attribute, ast.Name))
                if not windowed and not rowwise and on_frame and a not in ("cummax", "cummin"):
                    fails.append(f"line {line}: .{a}() over a whole column uses every candle, including later ones")
            if a == "iloc" or a == "iat": pass
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr in ("iloc", "iat") and _in_populate(stack):
            v = _const(node.slice)
            if isinstance(v, int) and v < 0:
                warns.append(f"line {getattr(node, 'lineno', '?')}: .{node.value.attr}[{v}] inside populate_* takes the last candle for every row")
        for ch in ast.iter_child_nodes(node): visit(ch, stack + [node])
    visit(tree, [])
    return fails, warns


def basics(tree, cls, board):
    fails, warns = [], []
    body = cls.body; names = {}
    for n in body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name): names[t.id] = n.value
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None:
            names[n.target.id] = n.value
    funcs = {n.name for n in body if isinstance(n, ast.FunctionDef)}
    if _const(names.get("INTERFACE_VERSION")) != 3: fails.append("INTERFACE_VERSION must be 3")
    tf = _const(names.get("timeframe"))
    if tf not in TIMEFRAMES: fails.append(f"timeframe {tf!r} is not one of {', '.join(sorted(TIMEFRAMES))}")
    sl = _const(names.get("stoploss"))
    if not (isinstance(sl, (int, float)) and -1 <= sl < 0) and "custom_stoploss" not in funcs: fails.append("needs a stoploss between -1 and 0 (or custom_stoploss)")
    if "minimal_roi" not in names: fails.append("needs minimal_roi")
    sc = _const(names.get("startup_candle_count"))
    if not isinstance(sc, int) or sc < 1: fails.append("needs startup_candle_count (the candles its longest indicator needs)")
    if board == "spot" and _const(names.get("can_short")) is True: fails.append("can_short on the spot board (shorts go to scouted-futures/)")
    for f in ("populate_indicators", "populate_entry_trend", "populate_exit_trend"):
        if f not in funcs: fails.append(f"needs {f}")
    doc = ast.get_docstring(cls) or ast.get_docstring(tree) or ""
    if "Source:" not in doc: fails.append('the docstring must have a "Source:" line naming where the strategy comes from')
    if EMAIL_RE.search(doc): fails.append("the docstring has an email address")
    docs = {id(b[0].value) for b in [tree.body] + [n.body for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef))]
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant)}
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
    if any(re.search(r"USDT|/USDC|BUSD", x) for x in strings):
        fails.append("names a quote currency (USDT) in its code: build pair names from self.config['stake_currency'], so the same file "
                     "runs in the Lab (USDT) and in a copy on Hyperliquid (USDC)")
    if _const(names.get("process_only_new_candles")) is False: warns.append("process_only_new_candles = False")
    return fails, warns, tf


def card_check(path, cls_name, tf, board):
    fails = []
    p = os.path.join(os.path.dirname(os.path.abspath(path)), "cards", cls_name + ".json")
    try: c = json.load(open(p))
    except FileNotFoundError: return [f"no card at cards/{cls_name}.json"]
    except Exception as e: return [f"the card does not parse: {e}"]
    for k in CARD_KEYS:
        if k not in c or c[k] in (None, "", []): fails.append(f"the card needs {k}")
    if c.get("id") != cls_name: fails.append("the card's id must be the class name")
    try: dt.date.fromisoformat(str(c.get("found")))
    except Exception: fails.append("the card's found must be YYYY-MM-DD")
    s = c.get("source") or {}
    if not isinstance(s, dict) or s.get("kind") not in KINDS: fails.append(f"source.kind must be one of {', '.join(sorted(KINDS))}")
    elif s.get("kind") not in ("submission", "own_variant") and not str(s.get("url", "")).startswith("https://"):
        fails.append("source.url must be an https link to where the strategy was published")
    if isinstance(s, dict) and not s.get("author"): fails.append("source.author must credit who published it (a handle, a name or the site)")
    if c.get("timeframe") != tf: fails.append("the card's timeframe must match the file")
    if c.get("board") != board: fails.append(f"the card's board must be {board}")
    if not isinstance(c.get("assumptions"), list): fails.append("assumptions must be a list (empty if none)")
    if EMAIL_RE.search(json.dumps(c)): fails.append("the card has an email address")
    return fails


TF_MIN = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}
SMOKE_DAYS = 20
SMOKE_PAIRS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "ARB")


def smoke(path, cls_name, board, cache, tf, startup):
    """A real Freqtrade backtest on made-up candles: SMOKE_DAYS days after the strategy's own warm-up. Returns
    (failure or None, note)."""
    ft_offline = os.path.join(HERE, "harness", "ft_offline.py"); gen = os.path.join(HERE, "harness", "gen_data.py")
    need = SMOKE_DAYS + 5 + -(-int(startup or 0) * TF_MIN.get(tf, 60) // 1440)
    days = max(30, -(-need // 30) * 30)  # made-up candles are cached per length, in steps of 30 days
    data = os.path.join(cache, f"d{days}", "data", "binance")
    if not os.path.exists(os.path.join(data, "BTC_USDT-1m.feather")):
        r = subprocess.run([sys.executable, gen, data, str(days)], capture_output=True, text=True, timeout=1800)
        if r.returncode != 0: return None, "smoke run skipped: made-up candles could not be generated: " + r.stderr[-200:]
    cfg = json.load(open(os.path.join(HERE, "config-futures.json" if board == "futures" else "config.json")))
    pairs = [p + ("/USDT:USDT" if board == "futures" else "/USDT") for p in SMOKE_PAIRS]
    with tempfile.TemporaryDirectory() as t:
        ud = os.path.join(t, "ud"); os.makedirs(os.path.join(ud, "strategies"))
        cfgp = os.path.join(t, "config.json"); json.dump(cfg, open(cfgp, "w"))
        end = dt.datetime.now(dt.timezone.utc).date(); start = end - dt.timedelta(days=SMOKE_DAYS)
        args = [sys.executable, ft_offline, "backtesting", "-c", cfgp, "--userdir", ud, "--datadir", data, "--strategy", cls_name,
                "--strategy-path", os.path.dirname(os.path.abspath(path)), "--timerange", start.strftime("%Y%m%d") + "-",
                "--export", "none", "--cache", "none", "-p", *pairs]
        try: r = subprocess.run(args, capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired: return "the smoke run took over 15 minutes", ""
        out = r.stdout + r.stderr
        if r.returncode != 0:
            err = [l.split(" - ERROR - ", 1)[-1] for l in out.splitlines() if " - ERROR - " in l]
            err = err or [l for l in out.splitlines() if re.search(r"(Error|Exception)\b", l)]
            return "the smoke run failed: " + (err[-1] if err else out[-300:]).strip()[:300], ""
        m = re.search(r"│\s*TOTAL\s*│\s*(\d+)", out) or re.search(r"\|\s*TOTAL\s*\|\s*(\d+)", out)
        return None, f"smoke run ok on made-up candles ({m.group(1) if m else '?'} trades in {SMOKE_DAYS} days on {len(pairs)} coins; says nothing about results)"


def check_file(path, taken, do_smoke, cache):
    fails, warns, notes = [], [], []
    board = "futures" if os.path.basename(os.path.dirname(os.path.abspath(path))).endswith("-futures") else "spot"
    src = open(path, errors="ignore").read()
    why, found = lab().admit(src)
    if why: return [f"the Lab's code read refuses it: {why}"], warns, notes
    if len(found) != 1: return [f"one strategy class per file (found {', '.join(found) or 'none'})"], warns, notes
    name = found[0]
    if os.path.basename(path) != name + ".py": fails.append(f"the file must be named {name}.py")
    if not NAME_RE.match(name): fails.append("the class name must be TAS followed by a CamelCase name (letters and digits)")
    if name in taken or name in repo_classes(skip=path): fails.append(f"{name} is already in use")
    try: compile(src, path, "exec")
    except SyntaxError as e: return fails + [f"does not compile: {e}"], warns, notes
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    f2, w2, tf = basics(tree, cls, board); fails += f2; warns += w2
    f3, w3 = lint(tree); fails += f3; warns += w3
    fails += card_check(path, name, tf, board)
    if do_smoke and not fails:
        startup = next((_const(n.value) for n in cls.body if isinstance(n, ast.Assign)
                        and any(getattr(t_, "id", "") == "startup_candle_count" for t_ in n.targets)), 0)
        f4, note = smoke(path, name, board, cache, tf, startup)
        if f4: fails.append(f4)
        if note: notes.append(note)
    return fails, warns, notes


def main(argv):
    taken, do_smoke, files, i = set(), False, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--taken": taken |= {l.strip() for l in open(argv[i + 1]) if l.strip()}; i += 2; continue
        if a == "--smoke": do_smoke = True; i += 1; continue
        files.append(a); i += 1
    if not files: print(__doc__); return 2
    cache = os.environ.get("SCOUT_CACHE", os.path.join(tempfile.gettempdir(), "scout-check-cache"))
    bad = 0
    for f in files:
        fails, warns, notes = check_file(f, taken, do_smoke, cache)
        print(("FAIL " if fails else "ok   ") + os.path.basename(f))
        for x in fails: print("     fail: " + x)
        for x in warns: print("     warn: " + x)
        for x in notes: print("     note: " + x)
        bad += bool(fails)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
