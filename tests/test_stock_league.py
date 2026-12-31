#!/usr/bin/env python3
"""The AI contest on US stocks (stock-league/run.py). Run: python3 tests/test_stock_league.py   No network, made-up prices.

What this protects: a model's rules never see a price later than the day they decide on; every decision is written down before the price it
trades at exists; nobody borrows; costs are paid; a frozen file that changed doesn't run; and the container has no network."""
import datetime as dt, hashlib, importlib.util, json, os, shutil, sys, tempfile
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sp = importlib.util.spec_from_file_location("sl", os.path.join(REPO, "stock-league", "run.py")); sl = importlib.util.module_from_spec(sp); sp.loader.exec_module(sl)
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra != "" and not cond else "")); ok = ok and bool(cond)

T = tempfile.mkdtemp(); app = os.path.join(T, "app"); os.makedirs(os.path.join(app, "us-stocks")); sl.DAYS = os.path.join(T, "days"); os.makedirs(sl.DAYS); sl.APP, sl.PUB = app, os.path.join(T, "pub")
P0 = sl.D("2026-11-01")
def price(n, i): return {"SPY": 100 + i, "NVDA": 50 * 1.02 ** i, "TSLA": 200 * (.97 ** i)}[n]          # up one a day, up 2%, down 3%
def write(i):
    d = (P0 + dt.timedelta(days=i)).isoformat(); json.dump({"day": d, "perp": {n + "USDT": [price(n, i), price(n, i) * 1.01, price(n, i) * .99, price(n, i + 1), 1e7] for n in ("SPY", "NVDA", "TSLA")}, "funding": {}}, open(os.path.join(sl.DAYS, d + ".json"), "w")); return d
RULES = {
 "half": "def decide(prices, holdings, day):\n    return {'SPY': 0.5}\n",
 "all": "import numpy as np\ndef decide(prices, holdings, day):\n    print('noise'); return {'NVDA': 2.0, 'SPY': 2.0, 'GME': 1.0}\n",
 "falling": "def decide(prices, holdings, day):\n    return {'TSLA': 1.0}\n",
 "peek": "def decide(prices, holdings, day):\n    last = max(p.index[-1].date() for p in prices.values())\n    return {'SPY': 1.0 if last == day else 0.0, 'NVDA': 0.0}\n",
 "junk": "def decide(prices, holdings, day):\n    return 1 / 0\n",
 "nan": "def decide(prices, holdings, day):\n    return {'SPY': float('nan')}\n",
 "net": "import socket\ndef decide(prices, holdings, day):\n    return {}\n",
 "dice": "import numpy as np\ndef decide(prices, holdings, day):\n    return {'SPY': float(np.random.rand())}\n",
 "moody": "def decide(prices, holdings, day):\n    return {} if holdings.get('NVDA', 0) > 0.5 else {'NVDA': 1.0}\n"}
season = json.load(open(os.path.join(REPO, "stock-league", "us-stocks", "season.json"))); check("the season waits for its answers", season["start"] is None and season["bots"] == [] and len(season["names"]) == 30 == len(set(season["names"])) and season["yardstick"] in season["names"])
bots = []
for k, src in RULES.items():
    open(os.path.join(app, "us-stocks", k + ".py"), "w").write(src); bots.append({"slug": k, "lab": k, "model": k, "file": k + ".py", "sha256": hashlib.sha256(src.encode()).hexdigest()})
