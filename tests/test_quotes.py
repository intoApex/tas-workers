#!/usr/bin/env python3
"""quotes/recorder.py (2027-01-02).
Run: python3 tests/test_quotes.py   No network: every answer is a stand-in in the shape the venues document, and everything is written to a temp folder."""
import datetime as dt, gzip, json, os, shutil, sys, tempfile, urllib.parse
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, os.path.join(REPO, "quotes"))
tmp = tempfile.mkdtemp(); os.environ.update({"QUOTES_DATA": tmp + "/data", "QUOTES_PUBLIC": tmp + "/public"})
import recorder as R
ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)
Z = lambda p: json.loads(gzip.open(p).read()); day = lambda n: (dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(n)).strftime("%Y-%m-%dT%H:%M:%SZ")
split = lambda url: (url.split("?")[0], {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()})

lv = lambda *x: [{"price": str(p), "size": str(n)} for p, n in x]
check("$100 of Yes walks up the offers", R.dollars(lv((.30, 1000), (.20, 100), (.25, 200)), "yes") == round(1000 * 100 / (100 + 200 + 30 / .30)), R.dollars(lv((.30, 1000), (.20, 100), (.25, 200)), "yes"))
check("$100 of No is sold to the best bids for Yes", R.dollars(lv((.05, 50), (.10, 10_000)), "no") == 900 and R.dollars(lv((.10, 20)), "no") is None and R.dollars([], "no") is None and R.dollars(None, "yes") is None)

pm = lambda i, bid=.1, ask=.12, **k: {"id": i, "question": f"Q{i}?", "outcomes": '["Yes", "No"]', "clobTokenIds": f'["t{i}", "n{i}"]', "startDate": day(0), "endDate": day(60), "bestBid": bid, "bestAsk": ask, "lastTradePrice": .11, "volumeNum": 1234.5,
      "liquidityNum": 99, "enableOrderBook": True, "acceptingOrders": True, "events": [{"slug": "ev-" + i, "tags": [{"slug": "world"}]}], "feesEnabled": False, **k}
PAGES = [[pm("1"), pm("2", endDate=day(5)), pm("3", bid=0, ask=1), pm("4", enableOrderBook=False)], [pm("5", bid=None, ask=.02, endDate=None, feesEnabled=True, feeSchedule={"rate": .04, "exponent": 1}, outcomes='["Up", "Down"]'), pm("6"), pm("7", acceptingOrders=False)]]
ks = lambda t, b="0.0300", a="0.0500", days=40, **k: {"ticker": t, "event_ticker": t.rsplit("-", 1)[0], "title": "Will it?", "yes_sub_title": "Above 3", "open_time": day(0), "expected_expiration_time": day(days), "yes_bid_dollars": b, "yes_ask_dollars": a,
      "last_price_dollars": "0.0400", "volume_fp": "12.00", "open_interest_fp": "7.00", "yes_ask_size_fp": "25.00", "yes_bid_size_fp": "300.00", **k}
asked, broken = [], set()
def answer(url, body=None, pause=0, tries=0):
    p, a = split(url); asked.append((p, a, body))
    if any(x in p for x in broken): raise OSError("down")
    if p.endswith("/keyset"): i = int(a.get("after_cursor", 0)); return {"markets": PAGES[i], "next_cursor": str(i + 1) if i + 1 < len(PAGES) else None}
    if p.endswith("/books"):
        if len(body) > 2 or {"token_id": "t6"} in body: return None                      # refused: too many, or one it doesn't know
        return [{"asset_id": x["token_id"], "bids": lv((.10, 50), (.09, 5000)), "asks": lv((.12, 5000))} for x in body]
    if p.endswith("/series"): return {"series": [{"ticker": "KXA", "category": "Economics"}]}
    if p.endswith("/markets"): return {"markets": [ks("KXA-1-X"), ks("KXA-1-GAME", days=2)], "cursor": "c"} if "cursor" not in a else {"markets": [ks("KXA-2-DEAD", "0.0000", "1.0000"), ks("KXA-2-Y", "0.0000", "0.0100")], "cursor": ""}
    raise AssertionError(url)
