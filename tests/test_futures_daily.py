#!/usr/bin/env python3
"""One file a day with every Binance USDT perpetual (market/futures_daily.py).
Run: python3 tests/test_futures_daily.py   No network: Binance is a stand-in and everything is written to a temp folder."""
import datetime as dt, importlib.util, io, contextlib, json, os, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
tmp = tempfile.mkdtemp(); os.environ.update({"MARKET_DATA": tmp + "/data", "MARKET_PUBLIC": tmp + "/public", "MARKET_FUNDING_PAUSE": "0", "MARKET_FIRST_DAY": "2026-12-25"})
spec = importlib.util.spec_from_file_location("fd", os.path.join(REPO, "market", "futures_daily.py")); fd = importlib.util.module_from_spec(spec); spec.loader.exec_module(fd)
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)

PAIRS = ["BTCUSDT", "ETHUSDT", "OLDUSDT", "ONLYUSDT"]; LISTED = {"BTCUSDT": "2017-08-17", "ETHUSDT": "2017-08-17", "OLDUSDT": "2026-12-26"}
END = {"OLDUSDT": "2026-12-27"}; calls = []; crowd = 0; broken = set()
def fake(url, **q):
    calls.append((url, q)); s = q.get("symbol")
    if url.endswith("exchangeInfo"):
        return {"symbols": [{"symbol": p, "contractType": "PERPETUAL", "quoteAsset": "USDT"} for p in PAIRS] + [{"symbol": "BTCUSD_1", "contractType": "CURRENT_QUARTER", "quoteAsset": "USDT"}, {"symbol": "BTCUSDC", "contractType": "PERPETUAL", "quoteAsset": "USDC"}]}
    if url.endswith("klines"):
        if s in broken: raise OSError("reset")
        spot = "data-api" in url
        if spot and s == "ONLYUSDT": return None
        a = max(q["startTime"], fd.ms(LISTED.get(s, "2020-01-01"))); b = min(q.get("endTime", a + 50 * fd.DAY), fd.ms(END.get(s, "2030-01-01")))
        return [[t, "10", "12", "9", "11", "5", t + fd.DAY - 1, "55000.4"] for t in range(a, b + 1, fd.DAY)][:q["limit"]]
    if url.endswith("fundingRate"):
        rows = [{"symbol": p, "fundingTime": t + 3, "fundingRate": "0.0001"} for t in range(fd.ms("2026-12-20"), fd.ms("2027-01-05"), 8 * 3_600_000) for p in PAIRS]
        rows += [{"symbol": f"X{i}USDT", "fundingTime": fd.ms("2026-12-28") + 60_000 * i, "fundingRate": "-0.0001"} for i in range(crowd)]
        return sorted((r for r in rows if q["startTime"] <= r["fundingTime"] <= q["endTime"]), key=lambda r: r["fundingTime"])[:q["limit"]]
fd.get = fake
def go(now):
    with contextlib.redirect_stdout(io.StringIO()): fd.main(dt.datetime.fromisoformat(now).replace(tzinfo=dt.timezone.utc))
    return json.load(open(tmp + "/public/status.json"))
day = lambda d: json.load(open(f"{tmp}/public/days/{d}.json"))

