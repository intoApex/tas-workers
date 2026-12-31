#!/usr/bin/env python3
"""AI contest, round two: US stocks (2026-12-31). Six AI models each wrote one set of trading rules, once, from the same prompt. Each runs
here exactly as it was written, with $2,000 of paper money, for 30 days. Rules, prompt and answers: https://tradingagentstack.com/ai-league/

Prices: Binance's futures on the names in season.json, one file a day (market/futures_daily.py, /market/stocks/days/). They follow the stock
and trade day and night. Funding isn't counted, because a stock account doesn't pay it.

A day, all times UTC:
  - the file of day D is there about ten minutes after D has ended. Each model's decide() gets the prices up to and including D;
  - what it wants is written down with the time, and traded at the opening price of D+2. So every decision is on record before the price
    it trades at exists. One that would come too late (the server was off) is skipped, and the account keeps what it holds;
  - every purchase and sale costs 0.05% of its size. A change under 1% of the account isn't traded. Buying only, no borrowing.
An account that ends a day more than 30% under its highest value is closed there. A file that is not the one that was frozen (SHA-256), or
that breaks the prompt's rules on imports and calls, doesn't run. If decide() fails, the account keeps what it holds that day and the page says so.

The files were written by AI models, so this container has no network, no keys, a read-only disk and little memory, and every call is a
process of its own (one.py). Output: /public/stock-league/<season>.json. Test: python3 tests/test_stock_league.py
"""
import ast, datetime as dt, hashlib, json, math, os, subprocess, sys, time

APP = os.environ.get("LEAGUE_APP", os.path.dirname(os.path.abspath(__file__)))
DAYS = os.environ.get("LEAGUE_DAYS", "/market/days"); PUB = os.environ.get("LEAGUE_PUBLIC", "/public/stock-league")
IMPORTS = set("numpy pandas math statistics datetime collections itertools functools operator re json typing dataclasses __future__".split())
CALLS = set("open eval exec compile __import__ input breakpoint globals locals vars getattr setattr delattr".split())
NAMES = set("__dict__ __globals__ __builtins__ __subclasses__ __code__ __getattribute__ __reduce__ __loader__ __spec__ __class__ __bases__ __mro__ system popen "
            "read_csv read_json read_pickle read_parquet read_html read_sql read_excel to_csv to_json to_pickle to_parquet to_excel to_sql load save savez tofile fromfile loadtxt savetxt genfromtxt memmap ctypeslib".split())
D = dt.date.fromisoformat
plus = lambda d, n: (D(d) + dt.timedelta(days=n)).isoformat()
now_ = lambda: dt.datetime.now(dt.timezone.utc)


def refused(src):
    """Why a file breaks the prompt's rules, or None."""
    try: t = ast.parse(src)
    except SyntaxError as e: return f"it isn't valid Python (line {e.lineno})"
    for n in ast.walk(t):
        if isinstance(n, ast.Import): bad = [a.name for a in n.names if a.name.split(".")[0] not in IMPORTS]
        elif isinstance(n, ast.ImportFrom): bad = [n.module or "."] if n.level or (n.module or "").split(".")[0] not in IMPORTS else []
        elif isinstance(n, ast.Name): bad = [n.id] if n.id in CALLS | NAMES else []
        elif isinstance(n, ast.Attribute): bad = [n.attr] if n.attr in NAMES | {"eval"} else []
        else: bad = []
        if bad: return f"it uses {bad[0]}, which the prompt rules out"
    return None if any(isinstance(n, ast.FunctionDef) and n.name == "decide" for n in t.body) else "it has no function called decide"


def load_days(first, last, folder=None):
    out, d = {}, first
    while d <= last:
        try: out[d] = json.load(open(os.path.join(folder or DAYS, d + ".json")))["perp"]
        except FileNotFoundError: pass
        d = plus(d, 1)
    return out


