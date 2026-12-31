#!/usr/bin/env python3
"""The history jobs (past/): sudden moves of single coins from Binance's files, and what holders paid at Bybit, Gate and Hyperliquid.
Run: python3 tests/test_past.py   No network: every answer is a stand-in and everything is written to a temp folder."""
import datetime as dt, gzip, io, json, os, shutil, sys, tempfile, time, urllib.parse, zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(REPO, "past"))
tmp = tempfile.mkdtemp(); os.environ.update({"PAST_DATA": tmp + "/data", "PAST_PUBLIC": tmp + "/public", "PAST_FIRST_MONTH": "2026-03"})
import funding, moves
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)

# ---------- one month's file ----------
def blob(rows, head=True, micro=False):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("x.csv", ("open_time,open,high,low,close,volume,close_time,quote_volume,count,a,b,c\n" if head else "") + "\n".join(f"{t * (1_000_000 if micro else 1000)},{p},{h},{l},{c},1,0,{q},1,0,0,0" for t, p, h, l, c, q in rows))
    return b.getvalue()
s0 = moves.month_start("2026-02"); c, h, l, v = moves.bars(blob([(s0, 1, 2, .5, 1.5, 100), (s0 + 300, 1.5, 1.5, 1.5, 1.5, 0), (s0 + 900, 1, 1, 1, 1, 7)]), s0, 8064)
check("a month has a place for every 5 minutes; without trades there is no price", c[0] == 1.5 and h[0] == 2 and l[0] == .5 and c[1] != c[1] and c[2] != c[2] and c[3] == 1 and v[3] == 7 and len(c) == 8064, list(c[:5]))
check("files with or without a header line, in thousandths or millionths of a second", moves.bars(blob([(s0, 1, 2, .5, 1.5, 100)], False, True), s0, 8064)[0][0] == 1.5)
check("months", moves.after("2026-12") == "2027-01" and moves.after("2026-01", -1) == "2025-12" and moves.month_start("1970-02") == 31 * 86400)

# ---------- made-up markets: eight coins, three months ----------
BIG = ["BTCUSDT"] + [f"C{i}USDT" for i in range(6)]; NAMES = BIG + ["TINYUSDT"]
def price(s, t):
    """100 for everyone, and: C1 falls 8% by itself on March 10 at 12:00, falls again at 15:00, is at 97 two days later; everyone falls 10% on March 20; C2 jumps 12% on March 31 at 23:50; TINY falls 20%."""
    D = lambda *a: int(dt.datetime(2026, *a, tzinfo=dt.timezone.utc).timestamp()); p = 100.0
    if t >= D(3, 20, 6): p *= .9
    if s == "C1USDT" and t >= D(3, 10, 12): p *= .92 if t < D(3, 10, 15) else .85 if t < D(3, 12, 12) else .97
    if s == "C2USDT" and t >= D(3, 31, 23, 50): p *= 1.12
    if s == "TINYUSDT" and t >= D(3, 5): p *= .8
    return p
def month_file(s, m):
    a = moves.month_start(m); n = (moves.month_start(moves.after(m)) - a) // 300; q = 1e5 if s != "TINYUSDT" else 100.0
    return blob([(a + i * 300, price(s, a + i * 300), price(s, a + i * 300) * 1.001, price(s, a + i * 300) * .999, price(s, a + i * 300), q) for i in range(n)])
FILES = {}
def fetch(url, tries=4):
    s, m = url.split("/")[-1].split("-5m-"); m = m[:7]
    if m not in ("2026-02", "2026-03", "2026-04") or s == "C5USDT" and m == "2026-02": return None
    if (s, m) not in FILES: FILES[(s, m)] = month_file(s, m)
    return FILES[(s, m)]
moves.fetch = fetch; moves.Month.__init__.__defaults__ = (fetch,)
moves.keys = lambda prefix, tag: [f"data/futures/um/monthly/klines/{s}/" for s in NAMES + ["BTCUSDT_260327", "BTCUSDC"]] if tag == "Prefix" else [f"{prefix}{prefix.split('/')[-3]}-5m-{m}.zip" for m in ("2026-02", "2026-03", "2026-04") if not (prefix.split("/")[-3] == "C5USDT" and m == "2026-02")]
said = []; r = moves.run(said.append, now=dt.datetime(2026, 5, 10, tzinfo=dt.timezone.utc)); f = os.listdir(tmp + "/public/moves"); d = json.loads(gzip.open(tmp + "/public/moves/2026-03.json.gz").read()); R = [dict(zip(d["cols"], x)) for x in d["rows"]]
check("the month whose next month is complete, and only that one", r == 0 and f == ["2026-03.json.gz"], (f, said))
check("a coin that falls alone, its jump back two days later, another one's jump; not everyone together, not the one nobody trades, not a second fall within a day", [(x["coin"], x["move"], x["others"]) for x in R] == [("C1", -800, 0), ("C1", 1412, 0), ("C2", 1200, 0)], [(x["coin"], x["move"], x["others"], x["at"]) for x in R])
x = R[0]; T = d["steps"]; at = lambda k, t: x[k][T.index(t)]
check("its time is the end of the 5 minutes in which it happened", x["at"] == int(dt.datetime(2026, 3, 10, 12, 5, tzinfo=dt.timezone.utc).timestamp()), x["at"])
check("what the coin did afterwards, with its high and low until then", at("after", 60) == 0 and at("after", 240) == round((85 / 92 - 1) * 1e4) and at("after", 2880) == round((97 / 92 - 1) * 1e4) and at("low", 240) == round((85 * .999 / 92 - 1) * 1e4) and at("high", 60) == 10, x["after"])
check("the others and Bitcoin over the same time", at("market", 10080) == 0 and at("btc", 10080) == 0 and x["price"] == 92 and x["volume_24h"] == round(288 * 1e5) and x["day_before"] == -800, x)
x = R[2]; check("an event at the end of the month is followed into the next one", x["after"][-1] == 0 and x["at"] == int(dt.datetime(2026, 3, 31, 23, 55, tzinfo=dt.timezone.utc).timestamp()), x)
said.clear(); moves.run(said.append, now=dt.datetime(2026, 5, 10, tzinfo=dt.timezone.utc)); check("a month is worked out once", said == [])

