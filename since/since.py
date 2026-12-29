#!/usr/bin/env python3
"""Pilot (2026-12-29): each public strategy from the day after its author last changed the file, one calendar year at a time.

Every price after that day is new to the author, so this is years of out-of-sample record instead of weeks. Same code path as
the Strategy Lab (lab.backtest): its 20 coins, $1,000, five trades, fees. Not minute by minute. Three steps:

  since.py dates bots.json OUT           the day each file last changed (git history, no file is run)
  since.py data  DIR                     Binance's public monthly candle files as Freqtrade data
  since.py run   bots.json DATES OUT SHARD SHARDS     inside the Freqtrade image, /app = strategy-lab
"""
import concurrent.futures as cf, csv, datetime as dt, gzip, hashlib, io, json, os, re, subprocess, sys, time, urllib.error, urllib.request, zipfile

COINS = "BTC ETH SOL BNB XRP DOGE ADA AVAX LINK LTC DOT TRX BCH NEAR UNI ATOM ETC FIL APT ARB".split()
SINCE = {"5m": "2021-11", "15m": "2021-11", "30m": "2021-11", "1h": "2021-06", "4h": "2019-01", "1d": "2019-01"}  # warm-up included
BY_YEAR = {int(y): c for y, c in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "coins-by-year.json"))).items()}  # the 20 most traded each December
COINS = sorted(set().union(*map(set, BY_YEAR.values())))
# LUNAUSDT is two coins: the one that died in May 2022 and the new one listed under the same name on May 31. Without this cut
# a trade left open in the dead coin would "recover" from $0.00005 to $9.
CUT = {"LUNA": ("2022-05-13", "2023-02-01")}  # past the year's end: a run reads its first candle of the next year too
LAST = "2026-11"; END = dt.date(2026, 11, 7); FIRST = dt.date(2022, 1, 1)   # the Lab's own records start on November 7
UA = {"User-Agent": "TradingAgentStack-strategy-lab/1.0 (+https://tradingagentstack.com/about/)"}


def get(url, tries=4):
    for i in range(tries):
        try: return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if i == tries - 1: raise
        except Exception:
            if i == tries - 1: raise
        time.sleep(2 * (i + 1))


def dates(bots, out):
    repos = {}
    for b in bots: repos.setdefault((b["repo"], b["commit"]), []).append(b)
    def one(item):
        (repo, commit), bs = item; d = f"/tmp/repos/{repo.replace('/', '__')}"; r = {}
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        try:
            subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", f"https://github.com/{repo}", d], check=True, timeout=400, env=env, capture_output=True)
            for b in bs:
                p = subprocess.run(["git", "-C", d, "log", "-1", "--format=%cI %aI", commit if commit != "main" else "HEAD", "--", b["path"]], capture_output=True, text=True, timeout=300, env=env)
                if p.returncode or not p.stdout.strip():  # the pinned commit may not be on a branch any more
                    subprocess.run(["git", "-C", d, "fetch", "-q", "--filter=blob:none", "origin", commit], capture_output=True, timeout=300, env=env)
                    p = subprocess.run(["git", "-C", d, "log", "-1", "--format=%cI %aI", commit, "--", b["path"]], capture_output=True, text=True, timeout=300, env=env)
                if p.stdout.strip(): r[b["id"]] = max(x[:10] for x in p.stdout.split())
        except Exception as e: print("no history:", repo, repr(e)[:120], flush=True)
        subprocess.run(["rm", "-rf", d]); return r
    os.makedirs("/tmp/repos", exist_ok=True); res = {}
    with cf.ThreadPoolExecutor(12) as pool:
        for r in pool.map(one, repos.items()): res.update(r)
    json.dump(res, open(out, "w")); print(len(res), "of", len(bots), "files dated")