def ask(season, bot, day, days, holdings, app=None, timeout=90):
    """What one model's rules want after `day`: ({name: share}, None) or (None, why not). They see nothing later than `day`."""
    prices = {}
    for n in season["names"]:
        r = [[d, *days[d][n + "USDT"][:5]] for d in sorted(days) if plus(day, 1 - season["history"]) <= d <= day and n + "USDT" in days[d]]
        if r: prices[n] = r
    q = {"file": os.path.join(app or APP, season["season"], bot["file"]), "day": day, "holdings": holdings, "prices": prices,
         "seed": int(hashlib.sha256(f"{season['season']}:{bot['slug']}:{day}".encode()).hexdigest()[:8], 16)}
    try:
        env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "OPENBLAS_NUM_THREADS": "1", **{k: os.environ[k] for k in ("PYTHONUSERBASE",) if k in os.environ}}   # where the image keeps numpy
        p = subprocess.run([sys.executable, "-B", os.path.join(os.path.dirname(os.path.abspath(__file__)), "one.py")], input=json.dumps(q), capture_output=True,
                           text=True, timeout=timeout, cwd="/tmp", env=env)
        r = json.loads(p.stdout.strip().split("\n")[-1])
    except subprocess.TimeoutExpired: return None, "it took longer than a minute"
    except Exception: return None, "it stopped without an answer"
    if "error" in r: return None, r["error"]
    w = {k: v for k, v in r["want"].items() if k in season["names"] and math.isfinite(v) and v > 0}
    if any(not math.isfinite(v) for v in r["want"].values()): return None, "it returned a number that isn't one"
    s = sum(w.values())
    return {k: round(v / s if s > 1 else v, 6) for k, v in w.items()}, None


def play(season, decided, days, last):
    """One account from its written decisions and the daily files: worked out again each time, always the same."""
    cash, units, price, peak, worst, trades, paid, curve, closed = float(season["start_usd"]), {}, {}, float(season["start_usd"]), 0.0, 0, 0.0, [], None
    end = min(last, plus(season["start"], season["days"] - 1)); d = season["start"]
    while d <= end and not closed:
        day = days.get(d, {}); at = lambda n, k: (day.get(n + "USDT") or [price.get(n)] * 4)[k]
        x = decided.get(plus(d, -2)) or {}
        if x.get("want") is not None:
            total = cash + sum(u * at(n, 0) for n, u in units.items()); move = {}
            for n in sorted(set(units) | set(x["want"])):
                if n + "USDT" not in day: continue                                  # no price that day: it can't be traded
                have, want = units.get(n, 0) * at(n, 0), x["want"].get(n, 0) * total
                if have != want and (want == 0 or abs(want - have) >= season["min_trade"] * total): move[n] = want - have
            sold = -sum(v for v in move.values() if v < 0); bought = sum(v for v in move.values() if v > 0); c = season["cost"]
            fit = min(1.0, max(0.0, (cash + sold * (1 - c)) / (bought * (1 + c)))) if bought else 1.0      # costs come out of the purchases, never out of borrowed money
            for n, v in move.items():
                v = v * fit if v > 0 else v; units[n] = 0.0 if x["want"].get(n, 0) == 0 else units.get(n, 0) + v / at(n, 0)
                cash -= v + abs(v) * c; paid += abs(v) * c; trades += 1
            units = {n: u for n, u in units.items() if u > 1e-12}
        price.update({n[:-4]: v[3] for n, v in day.items() if n[:-4] in season["names"]})
        value = cash + sum(u * price[n] for n, u in units.items()); peak = max(peak, value); worst = min(worst, value / peak - 1); curve.append([d, round(value, 2)])
        if value < peak * (1 - season["retire_drawdown"]): closed = d
        d = plus(d, 1)
    value = curve[-1][1] if curve else float(season["start_usd"])
    return {"value": value, "worst_drop": round(-worst, 4), "trades": trades, "costs": round(paid, 2), "closed": closed, "curve": curve,
            "holds": {n: round(u * price[n] / value, 4) for n, u in units.items()} if value and not closed else {}, "cash": round(cash / value, 4) if value and not closed else 1.0}