# ---------- what holders paid ----------
H = 3_600_000; NOW = int(time.time() * 1000) // (8 * H) * 8 * H; PAID = {NOW - i * 8 * H: round(1e-5 * (i % 7 - 3), 8) for i in range(1300)}; asked = []
def ask(url, body=None, pause=0, tries=6):
    asked.append((url, body)); u = urllib.parse.urlparse(url); q = {k: x[0] for k, x in urllib.parse.parse_qs(u.query).items()}; T = sorted(PAID)
    if body:
        if body["type"] == "meta": return {"universe": [{"name": "xyz:NVDA"}] if body.get("dex") == "xyz" else [{"name": "BTC"}, {"name": "OLD", "isDelisted": True}]}
        if body["type"] == "fundingHistory": return [{"time": t + 27, "fundingRate": str(PAID[t])} for t in T if t + 27 >= body["startTime"]][:500]
        return [{"t": NOW // funding.DAY * funding.DAY - i * funding.DAY, "o": "1", "h": "2", "l": "0.5", "c": "2", "v": "10"} for i in range(3)]
    if u.path.endswith("instruments-info"): return {"result": {"list": [{"symbol": "BTCUSDT", "contractType": "LinearPerpetual"}, {"symbol": "BTC-26MAR27", "contractType": "LinearFutures"}, {"symbol": "GONEUSDT", "contractType": "LinearPerpetual"}], "nextPageCursor": ""}}
    if "GONE" in url: return None
    if u.path.endswith("funding/history"): return {"result": {"list": [{"fundingRateTimestamp": str(t), "fundingRate": str(PAID[t])} for t in reversed(T) if t <= int(q["endTime"])][:200]}}
    if u.path.endswith("/kline"): return {"result": {"list": [[str(NOW // funding.DAY * funding.DAY - i * funding.DAY), "1", "2", "0.5", "1.5", "9", "1000"] for i in range(5)]}}
    if u.path.endswith("contracts"): return [{"name": "BTC_USDT"}, {"name": "BTC_USD"}]
    if u.path.endswith("funding_rate"): return [{"t": t // 1000, "r": str(PAID[t])} for t in reversed(T) if int(q["from"]) * 1000 <= t <= int(q["to"]) * 1000][:1000]
    if u.path.endswith("candlesticks"): return [{"t": NOW // funding.DAY * 86400 - i * 86400, "o": "1", "h": "2", "l": "0.5", "c": "1.5", "sum": "700.4"} for i in range(4)]
    raise AssertionError(url)
funding.ask = ask; want = [[t, PAID[t]] for t in sorted(PAID)]
for name, coin, shift in (("bybit", "BTCUSDT", 0), ("gate", "BTC_USDT", 0), ("hyperliquid", "BTC", 27), ("tradexyz", "xyz_NVDA", 27)):
    said.clear(); funding.run(name, said.append); p = f"{tmp}/data/{name}/{coin}.json"; got = json.load(open(p)); check(f"{name}: every payment, over several answers, once and in order", got["paid"] == [[t + shift, x] for t, x in want] and len(got["days"]) >= 3, (len(got["paid"]), len(want)))
    n = len(asked); funding.run(name, said.append); check(f"{name}: read again only after six days", len(asked) == n + 1, len(asked) - n)
    got["at"] = 0; got["paid"] = got["paid"][:-5]; json.dump(got, open(p, "w")); funding.run(name, said.append); check(f"{name}: then only what is new", json.load(open(p))["paid"] == [[t + shift, x] for t, x in want])
    z = json.loads(gzip.open(f"{tmp}/public/funding-{name}.json.gz").read())["coins"][coin]; check(f"{name}: a table of days", len(z["paid"]) == len(z["open"]) == len(z["dollars"]) and abs(sum(x or 0 for x in z["paid"]) - sum(PAID.values())) < 1e-6 and z["open"][-1] == 1, z["from"])
check("a coin the exchange doesn't answer for stays empty and doesn't stop the others", json.load(open(f"{tmp}/data/bybit/GONEUSDT.json"))["paid"] == [] and "GONEUSDT" not in json.loads(gzip.open(f"{tmp}/public/funding-bybit.json.gz").read())["coins"])
d0 = 1_798_675_200_000; check("a payment at midnight closes the day before", funding.by_day([[d0, .1], [d0 + 5, .2], [d0 + 8 * H, 1], [d0 + 24 * H + 27, 2]]) == {"2026-12-30": .1 + .2, "2026-12-31": 3}, funding.by_day([[d0, .1], [d0 + 5, .2], [d0 + 8 * H, 1], [d0 + 24 * H + 27, 2]]))
import run
run.status("moves", "x"); run.status("funding", "y"); check("where the jobs are", {k: x["is"] for k, x in json.load(open(tmp + "/public/status.json")).items()} == {"moves": "x", "funding": "y"})
shutil.rmtree(tmp, ignore_errors=True); sys.exit(0 if ok else 1)
