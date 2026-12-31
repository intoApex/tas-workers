#!/usr/bin/env python3
"""The watcher (watch/): six exchanges read the same way, events, and what happens after them.
Run: python3 tests/test_watch.py   No network: every exchange is a stand-in and everything is written to a temp folder."""
import copy, gzip, json, os, shutil, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(REPO, "watch"))
tmp = tempfile.mkdtemp(); os.environ.update({"WATCH_DATA": tmp + "/data", "WATCH_PUBLIC": tmp + "/public"})
import notices, venues, watch
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)

# ---------- each exchange's own format, as documented ----------
H8 = 8 * 3600 * 1000
ANSWERS = {
 venues.FAPI + "premiumIndex": [{"symbol": "BTCUSDT", "lastFundingRate": "0.00010000"}, {"symbol": "1000PEPEUSDT", "lastFundingRate": "-0.00200000"}, {"symbol": "BTCUSDT_270326", "lastFundingRate": ""}],
 venues.FAPI + "ticker/bookTicker": [{"symbol": "BTCUSDT", "bidPrice": "100000", "askPrice": "100001"}, {"symbol": "1000PEPEUSDT", "bidPrice": "0.0100", "askPrice": "0.0101"}, {"symbol": "BTCUSDT_270326", "bidPrice": "101000", "askPrice": "101001"}, {"symbol": "DEADUSDT", "bidPrice": "0", "askPrice": "0"}, {"symbol": "NVDAUSDT", "bidPrice": "180", "askPrice": "180.1"}],
 venues.FAPI + "exchangeInfo": {"symbols": [{"symbol": s, "contractType": t, "quoteAsset": "USDT", "status": "TRADING", "deliveryDate": e, "onboardDate": 1} for s, t, e in (("BTCUSDT", "PERPETUAL", venues.NEVER), ("1000PEPEUSDT", "PERPETUAL", 1798700400000), ("DEADUSDT", "PERPETUAL", venues.NEVER), ("NVDAUSDT", "TRADIFI_PERPETUAL", venues.NEVER), ("BTCUSDT_270326", "CURRENT_QUARTER", 1800000000000))]},
 venues.FAPI + "fundingInfo": [{"symbol": "1000PEPEUSDT", "fundingIntervalHours": 4}], venues.FAPI + "ticker/24hr": [{"symbol": "BTCUSDT", "quoteVolume": "1.5e10"}, {"symbol": "1000PEPEUSDT", "quoteVolume": "9e8"}],
 venues.BYBIT + "market/tickers?category=linear": {"result": {"list": [{"symbol": "BTCUSDT", "bid1Price": "100002", "ask1Price": "100003", "fundingRate": "0.0001", "turnover24h": "9e9", "fundingIntervalHour": "8"}, {"symbol": "1000PEPEUSDT", "bid1Price": "0.0100", "ask1Price": "0.0102", "fundingRate": "-0.001", "turnover24h": "1e8"}, {"symbol": "BTCUSDT-27MAR27", "bid1Price": "1", "ask1Price": "1"}, {"symbol": "ETHPERP", "bid1Price": "1", "ask1Price": "1"}]}},
 venues.BYBIT + "market/instruments-info?category=linear&limit=1000": {"result": {"list": [{"symbol": "1000PEPEUSDT", "contractType": "LinearPerpetual", "fundingInterval": 240, "deliveryTime": "0", "launchTime": "5"}, {"symbol": "OLDUSDT", "contractType": "LinearPerpetual", "fundingInterval": 480, "deliveryTime": "1798700400000", "launchTime": "5"}], "nextPageCursor": ""}},
 venues.OKX + "public/funding-rate?instId=ANY": {"data": [{"instId": "BTC-USDT-SWAP", "fundingRate": "0.0002", "fundingTime": "0", "nextFundingTime": str(H8)}, {"instId": "PEPE-USDT-SWAP", "fundingRate": "0.0001", "fundingTime": str(10 ** 12), "nextFundingTime": str(10 ** 12 + H8 // 4)}]},
 venues.OKX + "market/tickers?instType=SWAP": {"data": [{"instId": "BTC-USDT-SWAP", "bidPx": "99999", "askPx": "100000", "volCcy24h": "50000", "last": "100000"}, {"instId": "PEPE-USDT-SWAP", "bidPx": "0.0000100", "askPx": "0.0000101", "volCcy24h": "1e12", "last": "0.00001"}, {"instId": "BTC-USD-SWAP", "bidPx": "1", "askPx": "1", "volCcy24h": "1", "last": "1"}]},
 venues.HL: [{"universe": [{"name": "BTC"}, {"name": "kPEPE"}, {"name": "GONE", "isDelisted": True}, {"name": "EMPTY"}]}, [{"impactPxs": ["100001", "100004"], "funding": "0.0000125", "dayNtlVlm": "3e9"}, {"impactPxs": ["0.0100", "0.0101"], "funding": "-0.0001", "dayNtlVlm": "5e7"}, {"impactPxs": ["1", "1"], "funding": "0"}, {"impactPxs": None, "funding": "0"}]],
 "xyz": [{"universe": [{"name": "xyz:NVDA"}, {"name": "xyz:GOLD"}, {"name": "xyz:BTC"}]}, [{"impactPxs": ["180", "180.1"], "funding": "0.00001", "dayNtlVlm": "4e8"}, {"impactPxs": ["4400", "4401"], "funding": "0.00002", "dayNtlVlm": "2e8"}, {"impactPxs": ["100000", "100004"], "funding": "0.0000125", "dayNtlVlm": "2e9"}]],
 venues.BITGET + "tickers?productType=USDT-FUTURES": {"data": [{"symbol": "BTCUSDT", "bidPr": "100000", "askPr": "100001", "fundingRate": "0.0001", "quoteVolume": "4e9"}]},
 venues.BITGET + "contracts?productType=USDT-FUTURES": {"data": [{"symbol": "BTCUSDT", "fundInterval": "8", "offTime": "-1", "launchTime": ""}, {"symbol": "OLDUSDT", "fundInterval": "8", "offTime": "1798700400000", "launchTime": "17"}]},
 venues.GATE + "tickers": [{"contract": "BTC_USDT", "highest_bid": "100000", "lowest_ask": "100002", "funding_rate": "0.0001", "volume_24h_quote": "2e9"}],
 venues.GATE + "contracts": [{"name": "BTC_USDT", "funding_interval": 28800, "in_delisting": False, "launch_time": 1600000000}, {"name": "OLD_USDT", "funding_interval": 14400, "in_delisting": True, "create_time": 1600000000}],
 venues.SPOT + "ticker/bookTicker": [{"symbol": "BTCUSDT", "bidPrice": "100000", "askPrice": "100001"}, {"symbol": "BTCUSDC", "bidPrice": "1", "askPrice": "1"}]}
venues.get = lambda url, body=None, timeout=20, text=False: copy.deepcopy(ANSWERS["xyz" if body and body.get("dex") == "xyz" else url])
near = lambda a, b: abs(a - b) <= 1e-9 * max(1, abs(b))
T, S = {}, {}
for v, (f, sl) in venues.FUTURES.items(): S[v] = {**venues.EMPTY, **(sl() if sl else {})}; T[v] = f(S[v])
check("every exchange gives Bitcoin with a bid, an ask, funding a day and dollars traded", all(t["BTC"][0] > 99000 and t["BTC"][1] >= t["BTC"][0] and t["BTC"][2] and t["BTC"][3] > 1e9 for t in T.values()), T)
check("funding is a day's worth whatever the exchange's own interval", near(T["binance"]["BTC"][2], 0.0003) and near(T["binance"]["PEPE"][2], -0.012) and near(T["bybit"]["PEPE"][2], -0.006) and near(T["okx"]["PEPE"][2], 0.0012) and near(T["hyperliquid"]["BTC"][2], 0.0003), {v: {c: r[2] for c, r in t.items()} for v, t in T.items()})
check("1000PEPE, kPEPE and PEPE are one coin at one price", all(near(T[v]["PEPE"][0], 1e-5) for v in ("binance", "bybit", "okx", "hyperliquid")), {v: t.get("PEPE") for v, t in T.items()})
check("dated futures, coin-margined ones, delisted ones and empty books are left out", all(set(t) <= {"BTC", "PEPE"} for v, t in T.items() if v not in ("trade.xyz", "binance")), {v: list(t) for v, t in T.items()})
check("stocks and metals of trade.xyz under the names the others use, Binance's stock futures with its coins", set(T["binance"]) == {"BTC", "PEPE", "NVDA"} and set(T["trade.xyz"]) == {"BTC", "NVDA", "XAU"} and near(T["trade.xyz"]["XAU"][2], 0.00048), T["trade.xyz"])
o = {}; [venues.row(o, b, x, x * 1.001, 0, 1) for b, x in (("1000CAT", 5.0), ("CAT", 700.0), ("1000PEPE", 0.01))]; o = venues.table(o); check("a cat coin and Caterpillar on one exchange stay two", set(o) == {"CAT", "1000CAT", "PEPE"} and o["CAT"][0] == 700 and near(o["1000CAT"][0], 0.005), o)
check("end dates are read where an exchange gives them", "PEPE" in S["binance"]["ends"] and "BTC" not in S["binance"]["ends"] and all("OLD" in S[v]["ends"] for v in ("bybit", "bitget", "gate")), {v: s["ends"] for v, s in S.items()})
check("only spot pairs against USDT", list(venues.binance_spot(None)) == ["BTC"])

# ---------- notices ----------
page = '''<div class="tgme_widget_message" data-post="binance_announcements/101"><div class="tgme_widget_message_text js" dir="auto"><b>Binance Will Delist GLMR, GNS, HEI, MOVR on 2026-12-22</b><br/><br/>More &amp; more</div><a><time datetime="2026-12-08T03:00:12+00:00" class="time">03:00</time></a></div>
<div class="tgme_widget_message" data-post="binance_announcements/102"><a><time datetime="2026-12-08T04:00:00+00:00">04:00</time></a></div>'''
n = notices.telegram(page); check("a Telegram post: number, time, first line; a post without text is left out", n == [("binance", "binance_announcements/101", 1796698812000, "Binance Will Delist GLMR, GNS, HEI, MOVR on 2026-12-22")], n)
known = set("GLMR GNS HEI MOVR TROY ACT ABC PEPE LAYER TAO QUICK EPIC ONE BTC".split())
for title, k, c in (("Binance Will Delist GLMR, GNS, HEI, MOVR on 2026-12-22", "delisting", ["GLMR", "GNS", "HEI", "MOVR"]), ("Binance Will List Layer (LAYER) with Seed Tag Applied", "listing", ["LAYER"]),
                    ("Binance Futures Will Launch USDⓈ-M TROYUSDT and ACTUSDT Perpetual Contracts", "future listed", ["TROY", "ACT"]), ("Binance Futures Will Delist USDⓈ-M TROYUSDT Perpetual Contract", "future ends", ["TROY"]),
                    ("Binance Will Extend the Monitoring Tag to Include QUICK, EPIC", "tag", ["QUICK", "EPIC"]), ("Delisting of ABCUSDT Perpetual Contract", "future ends", ["ABC"]), ("New listing: 1000PEPEUSDT Perpetual Contract", "future listed", ["PEPE"]),
                    ("OKX will list TAO (Bittensor) for spot trading", "listing", ["TAO"]), ("Notice of Removal of Spot Trading Pairs - 2026-12-18", None, []), ("Binance Margin Will Delist ONE/BTC trading pair", None, None), ("Binance Completes TAO (TAO) Network Upgrade", None, ["TAO"])):
    a, b = notices.kind_of(title), notices.coins_in(title, known); check(f"{title[:60]!r} is {k}", a == k and (c is None or b == c), (a, b))

# ---------- made-up markets ----------
COINS = ["BTC", "ETH", "TAO"] + [f"C{i}" for i in range(30)]; V = ["binance", "bybit", "okx", "gate"]
def table(price=None, at=None, vol=5e7, fund=0.0024):
    """price: {coin: price on every exchange}; at: {(exchange, coin): price there}"""
    t = {}
    for v in V: t[v] = {c: [p * 0.9999, p * 1.0001, fund, vol] for c in COINS for p in [((at or {}).get((v, c)) or (price or {}).get(c, 100.0))]}
    return t
LINKS = {"spot": [{"name": "USDE", "of": "$"}], "chain": [{"name": "WTAO", "of": "TAO", "id": "ethereum:0x1"}, {"name": "sTAO", "of": "TAO", "id": "ethereum:0x2", "rate": "own"}]}
SP = {"USDE": [0.9999, 1.0001, None, None], "TAO": [99.99, 100.01, None, None]}; CH = {"ethereum:0x1": 100.0, "ethereum:0x2": 130.0}
def fresh():
    shutil.rmtree(tmp, ignore_errors=True); return watch.Watch(LINKS)
D0 = 29_760_480      # a midnight, UTC, counted in minutes
assert watch.iso(D0).endswith("T00:00Z")
def quiet(w, m, n, **k):
    out = []
    for i in range(n): out += w.minute(m + i, table(**k), SP, CH)
    return m + n, out

w = fresh(); m, e = quiet(w, D0, 20); check("nothing moves: no event", e == [], e)
m, e = quiet(w, m, 1, price={"C5": 92.0}); check("one coin falls 8% by itself: an event with the move and the other coins' move", len(e) == 1 and e[0]["kind"] == "alone" and e[0]["coin"] == "C5" and abs(e[0]["move"] + 0.08) < 1e-3 and e[0]["others"] == 0, e)
m, e2 = quiet(w, m, 5, price={"C5": 90.0}); check("the same coin isn't counted again the same day", e2 == [], e2)
p = json.load(open(f"{tmp}/data/open/{e[0]['id']}.json"))["path"]
check("prices on every exchange after 0, 1, 2, 3 and 5 minutes, the lowest since", set(p) == {"0", "1", "2", "3", "5"} and set(p["5"]["at"]) == set(V) and abs(p["5"]["at"]["okx"][0] - 89.991) < 1e-3 and p["5"]["low"] == 90.0 and p["0"]["high"] == 92.0, p)
m, _ = quiet(w, m, 60, price={"C5": 90.0}); x = w.events[e[0]["id"]]; check("the funding a holder paid adds up by the minute", abs(x["path"]["60"]["funding"]["gate"] - 0.0024 * 61 / 1440) < 1e-5, x["path"]["60"])

w = fresh(); m, _ = quiet(w, D0, 20); down = {c: 90.0 for c in COINS}; m, e = quiet(w, m, 3, price=down); check("everything falls 10% together: no coin moved alone", [x for x in e if x["kind"] == "alone"] == [], e)
m += 30; e = w.minute(m, table(price={c: 80.0 for c in COINS}), {**SP, "TAO": [79.9, 80.1, None, None]}, {"ethereum:0x1": 80.0, "ethereum:0x2": 104.0}); check("after half an hour without data and a fall of everything: still none", [x for x in e if x["kind"] == "alone"] == [], e)

w = fresh(); m, _ = quiet(w, D0, 3); hi = {("gate", "C7"): 101.6}
m, a = quiet(w, m, 1, at=hi); m, b = quiet(w, m, 1, at=hi); check("a gap between two exchanges counts from its second minute, with both sides", a == [] and len(b) == 1 and b[0]["kind"] == "gap" and b[0]["sell"] == "gate" and b[0]["buy"] in V[:3] and 0.0155 < b[0]["gap"] < 0.016, (a, b))
m, _ = quiet(w, m, 1); m, c = quiet(w, m, 3, at=hi); check("the same gap isn't counted again for six hours", c == [], c)

w = fresh(); m, e = quiet(w, D0, 5, at={("okx", "C9"): 700.0}); check("another coin under the same ticker is left out, not a gap", e == [] and w.odd[("C9", "okx")] and w.hist["C9"][-1] == 100.0, (e, w.odd.get(("C9", "okx"))))
w9 = w; t = table(at={("okx", "C9"): 700.0}); t["okx"]["C9"][3] = 9e9; w = fresh(); e = w.minute(D0, t, SP, CH) + w.minute(D0 + 1, t, SP, CH); check("also when it is the one that trades most: three exchanges with one price belong together", e == [] and w.odd[("C9", "okx")] == 60 and not w.odd[("C9", "gate")], (e, w.odd.get(("C9", "okx"))))
two = {v: ({**x, "ONLY2": [p * .999, p * 1.001, 0, q]} if v in ("okx", "gate") else x) for (v, x), (p, q) in zip(table().items(), ((0, 0), (0, 0), (26.0, 5e6), (28.1, 2e6)))}; w = fresh(); e = w.minute(D0, two, SP, CH) + w.minute(D0 + 1, two, SP, CH); check("two exchanges that never agreed: the one that trades more is in, no gap", e == [] and not w.odd[("ONLY2", "okx")] and w.odd[("ONLY2", "gate")], e)
w = fresh(); quiet(w, D0, 3); t = table(at={("okx", "C9"): 700.0}); e = w.minute(D0 + 3, t, SP, CH) + w.minute(D0 + 4, t, SP, CH); check("double the price or half of it is never a gap", [x for x in e if x["kind"] == "gap"] == [] and w.odd[("C9", "okx")] == 60, e)
w = fresh(); w.minute(D0, table(), SP, CH); w.events["x"] = {"id": "x", "kind": "gap", "coin": "C9", "minute": D0, "path": {}}; watch.save(tmp + "/data/open/x.json", w.events["x"]); w.odd[("C9", "okx")] = 0; w.keep(); st = json.load(open(tmp + "/data/state.json")); del st["rule"]; watch.save(tmp + "/data/state.json", st); w = watch.Watch(LINKS); check("a state from before this rule is judged again, its gaps are dropped, the rest is kept", w.odd == {} and w.events == {} and w.seen and w.stat == {}, (len(w.odd), list(w.events)))
shutil.rmtree(tmp, ignore_errors=True); w = w9
m, _ = quiet(w, m, 61); check("and comes in once it has been at the same price for an hour", not w.odd[("C9", "okx")])

w = fresh(); m, _ = quiet(w, D0, 70); e = []
for i in range(4): e += w.minute(m + i, table(), SP, {"ethereum:0x1": 60.0, "ethereum:0x2": 130.0})
m += 4; check("a wrapped coin 40% under the real one for three minutes: an event of the real coin", len(e) == 1 and e[0]["kind"] == "link" and e[0]["coin"] == "TAO" and abs(e[0]["off"] + 0.4) < 1e-3, e)
check("its follow-up keeps the ratio", abs(w.events[e[0]["id"]]["path"]["1"]["ratio"] - 0.6) < 1e-3, w.events[e[0]["id"]]["path"])
e = []
for i in range(4): e += w.minute(m + i, table(), {**SP, "USDE": [0.90, 0.91, None, None]}, {"ethereum:0x1": 60.0, "ethereum:0x2": 100.0})
check("a dollar at 90 cents, and a coin that earns against its own ratio of the day", sorted(x["link"] for x in e) == ["USDE@spot", "sTAO@chain"], e)

w = fresh(); m, _ = quiet(w, D0, 2); now = m * 60000; coins = set(COINS)
a = w.notices(m, [("binance", "b/1", now - 9 * 3600_000, "Binance Will Delist C1 on 2027-01-22"), ("binance", "b/2", now - 60_000, "Binance Will Delist C2 on 2027-01-22")], coins); check("the first look at an exchange's notices only remembers them", a == [], a)
b = w.notices(m + 1, [("binance", "b/2", now, "Binance Will Delist C2 on 2027-01-22"), ("binance", "b/3", now, "Binance Will Delist C3, TAO on 2027-01-22"), ("binance", "b/0", now - 7 * 3600_000, "Binance Will Delist C4 on 2027-01-22"), ("okx", "o/1", now, "OKX will list C6 (Six) for spot trading")], coins)
check("a new one is an event for each of its coins; old ones and another exchange's first look are not", [(x["coin"], x["what"], x["exchange"]) for x in b] == [("C3", "delisting", "binance"), ("TAO", "delisting", "binance")], b)
w.minute(m + 1, table(), SP, CH); check("and is followed from the next minute", w.events[b[0]["id"]]["path"].get("0") or w.events[b[0]["id"]]["path"] == {}, w.events[b[0]["id"]])

w = fresh(); s = lambda ends, since={"BTC": 1}: {**venues.EMPTY, "ends": ends, "since": since}
a = w.endings(D0, {"binance": s({"C1": 1798700400000}), "gate": s({}, {})}); b = w.endings(D0 + 60, {"binance": s({"C1": 1798700400000, "C2": 1798700400000}), "gate": s({"C9": 1})})
check("a future that gets an end date is an event, the ones that already had one are not", a == [] and [(x["coin"], x["venue"], x["end"]) for x in b] == [("C2", "binance", "2026-12-31T07:00Z")], (a, b))

w = fresh(); m, _ = quiet(w, D0, 2); t = table(); t["okx"]["NEWC"] = [1.0, 1.001, 0.0, 1e6]; e = w.minute(m, t, SP, CH); check("a future seen for the first time", [(x["kind"], x["coin"], x["venue"]) for x in e] == [("new", "NEWC", "okx")], e)
t = table(); t["kraken"] = {c: [1, 1.001, 0, 1e6] for c in COINS}; e = w.minute(m + 1, t, SP, CH); check("an exchange's first answer is not a flood of new futures", [x for x in e if x["kind"] == "new"] == [], len(e))

# ---------- raw files, days, restarts ----------
names, blk = ["a|B", "c|D"], [(D0, [(0, 123.456, 1.4), (1, 1e-8, 400)]), (D0 + 1, [(1, 2.5, 0.2)])]; back = watch.unpack(watch.pack(names, blk))
check("a raw file comes back as it was: names, prices, half spreads up to 2.55%", back[0][0] == D0 and back[0][1][0][0] == "a|B" and abs(back[0][1][0][1] / 123.456 - 1) < 1e-6 and [r[2] for r in back[0][1]] == [1, 255] and back[1][1][0][0] == "c|D", back)
w = fresh(); m, _ = quiet(w, D0 + 1400, 45, at={("gate", "C7"): 100.8}); f = sorted(os.path.join(d, x) for d, _, y in os.walk(tmp + "/data/raw") for x in y); r = watch.unpack(open(f[0], "rb").read())
check("two raw files an hour, every exchange and coin in each minute", len(f) == 2 and f[0].endswith("2320.bin.gz") and len(r) == 10 and len(r[0][1]) == len(COINS) * 4 + 1, (f, len(r), len(r[0][1])))
d = json.load(open(tmp + "/public/days/" + watch.day_of(D0) + ".json"))["coins"]["C7"]; check("the day's gaps by coin when the day is over", d["minutes"] == 40 and d["over"] == [40, 40, 0, 0] and d["pairs"] and abs(d["funding"]["okx"] - 0.0024) < 1e-9, d)
m, e = quiet(w, m, 1, price={"C5": 90.0}); w.notices(m, [("binance", "b/1", m * 60000, "x")], coins); w.keep(); w2 = watch.Watch(LINKS)
check("a restart forgets nothing that matters", set(w2.events) == set(w.events) and w2.known == {"binance": {"b/1"}} and w2.seen == w.seen and w2.stat_day == w.stat_day and w2.quiet == w.quiet and w2.stat["C7"]["n"] == w.stat["C7"]["n"], (len(w2.events), w2.known))
i = e[0]["id"]; quiet(w2, m, 2); w2.minute(m + 11000, table(), SP, CH); done = [x for f in os.listdir(tmp + "/public/events") for x in json.load(open(tmp + "/public/events/" + f))]
check("after a week an event goes to that day's file; times we missed are empty, not guessed", [x["id"] for x in done] == [i] and i not in w2.events and done[0]["path"]["1440"] is None and not os.listdir(tmp + "/data/open"), done and done[0]["path"])
w.status(m, {"binance": {"ok": "x"}}); w.publish(m); check("health and events are published", json.load(open(tmp + "/public/status.json"))["coins"] == len(COINS) and json.load(open(tmp + "/public/events.json"))["steps"][-1] == 10080)

# ---------- the pool prices ----------
import time as _t
L = json.load(open(os.path.join(REPO, "watch", "links.json"))); check("links.json: every row has a name and what it stands for", all(l["name"] and l["of"] for k in ("spot", "chain") for l in L[k]) and all(l["id"].count(":") == 1 for l in L["chain"]))
venues.get = lambda url, **k: {"coins": {"ethereum:0x1": {"symbol": "wTAO", "price": 99.0, "timestamp": _t.time()}, "ethereum:0x2": {"symbol": "OTHER", "price": 5.0, "timestamp": _t.time()}, "ethereum:0x3": {"symbol": "OLDP", "price": 5.0, "timestamp": _t.time() - 7200}}}
c = watch.chain_prices({"chain": LINKS["chain"] + [{"name": "OLDP", "of": "$", "id": "ethereum:0x3"}]}); check("a pool price counts only with the right symbol and less than half an hour old", c == {"ethereum:0x1": 99.0}, c)

# ---------- a whole round of the service, every request a stand-in ----------
shutil.rmtree(tmp, ignore_errors=True); T0 = [D0 * 60 + 1.0]; rounds = []
NOTICES = {notices.TELEGRAM: page, venues.BYBIT + "announcements/index?locale=en-US&limit=20": {"result": {"list": [{"title": "Delisting of BTCUSDT Perpetual Contract", "url": "u1", "publishTime": int(T0[0] * 1000)}]}},
           venues.OKX + "support/announcements?page=1": {"data": [{"details": [{"title": "OKX to list perpetual for PEPE crypto", "url": "o1", "pTime": str(int(T0[0] * 1000))}]}]}}
def net(url, body=None, timeout=20, text=False):
    if url.startswith("https://coins.llama.fi"): return {"coins": {L["chain"][1]["id"].lower(): {"symbol": "WBTC", "price": 100000.0, "timestamp": T0[0]}}}
    if "bitget" in url and rounds: raise OSError("refused")
    return copy.deepcopy({**ANSWERS, **NOTICES}["xyz" if body and body.get("dex") == "xyz" else url])
def sleep(x):
    rounds.append(x); T0[0] += 60
    if len(rounds) == 1: NOTICES[venues.OKX + "support/announcements?page=1"]["data"][0]["details"].append({"title": "OKX will list BTC (Bitcoin) for spot trading", "url": "o2", "pTime": str(int(T0[0] * 1000))})
    if len(rounds) == 11: raise KeyboardInterrupt
venues.get = notices.get = net; real = watch.time; watch.time = type("T", (), {"time": staticmethod(lambda: T0[0]), "sleep": staticmethod(sleep)})
try: watch.main()
except KeyboardInterrupt: pass
watch.time = real; st = json.load(open(tmp + "/public/status.json")); ev = json.load(open(tmp + "/public/events.json"))["events"]
check("eleven rounds: every exchange answered, one that refuses is counted and left out", all(st["exchanges"][v].get("ok") for v in venues.FUTURES) and st["exchanges"]["bitget"]["failed"] == 10 and "refused" in st["exchanges"]["bitget"]["why"] and st["coins"] == 4, st)
check("a notice that comes while we watch is an event with its follow-up", [(e["coin"], e["what"], e["exchange"]) for e in ev if e["kind"] == "notice"] == [("BTC", "listing", "okx")] and list([e for e in ev if e["kind"] == "notice"][0]["path"]) == ["0", "1", "2", "3", "5"] and [e for e in ev if e["kind"] == "notice"][0]["path"]["0"]["late"] == 0, ev)
shutil.rmtree(tmp, ignore_errors=True); sys.exit(0 if ok else 1)