s = go("2026-12-30T00:12:00")
check("every ended day since the first one, and not today", sorted(os.listdir(tmp + "/public/days")) == [f"2026-12-{d}.json" for d in range(25, 30)] and s["state"] == "ok" and s["last_day"] == "2026-12-29", s)
d = day("2026-12-28")
check("a row is open, high, low, close and dollars traded", d["perp"]["BTCUSDT"] == [10.0, 12.0, 9.0, 11.0, 55000], d["perp"])
check("funding is the day's payments added up, midnight belongs to the day that starts", d["funding"]["BTCUSDT"] == 0.0003, d["funding"])
check("only perpetuals in USDT", sorted(d["perp"]) == ["BTCUSDT", "ETHUSDT", "ONLYUSDT"], sorted(d["perp"]))
check("a coin that stopped trading is in the days it traded", "OLDUSDT" in day("2026-12-27")["perp"] and "OLDUSDT" not in d["perp"])
check("a perpetual without a spot pair has no spot row", "ONLYUSDT" in d["perp"] and "ONLYUSDT" not in d["spot"])
c = json.load(open(tmp + "/public/coins.json"))
check("coins.json has the first day of each spot pair, 2020 for older ones", c == {"BTCUSDT": "2020-01-01", "ETHUSDT": "2020-01-01", "OLDUSDT": "2026-12-26"}, c)
n = len(calls); before = open(f"{tmp}/public/days/2026-12-29.json").read(); go("2026-12-30T00:22:00")
check("nothing missing: no request at all", len(calls) == n, len(calls) - n)
crowd = 0; go("2026-12-31T00:12:00")
check("the next day asks only for the new days", os.path.exists(f"{tmp}/public/days/2026-12-30.json") and all(q["startTime"] >= fd.ms("2026-12-29") for u, q in calls[n:] if u.endswith("klines") and q["limit"] > 1), calls[n:][:4])
check("a written day is never changed", open(f"{tmp}/public/days/2026-12-29.json").read() == before)
crowd = 1500; f = fd.funding("2026-12-28"); crowd = 0
check("a full list of 1,000 is asked for again in halves", sum(k.startswith("X") for k in f) == 1440 or sum(k.startswith("X") for k in f) == 1500, sum(k.startswith("X") for k in f))
broken = {"BTCUSDT"}; s = go("2027-01-01T00:12:00")
check("no file when Bitcoin can't be read, and it says so", s["state"] == "failed" and not os.path.exists(f"{tmp}/public/days/2026-12-31.json") and "BTCUSDT" in s["why"], s)
broken = set(); s = go("2027-01-01T00:22:00"); check("the next start makes up for it", s["state"] == "ok" and s["last_day"] == "2026-12-31", s)
fd.BUDGET = 0; s = go("2027-01-02T00:12:00"); check("out of time: it stops and says that it goes on", s["state"] == "goes on" and s["last_day"] == "2026-12-31", s)
fd.BUDGET = 240
def busy(url, **q): raise fd.Busy("429")
fd.get = busy; s = go("2027-01-02T00:22:00"); check("Binance asks for a pause: it stops", s["state"] == "goes on", s)
fd.get = fake; s = go("2027-01-02T00:32:00"); check("and goes on later", s["state"] == "ok" and s["last_day"] == "2027-01-01", s)

# Binance's stock futures: the same file, their own kind and folders
os.environ.update({"MARKET_KIND": "TRADIFI_PERPETUAL", "MARKET_DATA": tmp + "/data2", "MARKET_PUBLIC": tmp + "/stocks"}); spec = importlib.util.spec_from_file_location("fs", os.path.join(REPO, "market", "futures_daily.py")); fs = importlib.util.module_from_spec(spec); spec.loader.exec_module(fs)
def stocks(url, **q):
    if url.endswith("exchangeInfo"): return {"symbols": [{"symbol": p, "contractType": k, "quoteAsset": "USDT"} for p, k in (("BTCUSDT", "PERPETUAL"), ("NVDAUSDT", "TRADIFI_PERPETUAL"), ("XAUUSDT", "TRADIFI_PERPETUAL"))]}
    if "data-api" in url: raise AssertionError("no spot market to ask")
    r = fake(url, **q); return r + [{"symbol": p, "fundingTime": x["fundingTime"], "fundingRate": "0.0002"} for x in r if x["symbol"] == "BTCUSDT" for p in ("NVDAUSDT", "XAUUSDT")] if url.endswith("fundingRate") else r
fs.get = stocks
with contextlib.redirect_stdout(io.StringIO()): fs.main(dt.datetime(2026, 12, 30, 0, 12, tzinfo=dt.timezone.utc))
d = json.load(open(tmp + "/stocks/days/2026-12-28.json")); check("stock futures in files of their own: candles and funding, no spot, no coins", sorted(d["perp"]) == ["NVDAUSDT", "XAUUSDT"] == sorted(d["funding"]) and d["spot"] == {} and d["funding"]["NVDAUSDT"] == 0.0006 and json.load(open(tmp + "/stocks/status.json"))["state"] == "ok" and not os.path.exists(tmp + "/stocks/coins.json"), d)
check("the coins' folder isn't touched", sorted(os.listdir(tmp + "/public"))[0] == "coins.json" and "NVDAUSDT" not in day("2026-12-28")["perp"])
print("ALL OK" if ok else "SOME CHECKS FAILED"); sys.exit(0 if ok else 1)