bots += [{**bots[0], "slug": "changed", "sha256": "0" * 64}, {"slug": "nocode", "lab": "x", "model": "x", "file": None, "sha256": None}]
season.update(names=["SPY", "NVDA", "TSLA"], start="2026-11-20", days=12, bots=bots); json.dump(season, open(os.path.join(app, "us-stocks", "season.json"), "w"))
for i in range(17): write(i)                                            # to November 17
def at(i, h=0, m=30): return dt.datetime.combine(P0 + dt.timedelta(days=i), dt.time(h, m), dt.timezone.utc)
sl.now_ = lambda: NOW
out = lambda: json.load(open(os.path.join(sl.PUB, "us-stocks.json"))); by = lambda: {b["slug"]: b for b in out()["bots"]}
NOW = at(17); sl.once(NOW); check("before its first decision day nothing is asked", all(not b["decided"] for b in out()["bots"]) and out()["state"] == "starts soon")
write(17); NOW = at(18); sl.once(NOW); b = by()
check("the first decision is made two days before the start, on prices up to that day", list(b["half"]["decided"]) == ["2026-11-18"] and b["half"]["decided"]["2026-11-18"]["want"] == {"SPY": .5} and b["peek"]["decided"]["2026-11-18"]["want"] == {"SPY": 1.0})
check("it is written down before the price it trades at exists", all(v["at"] < "2026-11-20T00:00" for x in b.values() for v in x["decided"].values()))
check("shares over the whole account are scaled down, unknown names dropped", b["all"]["decided"]["2026-11-18"]["want"] == {"NVDA": .5, "SPY": .5}, b["all"]["decided"])
check("a crash and a number that isn't one are said, not hidden", "ZeroDivisionError" in b["junk"]["decided"]["2026-11-18"]["error"] and "isn't one" in b["nan"]["decided"]["2026-11-18"]["error"])
check("a file with a forbidden import, a changed file and an answer without code don't run", all(b[k]["status"].startswith("did not run") and not b[k]["decided"] for k in ("net", "changed", "nocode")) and "socket" in b["net"]["status"] and "frozen" in b["changed"]["status"])
first = json.dumps(b["dice"]["decided"])
for i in range(18, 33): write(i); NOW = at(i + 1); sl.once(NOW)
b, o = by(), out()
check("a decision is never asked twice", json.dumps({"2026-11-18": b["dice"]["decided"]["2026-11-18"]}) == first)
usd = 1000 * (1 - 0) ; u = 1000 / price("SPY", 19); v = 2000 - 1000 - 1000 * .0005 + u * price("SPY", 20)
check("the first day by hand: half in SPY at the opening price, 0.05% costs", b["half"]["curve"][0] == ["2026-11-20", round(v, 2)], (b["half"]["curve"][0], v))
check("the contest ends after its days and says so", o["state"] == "final" and o["day"] == 12 and len(b["half"]["curve"]) == 12 and o["end"] == "2026-12-01" and max(b["half"]["decided"]) == "2026-11-29")
check("nobody borrows: cash never under zero", all(x["cash"] >= -1e-6 for x in b.values()))
check("an account over 30% under its highest value is closed there", b["falling"]["status"] == "closed" and b["falling"]["value"] < 1400 and b["falling"]["curve"][-1][0] == b["falling"]["closed"] and b["falling"]["holds"] == {})
check("a model whose rules crash keeps its cash", b["junk"]["value"] == 2000 and b["junk"]["failed_days"] == 12)
check("rules can read what the account holds", len({json.dumps(v["want"]) for v in b["moody"]["decided"].values()}) == 2)
check("the yardstick is SPY bought on the first day", abs(o["yardstick"]["value"] - 2000 * (1 - .0005) / price("SPY", 19) * price("SPY", 31)) < .02)
check("the ranking is by value, the ones that didn't run last", [x["value"] for x in o["bots"][:-3]] == sorted((x["value"] for x in o["bots"][:-3]), reverse=True) and all(x["status"].startswith("did not run") for x in o["bots"][-3:]))
again = out(); NOW = at(40); sl.once(NOW); check("a finished contest stays as it ended", out() == again)
# a server that was off: the decision comes too late and is skipped
shutil.rmtree(sl.PUB); NOW = at(20, 9); sl.DAYS = os.path.join(T, "d2"); os.makedirs(sl.DAYS); [write(i) for i in range(20)]; sl.once(NOW); b = by()
check("a late decision is skipped, not made up", b["half"]["decided"]["2026-11-18"]["want"] is None and "too late" in b["half"]["decided"]["2026-11-18"]["error"] and b["half"]["decided"]["2026-11-20"]["want"] == {"SPY": .5} if "2026-11-20" in b["half"]["decided"] else b["half"]["decided"]["2026-11-18"]["want"] is None, b["half"]["decided"])
for src, why in (("import os\ndef decide(a,b,c): return {}", "os"), ("def decide(a,b,c): return open('/etc/passwd')", "open"), ("import pandas as pd\ndef decide(a,b,c): return pd.read_csv('x')", "read_csv"), ("def decide(a,b,c): return ().__class__.__bases__", "__"), ("x = 1", "no function"), ("def decide(:", "valid Python")):
    check(f"refused: {why}", why in (sl.refused(src) or ""), sl.refused(src))
check("ordinary code passes", sl.refused("import numpy as np, pandas as pd\nfrom math import sqrt\nclass A:\n    pass\ndef decide(prices, holdings, day):\n    return {k: 1 / len(prices) for k in prices}") is None)
import yaml
s = yaml.safe_load(open(os.path.join(REPO, "compose.yaml")))["services"]["stock-league"]
check("the container: no network, read-only disk and mounts, no keys", s["network_mode"] == "none" and s["read_only"] is True and all(v.endswith(":ro") or v.endswith("/public/stock-league") for v in s["volumes"]) and "no-new-privileges:true" in s["security_opt"] and not any("KEY" in k or "TOKEN" in k for k in s.get("environment", {})))
shutil.rmtree(T); sys.exit(0 if ok else 1)
