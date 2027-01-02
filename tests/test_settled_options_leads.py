#!/usr/bin/env python3
"""past/settled.py, options.py, leads.py and holders/recorder.py (2027-01-02).
Run: python3 tests/test_settled_options_leads.py   No network: every answer is a stand-in in the shape the venues document, and everything is written to a temp folder."""
import datetime as dt, gzip, json, os, shutil, sys, tempfile, time, urllib.parse
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path[:0] = [os.path.join(REPO, "past"), os.path.join(REPO, "holders")]
tmp = tempfile.mkdtemp(); os.environ.update({"PAST_DATA": tmp + "/data", "PAST_PUBLIC": tmp + "/public", "HOLDERS_DATA": tmp + "/hdata", "HOLDERS_PUBLIC": tmp + "/hpublic", "HOLDERS_TRADERS": tmp + "/traders.json"})
import leads, options, recorder, settled
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)
Z = lambda p: json.loads(gzip.open(p).read()); T = lambda *a: int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp()); iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
asked = []
def split(url): u = urllib.parse.urlsplit(url); return u.netloc + u.path, {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}

# ---------- settled prediction markets ----------
check("times in every form the two use", settled.when("2026-11-06T15:12:02Z") == settled.when("2026-11-06 15:12:02+00") == settled.when("2026-11-06T15:12:02.123456Z") == T(2026, 11, 6, 15, 12, 2) and settled.when("") is None and settled.when("soon") is None)
m = settled.mondays(T(2026, 12, 7, 12), T(2026, 12, 28, 12)); check("Mondays at noon, strictly inside", m == [T(2026, 12, 14, 12), T(2026, 12, 21, 12)], m)
check("the last price known at the time, never a later one", settled.at([(10, "a"), (20, "b")], [5, 10, 19, 20, 99]) == [None, "a", "a", "b", "b"])
O = T(2026, 10, 1); mk = lambda n, days=40, vol="5000.00", res="no", **k: {"ticker": n, "event_ticker": n.rsplit("-", 1)[0], "title": "Will it?", "yes_sub_title": "Above 3", "open_time": iso(O), "close_time": iso(O + days * 86400), "expected_expiration_time": iso(O + 30 * 86400), "result": res, "volume_fp": vol, **k}
OLD, NEW = [[mk("KXA-1-X"), mk("KXA-1-SHORT", days=5)], [mk("KXA-2-THIN", vol="900.00"), mk("KXB-1-Y", res="yes"), mk("KXB-2-S", res="scalar", settlement_value_dollars="0.2500")]], [[mk("KXA-3-Z", days=60)]]
candle = lambda d, b, a, live: {"end_period_ts": O + d * 86400, "yes_bid": {("close_dollars" if live else "close"): b}, "yes_ask": {("close_dollars" if live else "close"): a}}
broken = {"KXB-1-Y"}
def kalshi(url, body=None, pause=0, tries=0):
    p, a = split(url); asked.append((p, a))
    if p.endswith("/series"): return {"series": [{"ticker": "KXA", "category": "Economics", "title": "A"}, {"ticker": "KXB", "category": "Politics", "title": "B"}, {"ticker": "KXGAME", "category": "Sports", "title": "Games"}]}
    mine = lambda L: [m for m in L if m["ticker"].startswith(a["series_ticker"] + "-")]
    if p.endswith("/historical/markets") and a["series_ticker"] == "KXGAME": return {"markets": [mk(f"KXGAME-{i}", days=1) for i in range(300)], "cursor": "more"}
    if p.endswith("/historical/markets"): L = mine(OLD[0] + OLD[1]); i = int(a.get("cursor") or 0); return {"markets": L[i:i + 2], "cursor": str(i + 2) if i + 2 < len(L) else ""}
    if p.endswith("/v2/markets"): return {"markets": mine(NEW[0] if "min_settled_ts" not in a or LATER is None else LATER), "cursor": ""}
    if "candlesticks" in p:
        n = p.split("/")[-2]; live = "/series/" in p
        if n in broken: raise OSError("down")
        if live != (n == "KXA-3-Z" or n == "KXA-9-N"): return None                       # each market is in one of the two places only
        return {"candlesticks": [candle(3, "0.0400", "0.0600", live), candle(20, "0.0100", "0.0200", live)]}
    raise AssertionError(url)
