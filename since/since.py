#!/usr/bin/env python3
"""The long record: each public strategy from the day after its author last changed the file, one calendar year at a time.

Every price after that day is new to the author, so this is years of out-of-sample record instead of weeks. Same code path as
the Strategy Lab (lab.backtest): its 20 coins (or, with SINCE_COINS=then, the 20 most traded when each year began), $1,000, five trades, fees. See README.md. Four steps:

  since.py dates bots.json OUT           the day each file last changed (git history, no file is run)
  since.py data  DIR                     Binance's public monthly candle files as Freqtrade data
  since.py minutes DIR                   the 1-minute candles, for the strict pass
  since.py run   bots.json DATES OUT SHARD SHARDS [fine]     inside the Freqtrade image, /app = strategy-lab; fine = minute
                                         by minute, plus Freqtrade's lookahead check on 90 days of 2024

With LAB_MODE=futures (2027-01-02) the same for the leverage board: Binance's USDT perpetuals, shorts and leverage as each file asks for them, isolated margin,
and what longs and shorts paid each other. `data` then also reads mark prices and funding, and writes down how finely each coin was traded
(futures-markets.json): Freqtrade wants to know the contracts, the exchange's own list isn't there for servers in the US, and a backtest places no order.
"""
import concurrent.futures as cf, csv, datetime as dt, gzip, hashlib, http.server, io, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.request, zipfile

LAB = "BTC ETH SOL BNB XRP DOGE ADA AVAX LINK LTC DOT TRX BCH NEAR UNI ATOM ETC FIL APT ARB".split()   # the Lab's 20 coins, every year
FUT = os.environ.get("LAB_MODE") == "futures"    # the leverage board
FILES = "https://data.binance.vision/data/" + ("futures/um" if FUT else "spot") + "/monthly/"
THEN = os.environ.get("SINCE_COINS") == "then"   # or each year on the 20 coins that were the most traded the December before (coins.py)
BY_YEAR = {int(y): c for y, c in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "coins-by-year-futures.json" if FUT else "coins-by-year.json"))).items()} if THEN else {y: LAB for y in range(2022, 2027)}
COINS = sorted(set().union(*map(set, BY_YEAR.values()))) if THEN else LAB
# LUNAUSDT is two coins: the one that died in May 2022 and the new one listed under the same name on May 31. Without this cut a
# trade left open in the dead coin is closed at the new one's price and "makes" 147 times its money. It runs past the year's
# end because a run also reads the first candle of the next year.
CUT = {"LUNA": ("2022-05-13", "2023-02-01")}
SINCE = {"5m": "2021-11", "15m": "2021-11", "30m": "2021-11", "1h": "2021-06", "4h": "2019-01", "1d": "2019-01"}  # warm-up included
LAST = "2026-11"; END = dt.date(2026, 11, 7); FIRST = dt.date(2022, 1, 1)   # the Lab's own records start on November 7
UA = {"User-Agent": "TradingAgentStack-strategy-lab/1.0 (+https://tradingagentstack.com/about/)"}