def data(folder):
    import pandas as pd
    d = os.path.join(folder, "data", "binance"); os.makedirs(d, exist_ok=True)
    def months(a, b):
        y, m = map(int, a.split("-"))
        while f"{y}-{m:02d}" <= b: yield f"{y}-{m:02d}"; y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    def one(job):
        coin, tf, mo = job
        raw = get(f"https://data.binance.vision/data/spot/monthly/klines/{coin}USDT/{tf}/{coin}USDT-{tf}-{mo}.zip")
        if raw is None: return job, []
        z = zipfile.ZipFile(io.BytesIO(raw)); rows = []
        for k in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))):
            if not k[0].isdigit(): continue
            t = int(k[0]); t = t // 1000 if t > 10 ** 14 else t   # microseconds since 2025
            rows.append((t, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
        return job, rows
    with cf.ThreadPoolExecutor(32) as pool:
        for tf, first in SINCE.items():
            got = {}
            for (c, _, mo), rows in pool.map(one, [(c, tf, mo) for c in COINS for mo in months(first, LAST)]): got.setdefault(c, []).extend(rows)
            for c, rows in got.items():
                f = pd.DataFrame(sorted(set(rows)), columns=["date", "open", "high", "low", "close", "volume"])
                f["date"] = pd.to_datetime(f["date"], unit="ms", utc=True).astype("datetime64[ms, UTC]")
                if c in CUT: f = f[(f["date"] < CUT[c][0]) | (f["date"] >= CUT[c][1])].reset_index(drop=True)
                if not len(f): print("no", tf, "candles for", c, flush=True); continue
                f.to_feather(os.path.join(d, f"{c}_USDT-{tf}.feather"), compression="lz4")
            print(tf, sum(map(len, got.values())), "candles", flush=True)


def minutes(folder):
    """The 1-minute candles, one coin at a time (52 million rows)."""
    import numpy as np, pandas as pd
    d = os.path.join(folder, "data", "binance"); os.makedirs(d, exist_ok=True)
    mos = [f"{y}-{m:02d}" for y in range(2021, 2027) for m in range(1, 13) if "2021-11" <= f"{y}-{m:02d}" <= LAST]
    def one(j):
        raw = get(f"https://data.binance.vision/data/spot/monthly/klines/{j[0]}USDT/1m/{j[0]}USDT-1m-{j[1]}.zip")
        if raw is None: return None
        f = pd.read_csv(io.BytesIO(raw), compression="zip", header=None, usecols=range(6), names=["date", "open", "high", "low", "close", "volume"], low_memory=False)
        f = f[pd.to_numeric(f["date"], errors="coerce").notna()].astype({"date": "int64", **{c: "float64" for c in ("open", "high", "low", "close", "volume")}})
        f["date"] = np.where(f["date"] > 10 ** 14, f["date"] // 1000, f["date"]); return f
    with cf.ThreadPoolExecutor(8) as pool:
        for c in COINS:
            use = {f"{y}-{m:02d}" for y in BY_YEAR if c in BY_YEAR[y] for m in range(1, 13)} | {f"{y - 1}-{m}" for y in BY_YEAR if c in BY_YEAR[y] for m in (11, 12)}
            f = pd.concat([x for x in pool.map(one, [(c, m) for m in mos if m in use]) if x is not None]).drop_duplicates("date").sort_values("date").reset_index(drop=True)
            f["date"] = pd.to_datetime(f["date"], unit="ms", utc=True).astype("datetime64[ms, UTC]")
            if c in CUT: f = f[(f["date"] < CUT[c][0]) | (f["date"] >= CUT[c][1])].reset_index(drop=True)
            f.to_feather(os.path.join(d, f"{c}_USDT-1m.feather"), compression="lz4"); print(c, len(f), flush=True)


def config(year):
    """The Lab's config, with prices and the coin list read from Binance's public data host (api.binance.com refuses US servers)."""
    import ccxt
    fm = ccxt.binance().describe()["options"].get("fetchMarkets")
    c = json.load(open("/app/config.json")); c["exchange"]["pair_whitelist"] = [x + "/USDT" for x in BY_YEAR[year]]; c["pairlists"] = [{"method": "StaticPairList", "allow_inactive": True}]  # delisted coins too
    c["exchange"]["ccxt_config"] = {"options": {"fetchMarkets": {"types": ["spot"]} if isinstance(fm, dict) else ["spot"], "fetchCurrencies": False, "fetchMargins": False},
                                    "urls": {"api": {"public": "https://data-api.binance.vision/api/v3"}}}
    json.dump(c, open(f"/tmp/config-{year}.json", "w")); return f"/tmp/config-{year}.json"


def run(bots, day, out, shard, shards, fine=False):
    sys.path.insert(0, "/app"); import lab
    work = [b for i, b in enumerate(b for b in bots if b["id"] in day) if i % shards == shard]
    zips = {}; res = {}; t0 = time.time(); workers = 2  # four at once ran out of memory (2026-12-29)
    os.makedirs("/freqtrade/user_data/backtest_results", exist_ok=True)
    sh0 = lab.sh  # when memory runs out the system should stop the backtest, never this program with everybody's results
    lab.sh = lambda cmd, *a, **k: sh0(["sh", "-c", 'echo 1000 > /proc/self/oom_score_adj; exec "$@"', "x"] + list(cmd), *a, **k)
    def source(b):
        k = (b["repo"], b["commit"])
        if k not in zips: zips[k] = zipfile.ZipFile(io.BytesIO(get(f"https://codeload.github.com/{b['repo']}/zip/{b['commit'] if b['commit'] != 'main' else 'refs/heads/main'}")))
        z = zips[k]; raw = z.read(z.namelist()[0].split("/")[0] + "/" + b["path"])
        return raw if b["sha256"] in (None, hashlib.sha256(raw).hexdigest()) else None
    import pandas as pd
    for c, (x, z) in CUT.items():
        d = "/freqtrade/user_data/data/binance"
        for n in [n for n in os.listdir(d) if n.startswith(c + "_USDT-")]:
            f = pd.read_feather(f"{d}/{n}"); g = f[(f["date"] < x) | (f["date"] >= z)].reset_index(drop=True)
            if len(g) < len(f): g.to_feather(f"{d}/{n}", compression="lz4")
            print(n, len(f), "->", len(g), "last before the cut", g[g["date"] < x]["date"].max(), flush=True)
    jobs = []
    for b in work:
        try: raw = source(b)
        except Exception as e: res[b["id"]] = {"error": "not fetched: " + repr(e)[:80]}; continue
        if raw is None: res[b["id"]] = {"error": "the file is not the one the Lab froze"}; continue
        f = f"/tmp/s/{b['id']}"; os.makedirs(f, exist_ok=True); open(f"{f}/{b['name']}.py", "wb").write(raw)
        start = max(FIRST, dt.date.fromisoformat(day[b["id"]]) + dt.timedelta(days=1)); res[b["id"]] = {"since": str(start), "sha256": hashlib.sha256(raw).hexdigest(), "years": {}}
        for y in range(start.year, END.year + 1):
            a, e = max(start, dt.date(y, 1, 1)), min(END, dt.date(y + 1, 1, 1))
            if (e - a).days >= 30: jobs.append((b, y, a, e))
    zips.clear()
    def one(j):
        b, y, a, e = j; t = time.time(); bd = f"/tmp/bt/{b['id']}-{y}"
        if y == "peek":
            v, d = lab.la_run(b["name"], a, e, [c + "/USDT" for c in COINS], out_csv=f"/tmp/la-{b['id']}.csv", spath=f"/tmp/s/{b['id']}", min_trades=5, timeout=3000)
            return j, {"status": "ok", "peeks": v, "row": d, "secs": round(time.time() - t)}
        r = lab.backtest(b["name"], a, end=e, bdir=bd, spath=f"/tmp/s/{b['id']}", timeout=3600 if fine else 700, keep=True, warm=b.get("warm"), detail="1m" if fine else None)
        s = r.pop("_raw", None) or {}
        r["t"] = [[x["pair"].split("/")[0], x["open_timestamp"], x["close_timestamp"], round(x["profit_ratio"], 5), round(x["profit_abs"], 3)] for x in s.get("trades") or []]
        r["secs"] = round(time.time() - t); subprocess.run(["rm", "-rf", bd]); return j, r
    print(len(work), "bots,", len(jobs), "years,", workers, "at once", flush=True); bad = 0; slowest = 0; log = open(out + ".parts", "w")
    i = -1
    for year in sorted({j[1] for j in jobs}):  # one year at a time: each has its own 20 coins
        lab.CFG = config(year); part = [j for j in jobs if j[1] == year]; pool = cf.ThreadPoolExecutor(workers)
        if time.time() - t0 > 5 * 3600: print("out of time before", year, flush=True); continue
        for (b, y, a, e), r in pool.map(one, part):
            i += 1; log.write(json.dumps([b["id"], y, {"from": str(a), "to": str(e), **r}]) + "\n"); log.flush(); slowest = max(slowest, r["secs"]); bad += r.get("status") != "ok"; r = None
            if i % 20 == 0: print(f"{i + 1} of {len(jobs)}, {bad} did not run, {time.time() - t0:.0f} s", flush=True)
    log.close()
    with gzip.open(out, "wt") as f:  # one line for what each file is, then one line a year
        f.write(json.dumps(res) + "\n")
        with open(out + ".parts") as g:
            for line in g: f.write(line)
    os.remove(out + ".parts")
    print("done:", len(jobs), "years,", bad, "did not run,", f"{time.time() - t0:.0f} s; slowest {slowest} s")


if __name__ == "__main__":
    a = sys.argv
    if a[1] == "dates": dates(json.load(open(a[2])), a[3])
    elif a[1] == "data": data(a[2])
    elif a[1] == "minutes": minutes(a[2])
    else: run(json.load(open(a[2])), json.load(open(a[3])), a[4], int(a[5]), int(a[6]), len(a) > 7 and a[7] == "fine")