R.ask = answer; check("a snapshot of both", R.snapshot("2027-01-04") is True); D = Z(tmp + "/public/2027-01-04.json.gz"); P, K = D["polymarket"], D["kalshi"]
rows = {r[0]: dict(zip(P["cols"], r)) for r in P["rows"]}; new = {r[0]: dict(zip(P["new_cols"], r)) for r in P["new"]}
check("open, tradable, made for eight days or more, with a bid or an offer", set(rows) == {"1", "5", "6"} and P["read"] == 7 and P["no_quotes"] == 1, (set(rows), P["read"], P["no_quotes"]))
check("prices in tenths of a cent, nothing bid is 0", (rows["1"]["bid"], rows["1"]["ask"], rows["1"]["last"]) == (100, 120, 110) and (rows["5"]["bid"], rows["5"]["ask"]) == (0, 20))
no = round(1000 * 100 / (50 + (100 - 50 * .9) / .91)); check("what $100 pays, from the book of Yes", rows["1"]["yes100"] == 120 and rows["1"]["no100"] == no, (rows["1"], no))
check("one unknown market doesn't cost the others their books", rows["6"]["yes100"] is None and rows["5"]["yes100"] == 120)
check("the event, the kind, the question, the dates and the fee", new["5"] == {"id": "5", "group": "ev-5", "category": "world", "text": "Q5? | Up", "opened": R.when(day(0)), "planned_end": None, "fee": [.04, 1]} and new["1"]["fee"] is None and new["1"]["planned_end"] == R.when(day(60)), new["5"])
kr = {r[0]: dict(zip(K["cols"], r)) for r in K["rows"]}; check("Kalshi: both pages, games and dead markets left out, sizes at the best price", set(kr) == {"KXA-1-X", "KXA-2-Y"} and kr["KXA-1-X"] == {"id": "KXA-1-X", "bid": 30, "ask": 50, "last": 40, "volume": 12, "open_interest": 7, "yes_size": 25, "no_size": 300}
      and K["new"][0][:4] == ["KXA-1-X", "KXA-1", "Economics", "Will it? | Above 3"] and K["no_quotes"] == 1, kr)
PAGES[1].append(pm("8")); R.snapshot("2027-01-05"); D = Z(tmp + "/public/2027-01-05.json.gz"); check("the next day only new markets are described again", [m[0] for m in D["polymarket"]["new"]] == ["8"] and len(D["polymarket"]["rows"]) == 4 and D["kalshi"]["new"] == [])
broken.add("gamma"); r = R.snapshot("2027-01-06"); D = Z(tmp + "/public/2027-01-06.json.gz"); S = json.load(open(tmp + "/public/status.json"))
check("one venue down: the other one's file is there, and the status says it", r and "polymarket" not in D and len(D["kalshi"]["rows"]) == 2 and "polymarket not read" in S["is"] and S["day"] == "2027-01-06", S)
broken.add("kalshi"); check("both down: no file, tried again", R.snapshot("2027-01-07") is False and not os.path.exists(tmp + "/public/2027-01-07.json.gz")); broken.clear()
n = len([1 for p, a, b in asked if p.endswith("/books")]); R.AT_ONCE = 1; PAGES[:] = [[pm(str(i)) for i in range(100, 400)]]; old = answer
def refuses(url, body=None, pause=0, tries=0):
    if url.endswith("/books"): asked.append((url, {}, body)); return None
    return old(url, body, pause, tries)
R.ask, R.AT_ONCE = refuses, 100; asked.clear(); R.snapshot("2027-01-08"); check("books that always refuse are given up, not asked one by one for hours", len([1 for p, a, b in asked if p.endswith("/books")]) == 2 * 3 + 60, len([1 for p, a, b in asked if p.endswith("/books")]))
shutil.rmtree(tmp); print("ALL OK" if ok else "FAILED"); sys.exit(0 if ok else 1)