LATER = None; settled.ask = kalshi; said = []; r = settled.run("kalshi", said.append); D = Z(tmp + "/public/settled/kalshi-2026.json.gz"); rows = {x[0]: dict(zip(D["cols"], x)) for x in D["rows"]}
check("open eight days or more, really traded, settled: the others are left out", set(rows) == {"KXA-1-X", "KXB-2-S", "KXA-3-Z"}, set(rows))
check("a series of short games is left after its newest page", len([1 for p, a in asked if a.get("series_ticker") == "KXGAME" and "historical" in p]) == 1)
x = rows["KXA-1-X"]; ms = settled.mondays(O, O + 40 * 86400); check("bid and ask of every Monday, as they were known then", x["first_monday"] == ms[0] and x["prices"] == [[40, 60] if O + 3 * 86400 <= t < O + 20 * 86400 else [10, 20] if t >= O + 20 * 86400 else None for t in ms] and x["prices"][-1] == [10, 20], x)
check("result, category, text and the announced end", x["result"] == 0 and rows["KXB-2-S"]["result"] == .25 and x["category"] == "Economics" and x["text"] == "Will it? | Above 3" and x["planned_end"] == O + 30 * 86400)
n = len(asked); broken.clear(); settled.run("kalshi", said.append); check("read this week already: nothing is asked", len(asked) == n)
st = json.load(open(tmp + "/data/settled/kalshi/state.json")); st["done_at"] = 0; json.dump(st, open(tmp + "/data/settled/kalshi/state.json", "w")); LATER = [mk("KXA-9-N")]; asked.clear(); settled.run("kalshi", said.append); D = Z(tmp + "/public/settled/kalshi-2026.json.gz")
check("a week later: the archive isn't read again, what failed is tried again, what is new comes in", not any(p.endswith("/historical/markets") for p, _ in asked) and {"KXB-1-Y", "KXA-9-N"} <= {r[0] for r in D["rows"]} and len(D["rows"]) == 5, [r[0] for r in D["rows"]])
pm = lambda i, **k: {"id": i, "question": f"Q{i}?", "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]', "clobTokenIds": f'["t{i}", "n{i}"]', "startDate": iso(O), "endDate": iso(O + 90 * 86400), "closedTime": "2026-11-20 10:00:00+00", "volumeNum": 50_000.0, "events": [{"slug": "ev"}], "tags": [{"slug": "crypto"}], **k}
def poly(url, body=None, pause=0, tries=0):
    p, a = split(url); asked.append((p, a))
    if p.endswith("/keyset"): return {"markets": [pm("1"), pm("2", volumeNum=200)], "next_cursor": "c"} if "after_cursor" not in a else {"markets": [pm("3", outcomePrices='["0.5", "0.5"]'), pm("4", outcomePrices="")], "next_cursor": None}
    return {"data": [{"timestamp": O + 86400 * 2, "price": .03, "resolution_seconds": 43200}], "pagination": {"next_cursor": "n"}} if "cursor" not in a else {"data": [{"timestamp": O + 86400 * 30, "price": .6, "resolution_seconds": 43200}, {"timestamp": O + 86400 * 50, "price": 1, "resolution_seconds": 0}], "pagination": {"next_cursor": None}}
settled.ask = poly; settled.run("polymarket", said.append); D = Z(tmp + "/public/settled/polymarket-2026.json.gz"); rows = {x[0]: dict(zip(D["cols"], x)) for x in D["rows"]}
check("Polymarket: both pages, both price pages, the payout isn't a price", set(rows) == {"1", "3"} and rows["1"]["result"] == 1 and rows["3"]["result"] == .5 and rows["1"]["prices"][0] == [30] and rows["1"]["prices"][-1] == [600] and rows["1"]["category"] == "crypto", rows)
check("a file says when every market had its turn", D["complete"] is True)
sf = tmp + "/data/settled/polymarket/state.json"; st = json.load(open(sf)); st.pop("marked"); json.dump(st, open(sf, "w")); f = tmp + "/public/settled/polymarket-2026.json.gz"; old = Z(f); old["complete"] = False; open(f, "wb").write(gzip.compress(json.dumps(old).encode()))
n = len(asked); settled.run("polymarket", said.append); check("finished before the files said so: written once more, nothing is asked", Z(f)["complete"] is True and len(asked) == n and Z(f)["rows"] == D["rows"])
half = {"n": 0}
def stops(): half["n"] += 1; return half["n"] > 2
shutil.rmtree(tmp + "/data/settled/polymarket"); check("stopped half way it says so, and a restart finishes", settled.run("polymarket", said.append, stops) == 1 and settled.run("polymarket", said.append) == 0 and len(Z(tmp + "/public/settled/polymarket-2026.json.gz")["rows"]) == 2)

# ---------- options ----------
options.FIRST = dt.date(2021, 1, 1); F = options.ms(dt.date(2021, 1, 1)); tr = lambda i, t, way, px, n, o="BTC-8JAN21-40000-C", **k: {"trade_id": str(i), "timestamp": F + t, "direction": way, "price": px, "amount": n, "instrument_name": o, "iv": 80.0, "mark_price": .02, "index_price": 29000.0, **k}
DAYT = [tr(1, 0, "sell", .01, 1), tr(2, 5, "sell", .02, 3), tr(3, 5, "buy", .03, 2), tr(4, 9, "sell", .5, 10, block_trade_id="b"), tr(5, 20, "buy", .001, 1, "BTC-8JAN21-20000-P"), tr(6, options.DAY, "buy", 9, 9)]
def deribit(url, body=None, pause=0, tries=0):
    p, a = split(url); asked.append((p, a))
    if p.endswith("delivery_prices"): return {"result": {"data": [{"date": "2021-01-08", "delivery_price": 40000.5}], "records_total": 1}}
    t = [x for x in DAYT if int(a["start_timestamp"]) <= x["timestamp"] <= int(a["end_timestamp"])] if a["currency"] == "BTC" and int(a["start_timestamp"]) < F + 2 * options.DAY else []; return {"result": {"trades": t[:3], "has_more": len(t) > 3}}
options.ask = deribit; check("the Fridays", options.fridays(F + options.DAY) == [] and len(options.fridays(F + 16 * options.DAY)) == 3 and all(d.weekday() == 4 for d in options.fridays(F + 99 * options.DAY)))
check("all pages, each trade once, none from after the 24 hours", [t["trade_id"] for t in options.trades("BTC", F, F + options.DAY)] == ["1", "2", "3", "4", "5"])
options.run(said.append, now=F + 2 * options.DAY); D = Z(tmp + "/public/options/BTC-2021.json.gz"); rows = {r[0]: dict(zip(D["cols"], r)) for r in D["days"]["2021-01-01"]}; x = rows["BTC-8JAN21-40000-C"]
check("what sellers got and what buyers paid, by size, without the block trade", x["sold"] == 4 and abs(x["sold_price"] - .0175) < 1e-9 and x["bought_price"] == .03 and x["amount"] == 16 and rows["BTC-8JAN21-20000-P"]["sold_price"] is None, x)
check("an empty day is asked again, not taken for a day without trades", not os.path.exists(tmp + "/data/options/ETH/2021-01-01.json.gz") and json.load(open(tmp + "/public/options/delivery.json"))["BTC"] == {"2021-01-08": 40000.5})

# ---------- lead traders ----------
pos = lambda i, **k: {"subPosId": str(i), "instId": "BTC-USDT-SWAP", "posSide": "long", "lever": "20", "openTime": str(1000 + i), "closeTime": str(2000 + i), "openAvgPx": "100", "closeAvgPx": "90", "margin": "50", "pnlRatio": "-0.5", "subPos": "3", **k}
HIS = {"SECRETCODE": [pos(i) for i in range(249, 0, -1)], "OTHER": [pos(900, posSide="net", subPos="-2")]}
def okx(url, body=None, pause=0, tries=0):
    p, a = split(url); asked.append((p, a))
    if p.endswith("public-lead-traders"): return {"data": [{"ranks": [{"uniqueCode": c, "nickName": "Joe", "leadDays": "300", "pnlRatio": "0.4", "aum": "1000", "copyTraderNum": "7"} for c in HIS]}]}
    L = HIS[a["uniqueCode"]]; i = next((k + 1 for k, x in enumerate(L) if x["subPosId"] == a.get("after")), 0); return {"data": L[i:i + 100]}
leads.ask = okx; leads.run(said.append); D = Z(tmp + "/public/leads/okx.json.gz"); check("every closed position over three pages, a net one by its sign", len(D["rows"]) == 250 and [r for r in D["rows"] if r[4] == 1900][0][2] == "short" and D["rows"][0][3] == 20 and D["rows"][0][9] == -.5, D["rows"][:1])
check("numbers, no codes and no names in the public file", "SECRET" not in json.dumps(D) and "Joe" not in json.dumps(D) and {t["trader"] for t in D["traders"]} == {1, 2})
s_ = json.load(open(tmp + "/data/leads/state.json")); s_["done_at"] = 0; json.dump(s_, open(tmp + "/data/leads/state.json", "w")); HIS["SECRETCODE"].insert(0, pos(300)); del HIS["OTHER"]; asked.clear(); leads.run(said.append); D = Z(tmp + "/public/leads/okx.json.gz")
check("a week later only the newest page is read, and who stopped leading stays in", len(D["rows"]) == 251 and len([1 for p, _ in asked if p.endswith("history")]) == 1 and len(D["traders"]) == 2)

# ---------- what they hold ----------
A = lambda i: "0x" + f"{i:040x}"; json.dump({"traders": [{"address": A(1).upper().replace("0X", "0x")}], "watched": [{"address": A(2)}]}, open(tmp + "/traders.json", "w"))
BOARD = {"leaderboardRows": [{"ethAddress": A(i), "accountValue": str(v), "windowPerformances": [["day", {}], ["month", {"pnl": str(p), "vlm": str(vol)}]]} for i, v, p, vol in [(1, 1e6, 9e5, 1e7), (2, 1e5, -5e4, 1e7), (3, 5e4, -4e4, 1e7), (4, 1e4, -9e4, 1e7), (5, 3e4, -10, 0), (6, 2e4, 50, 5e6), (7, 2e4, 50, 5e5)]]}
held = {A(1): [["BTC", "0.5", "50000", "3", "100"]], A(3): [["BTC", "-1", "100000", "40", "-20"], ["ETH", "2", "6000", "10", "5"]]}
def hl(url, body=None, tries=0): return json.dumps(BOARD, indent=1) if "leaderboard" in url else {"assetPositions": [{"position": {"coin": c, "szi": s, "positionValue": v, "leverage": {"value": l}, "unrealizedPnl": g}} for c, s, v, l, g in held.get(body["user"], [])]}
recorder.ask = hl; now = T(2027, 1, 2, 10, 6); recorder.hour(now, 0); G = json.load(open(tmp + "/hdata/groups-2027-01.json"))["who"]
check("three groups: winners first, then the biggest losses over $20,000, then busy ones", G == {A(1): "winners", A(2): "winners", A(3): "losers", A(5): "losers", A(4): "busy", A(6): "busy"}, G)
D = Z(tmp + "/hpublic/2027-01-02.json.gz"); rows = {(r[1], r[2]): dict(zip(D["cols"], r)) for r in D["rows"]}; check("sums by hour, group and coin", rows[("losers", "BTC")]["dollars_short"] == 100000 and rows[("losers", "BTC")]["short"] == 1 and rows[("winners", "BTC")]["dollars_long"] == 50000 and rows[("losers", "ETH")]["leverage_long"] == 10 and D["accounts"]["2027-01-02T10:00Z"] == {"winners": 2, "losers": 2, "busy": 2}, rows)
check("no address in anything public", "0x0" not in json.dumps(D) and "0x0" not in open(tmp + "/hpublic/status.json").read())
recorder.hour(now + 60, 0); check("the same hour again replaces it", len(Z(tmp + "/hpublic/2027-01-02.json.gz")["rows"]) == len(D["rows"])); BOARD["leaderboardRows"] = []; recorder.hour(T(2027, 2, 1, 0, 6), 0)
check("a new month picks new groups and keeps following the old ones", json.load(open(tmp + "/hdata/groups-2027-02.json"))["who"] == {A(1): "winners", A(2): "winners"} and Z(tmp + "/hpublic/2027-02-01.json.gz")["accounts"]["2027-02-01T00:00Z"]["losers"] == 2)
shutil.rmtree(tmp); print("all good" if ok else "FAILED"); sys.exit(0 if ok else 1)