def yardstick(season, days, last):
    n, usd, out, u = season["yardstick"] + "USDT", float(season["start_usd"]), [], None
    for d in sorted(days):
        if not season["start"] <= d <= min(last, plus(season["start"], season["days"] - 1)) or n not in days[d]: continue
        if u is None: u = usd * (1 - season["cost"]) / days[d][n][0]
        out.append([d, round(u * days[d][n][3], 2)])
    return {"name": season["yardstick"], "value": out[-1][1] if out else usd, "curve": out}


def step(season, prev, days, now, app=None):
    """The season's file after this run. Asks each model for every day it still has to decide on, never twice, never late."""
    out = {k: season[k] for k in ("season", "title", "start", "days", "start_usd", "cost", "names", "retire_drawdown")}; out["updated"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    if not season.get("start") or not season.get("bots"): return {**out, "state": "waiting", "bots": []}
    last = max(days) if days else plus(season["start"], -3); end = plus(season["start"], season["days"] - 1); old = {b["slug"]: b for b in ((prev or {}).get("bots") or []) if prev.get("start") == season["start"]}
    out.update(end=end, last_day=last, as_of=last, day=max(0, min(season["days"], (D(last) - D(season["start"])).days + 1)), yardstick=yardstick(season, days, last), bots=[])
    out["state"] = "final" if last >= end else "running" if last >= season["start"] else "starts soon"
    for b in season["bots"]:
        r = {k: b.get(k) for k in ("slug", "lab", "model", "model_id", "answered_model", "answered_at", "file", "sha256")}; o = old.get(b["slug"]) or {}
        path = os.path.join(app or APP, season["season"], b["file"]) if b.get("file") else None; src = open(path, "rb").read() if path and os.path.exists(path) else None
        why = b.get("note") or "there was no code in its answer" if src is None else "this is not the file that was frozen" if hashlib.sha256(src).hexdigest() != b["sha256"] else refused(src.decode("utf-8", "replace"))
        dec = dict(o.get("decided") or {}); x = plus(season["start"], -2)
        while not why and x <= min(last, plus(end, -2)):
            if x not in dec and x in days:
                acc = play(season, dec, days, plus(x, 0)) if x >= season["start"] else {"holds": {}, "closed": None}
                if acc["closed"]: break
                if now.strftime("%Y-%m-%dT%H:%M") >= plus(x, 2) + "T00:00": dec[x] = {"at": out["updated"], "want": None, "error": "too late: the trade's price was already there"}
                else:
                    w, err = ask(season, b, x, days, acc["holds"], app); dec[x] = {"at": now_().strftime("%Y-%m-%dT%H:%M:%SZ"), "want": w, "error": err}
            x = plus(x, 1)
        a = play(season, dec, days, last); r.update(a, decided=dec, status="did not run: " + why if why else "closed" if a["closed"] else out["state"], failed_days=sum(v["error"] is not None for v in dec.values()))
        out["bots"].append(r)
    out["bots"].sort(key=lambda r: (r["status"].startswith("did not run"), -r["value"], r["slug"]))
    return out


def once(now=None):
    now = now or now_(); os.makedirs(PUB, exist_ok=True)
    for s in sorted(os.listdir(APP)):
        f = os.path.join(APP, s, "season.json")
        if not os.path.exists(f): continue
        season = json.load(open(f)); path = os.path.join(PUB, s + ".json")
        try: prev = json.load(open(path))
        except Exception: prev = None
        if prev and prev.get("state") == "final" and prev.get("start") == season.get("start"): continue        # a finished contest stays as it ended
        first = plus(season["start"], -2 - season["history"]) if season.get("start") else "2026-06-15"; days = load_days(first, now.date().isoformat())
        r = step(season, prev, days, now)
        with open(path + ".tmp", "w") as g: json.dump(r, g, separators=(",", ":"))
        os.replace(path + ".tmp", path); print(s, r["state"], r.get("last_day"), [(b["slug"], b["value"]) for b in r["bots"]], flush=True)


if __name__ == "__main__":
    while True:
        try: once()
        except Exception as e: print("failed:", type(e).__name__, str(e)[:300], flush=True)
        if "--once" in sys.argv: break
        time.sleep(600)