def pair(c): return f"{c}/USDT:USDT" if FUT else f"{c}/USDT"
def file(c, tf, kind="futures"): return os.path.join("futures", f"{c}_USDT_USDT-{tf}-{kind}.feather") if FUT else f"{c}_USDT-{tf}.feather"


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
    d = os.path.join(folder, "data", "binance"); os.makedirs(os.path.join(d, "futures") if FUT else d, exist_ok=True)
    def months(a, b):
        y, m = map(int, a.split("-"))
        while f"{y}-{m:02d}" <= b: yield f"{y}-{m:02d}"; y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    def one(job):
        coin, tf, mo = job
        raw = get(f"{FILES}klines/{coin}USDT/{tf}/{coin}USDT-{tf}-{mo}.zip")
        if raw is None: return job, []
        z = zipfile.ZipFile(io.BytesIO(raw)); rows = []
        for k in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))):
            if not k[0].isdigit(): continue
            t = int(k[0]); t = t // 1000 if t > 10 ** 14 else t   # microseconds since 2025
            rows.append((t, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
            if FUT and tf == "1h": u = fine.setdefault(coin, [0, 0]); u[0] = max(u[0], *(digits(x) for x in k[1:5])); u[1] = max(u[1], digits(k[5]))
        return job, rows
    fine = {}; digits = lambda x: len(x.rstrip("0").partition(".")[2]) if "." in x else 0
    with cf.ThreadPoolExecutor(32) as pool:
        for tf, first in SINCE.items():
            got = {}
            for (c, _, mo), rows in pool.map(one, [(c, tf, mo) for c in COINS for mo in months(first, LAST)]): got.setdefault(c, []).extend(rows)
            for c, rows in got.items():
                f = pd.DataFrame(sorted(set(rows)), columns=["date", "open", "high", "low", "close", "volume"])
                f["date"] = pd.to_datetime(f["date"], unit="ms", utc=True).astype("datetime64[ms, UTC]")
                if c in CUT: f = f[(f["date"] < CUT[c][0]) | (f["date"] >= CUT[c][1])].reset_index(drop=True)
                if not len(f): continue
                f.to_feather(os.path.join(d, file(c, tf)), compression="lz4")
            print(tf, sum(map(len, got.values())), "candles", flush=True)
        if FUT: holding(d, pool, months); json.dump(fine, open(os.path.join(folder, "futures-markets.json"), "w"))


def holding(d, pool, months):
    """What it costs to hold: the mark price of every hour, and the rates longs paid to shorts, in Freqtrade's own two files."""
    import pandas as pd
    def one(job):
        c, what, mo = job; raw = get(f"{FILES}{what}/{c}USDT/" + (f"1h/{c}USDT-1h-{mo}.zip" if what == "markPriceKlines" else f"{c}USDT-fundingRate-{mo}.zip"))
        if raw is None: return job, []
        z = zipfile.ZipFile(io.BytesIO(raw)); R = [k for k in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))) if k[0].isdigit()]
        return job, [(int(k[0]) // 3_600_000 * 3_600_000, *([float(x) for x in k[1:5]] if what == "markPriceKlines" else [float(k[2]), 0.0, 0.0, 0.0]), 0.0) for k in R]
    for what, kind in (("markPriceKlines", "mark"), ("fundingRate", "funding_rate")):
        got = {}
        for (c, _, mo), rows in pool.map(one, [(c, what, mo) for c in COINS for mo in months("2021-11", LAST)]): got.setdefault(c, []).extend(rows)
        for c, rows in got.items():
            f = pd.DataFrame(sorted(set(rows)), columns=["date", "open", "high", "low", "close", "volume"]).drop_duplicates("date"); f["date"] = pd.to_datetime(f["date"], unit="ms", utc=True).astype("datetime64[ms, UTC]")
            if len(f): f.to_feather(os.path.join(d, file(c, "1h", kind)), compression="lz4")
        print(kind, {c: len(r) for c, r in got.items() if not r} or "for every coin", sum(map(len, got.values())), "hours", flush=True)


def contracts(folder):
    """The list of contracts a backtest asks the exchange for, from how finely each coin was traded in the candles."""
    M = json.load(open(os.path.join(folder, "futures-markets.json"))); step = lambda n: f"{10 ** -n:.{n}f}"
    return {"timezone": "UTC", "serverTime": int(time.time() * 1000), "rateLimits": [], "exchangeFilters": [], "assets": [], "symbols": [
        {"symbol": c + "USDT", "pair": c + "USDT", "contractType": "PERPETUAL", "deliveryDate": 4133404800000, "onboardDate": 1569398400000, "status": "TRADING", "maintMarginPercent": "2.5000", "requiredMarginPercent": "5.0000",
         "baseAsset": c, "quoteAsset": "USDT", "marginAsset": "USDT", "pricePrecision": p, "quantityPrecision": q, "baseAssetPrecision": 8, "quotePrecision": 8, "underlyingType": "COIN", "underlyingSubType": [], "triggerProtect": "0.0500", "liquidationFee": "0.0125", "marketTakeBound": "0.05",
         "filters": [{"filterType": "PRICE_FILTER", "tickSize": step(p), "minPrice": step(p), "maxPrice": "10000000"}, {"filterType": "LOT_SIZE", "stepSize": step(q), "minQty": step(q), "maxQty": "1000000000"}, {"filterType": "MARKET_LOT_SIZE", "stepSize": step(q), "minQty": step(q), "maxQty": "1000000000"},
                     {"filterType": "MIN_NOTIONAL", "notional": "5"}], "orderTypes": ["LIMIT", "MARKET", "STOP", "STOP_MARKET"], "timeInForce": ["GTC", "IOC", "FOK", "GTX"]} for c, (p, q) in sorted(M.items())]}


def serve(folder, port=8099):
    """That list, for the Freqtrade runs in this container only."""
    blob = json.dumps(contracts(folder)).encode()
    class Answer(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self): b = blob if "exchangeInfo" in self.path else b"{}"; self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", port), Answer).serve_forever, daemon=True).start()


LIKE = {"MATIC": "POL", "LUNA": "LUNA2"}   # left the exchange: the coin that took over stands in for its leverage tiers


def tiers(path=None):
    """Freqtrade refuses a whole run when one coin has no leverage tiers, and its own list only knows the coins of today."""
    if not path: import freqtrade.exchange as x; path = os.path.join(os.path.dirname(x.__file__), "binance_leverage_tiers.json")
    t = json.load(open(path)); new = [c for c in COINS if pair(c) not in t]
    for c in new: t[pair(c)] = [dict(r, symbol=pair(c)) for r in t[pair(LIKE.get(c, "POL"))]]
    if new: json.dump(t, open(path, "w"))
    return new


def minutes(folder):
    """The 1-minute candles, one coin at a time (52 million rows)."""
    import numpy as np, pandas as pd
    d = os.path.join(folder, "data", "binance"); os.makedirs(os.path.join(d, "futures") if FUT else d, exist_ok=True)
    mos = [f"{y}-{m:02d}" for y in range(2021, 2027) for m in range(1, 13) if "2021-11" <= f"{y}-{m:02d}" <= LAST]
    def one(j):
        raw = get(f"{FILES}klines/{j[0]}USDT/1m/{j[0]}USDT-1m-{j[1]}.zip")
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
            f.to_feather(os.path.join(d, file(c, "1m")), compression="lz4"); print(c, len(f), flush=True)


def config(year):
    """The Lab's config, with prices and the coin list read from Binance's public data host (api.binance.com refuses US servers)."""
    import ccxt
    fm = ccxt.binance().describe()["options"].get("fetchMarkets")
    c = json.load(open("/app/config-futures.json" if FUT else "/app/config.json"))
    if THEN: c["exchange"]["pair_whitelist"] = [pair(x) for x in BY_YEAR[year]]; c["pairlists"] = [{"method": "StaticPairList", "allow_inactive": True}]  # delisted coins too
    c["exchange"]["ccxt_config"] = {"options": {"fetchMarkets": {"types": ["spot"]} if isinstance(fm, dict) else ["spot"], "fetchCurrencies": False, "fetchMargins": False},
                                    "urls": {"api": {"public": "https://data-api.binance.vision/api/v3"}}}
    if FUT: c["exchange"]["ccxt_config"] = {"options": {"fetchMarkets": {"types": ["linear"]} if isinstance(fm, dict) else ["linear"], "fetchCurrencies": False, "fetchMargins": False}, "urls": {"api": {"fapiPublic": "http://127.0.0.1:8099/fapi/v1"}}}
    json.dump(c, open(f"/tmp/config-{year}.json", "w")); return f"/tmp/config-{year}.json"


def run(bots, day, out, shard, shards, fine=False):
    sys.path.insert(0, "/app"); import lab
    if FUT: serve(lab.UD); print("leverage tiers from a similar coin for", tiers(), flush=True)
    for x in ("backtest_results", "data", "hyperopts", "hyperopt_results", "logs", "notebooks", "plot", "strategies", "freqaimodels"):  # Freqtrade makes them itself, and two runs that do it at once fail
        os.makedirs(os.path.join(lab.UD, x), exist_ok=True)
    work = [b for i, b in enumerate(b for b in bots if b["id"] in day) if i % shards == shard]
    zips = {}; res = {}; t0 = time.time(); workers = 2 if fine else os.cpu_count() or 2
    def source(b):
        k = (b["repo"], b["commit"])
        if k not in zips: zips[k] = zipfile.ZipFile(io.BytesIO(get(f"https://codeload.github.com/{b['repo']}/zip/{b['commit'] if b['commit'] != 'main' else 'refs/heads/main'}")))
        z = zips[k]; raw = z.read(z.namelist()[0].split("/")[0] + "/" + b["path"])
        return raw if b["sha256"] in (None, hashlib.sha256(raw).hexdigest()) else None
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
        if fine and not THEN:  # does it read candles that had not closed yet? 90 days of a year with plenty of trades, all coins
            a = max(start, dt.date(2024, 1, 1)); jobs.append((b, "peek", a, a + dt.timedelta(days=90)))
    zips.clear()
    def one(j):
        b, y, a, e = j; t = time.time(); bd = f"/tmp/bt/{b['id']}-{y}"
        if y == "peek":
            v, d = lab.la_run(b["name"], a, e, [pair(c) for c in COINS], out_csv=f"/tmp/la-{b['id']}.csv", spath=f"/tmp/s/{b['id']}", min_trades=5, timeout=3000)
            return j, {"status": "ok", "peeks": v, "row": d, "secs": round(time.time() - t)}
        r = lab.backtest(b["name"], a, end=e, bdir=bd, spath=f"/tmp/s/{b['id']}", timeout=3600 if fine else 700, keep=True, warm=b.get("warm"), detail="1m" if fine else None)
        s = r.pop("_raw", None) or {}
        r["t"] = [[x["pair"].split("/")[0], x["open_timestamp"], x["close_timestamp"], round(x["profit_ratio"], 5), round(x["profit_abs"], 3)] + ([round(x.get("leverage") or 1, 2), int(bool(x.get("is_short"))), round(x.get("funding_fees") or 0, 4), x.get("exit_reason") == "liquidation"] if FUT else []) for x in s.get("trades") or []]
        r["secs"] = round(time.time() - t); subprocess.run(["rm", "-rf", bd]); return j, r
    print(len(work), "bots,", len(jobs), "years,", workers, "at once", flush=True); bad = 0
    i = -1
    for year in sorted({j[2].year for j in jobs}):  # one year at a time: each can have its own coins
        lab.CFG = config(year); part = [j for j in jobs if j[2].year == year]; pool = cf.ThreadPoolExecutor(workers)
        for (b, y, a, e), r in pool.map(one, part):
            i += 1; res[b["id"]]["years"][y] = {"from": str(a), "to": str(e), **r}; bad += r.get("status") != "ok"
            if i % 20 == 0: print(f"{i + 1} of {len(jobs)}, {bad} did not run, {time.time() - t0:.0f} s", flush=True)
    with gzip.open(out, "wt") as f: json.dump(res, f)
    print("done:", len(jobs), "years,", bad, "did not run,", f"{time.time() - t0:.0f} s;", "slowest", max([r["secs"] for x in res.values() for r in x.get("years", {}).values()] or [0]), "s")


if __name__ == "__main__":
    a = sys.argv
    if a[1] == "dates": dates(json.load(open(a[2])), a[3])
    elif a[1] == "data": data(a[2])
    elif a[1] == "minutes": minutes(a[2])
    else: run(json.load(open(a[2])), json.load(open(a[3])), a[4], int(a[5]), int(a[6]), len(a) > 7 and a[7] == "fine")
