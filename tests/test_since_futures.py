#!/usr/bin/env python3
"""since/since.py for the leverage board (2027-01-02): Binance's files become Freqtrade's, and the contract list comes from the candles.
Run: python3 tests/test_since_futures.py   No network, no Freqtrade: the downloads are stand-ins. (The whole run with the real Freqtrade was tried by hand.)"""
import io, json, os, sys, tempfile, urllib.request, zipfile
os.environ["LAB_MODE"] = "futures"; os.environ.pop("SINCE_COINS", None)
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(REPO, "since"))
import since as S
import pandas as pd
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)
S.LAB = S.COINS = ["BTC", "SOL"]; S.BY_YEAR = {2026: S.LAB}; S.SINCE = {"1h": "2026-11"}; S.LAST = "2026-11"; asked = []; T = 1793491200000   # November 1, 2026
def get(url, tries=4):
    asked.append(url); b = io.BytesIO()
    if "SOLUSDT/1h" in url and "mark" in url: return None
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", f"calc_time,funding_interval_hours,last_funding_rate\n{T + 7},8,0.00010000\n{T + 8 * 3600000 + 2},8,-0.00030000" if "fundingRate" in url else
                   ("" if "mark" in url else "open_time,open,high,low,close,volume,c,q,n,a,b,i\n") + f"{T},60000.10,60100.00,59900.5,60050.2,12.345,1,1,1,1,1,0\n{T + 3600000},60050.2,60060,60000,60010.25,1.5,1,1,1,1,1,0")
    return b.getvalue()
S.get = get; tmp = tempfile.mkdtemp(); S.data(tmp); d = tmp + "/data/binance/futures/"; R = lambda n: pd.read_feather(d + n)
check("the futures' own files are asked for", all("/data/futures/um/monthly/" in u for u in asked) and {u.split("/monthly/")[1].split("/")[0] for u in asked} == {"klines", "markPriceKlines", "fundingRate"}, asked[:3])
f = R("BTC_USDT_USDT-1h-funding_rate.feather"); check("a payment is on its full hour, its rate where Freqtrade looks for it", list(f["date"].astype("int64") % 3_600_000) == [0, 0] and list(f["open"]) == [.0001, -.0003] and list(f.columns) == ["date", "open", "high", "low", "close", "volume"], f)
m = R("BTC_USDT_USDT-1h-mark.feather"); c = R("BTC_USDT_USDT-1h-futures.feather"); check("mark prices and candles", list(m["open"]) == list(c["open"]) == [60000.1, 60050.2] and str(m["date"].dtype) == str(c["date"].dtype) == "datetime64[ms, UTC]")
check("a coin without mark prices gets no empty file", not os.path.exists(d + "SOL_USDT_USDT-1h-mark.feather") and os.path.exists(d + "SOL_USDT_USDT-1h-futures.feather"))
L = {x["symbol"]: x for x in S.contracts(tmp)["symbols"]}["BTCUSDT"]; F = {x["filterType"]: x for x in L["filters"]}; check("price and size steps as finely as it traded", F["PRICE_FILTER"]["tickSize"] == "0.01" and F["LOT_SIZE"]["stepSize"] == "0.001" and L["contractType"] == "PERPETUAL", F)
S.serve(tmp, 18099); op = urllib.request.build_opener(urllib.request.ProxyHandler({})); check("and a run in the same container can ask for the list", len(json.loads(op.open("http://127.0.0.1:18099/fapi/v1/exchangeInfo").read())["symbols"]) == 2)
S.COINS = ["BTC", "MATIC", "LUNA"]; tf = tmp + "/tiers.json"; json.dump({p: [{"tier": 1, "symbol": p, "maxLeverage": n}] for p, n in (("BTC/USDT:USDT", 125), ("POL/USDT:USDT", 75), ("LUNA2/USDT:USDT", 50))}, open(tf, "w"))
new = S.tiers(tf); t = json.load(open(tf)); check("a coin that left the exchange gets the leverage tiers of the one that took over", new == ["MATIC", "LUNA"] and t["MATIC/USDT:USDT"] == [{"tier": 1, "symbol": "MATIC/USDT:USDT", "maxLeverage": 75}]
      and t["LUNA/USDT:USDT"][0]["maxLeverage"] == 50 and t["BTC/USDT:USDT"][0]["maxLeverage"] == 125 and S.tiers(tf) == [], t)
B = json.load(open(REPO + "/since/bots-futures.json")); Y = json.load(open(REPO + "/since/coins-by-year-futures.json")); check("the bots and the coins of each year", len(B) > 300 and len({b["id"] for b in B}) == len(B) and all(b["repo"] and b["commit"] and len(b["sha256"]) == 64 for b in B) and sorted(Y) == ["2022", "2023", "2024", "2025", "2026"] and all(len(set(v)) == 20 for v in Y.values()))
os.environ["LAB_MODE"] = "spot"; import importlib; importlib.reload(S); check("the spot board's way is as it was", S.pair("BTC") == "BTC/USDT" and S.file("BTC", "5m") == "BTC_USDT-5m.feather" and "/data/spot/monthly/" in S.FILES)
print("all good" if ok else "FAILED"); sys.exit(0 if ok else 1)
