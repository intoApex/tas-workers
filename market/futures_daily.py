#!/usr/bin/env python3
"""One file a day with every Binance USDT perpetual (2026-12-30): its own candle, the spot candle of the same coin, and the funding
its holders paid that day. Public market data only.

Why it runs here: Binance publishes funding files once a month and its futures API refuses US servers, where GitHub's runners are.
This server is in Frankfurt. The site's paper records of strategies that hold many coins at once are worked out from these files.

  days/<YYYY-MM-DD>.json  {"day", "made_at", "perp": {SYM: [open, high, low, close, dollars traded]}, "spot": {...}, "funding": {SYM: sum}}
                          funding: the day's rates added up, as a fraction. A long pays a positive number, a short receives it.
  coins.json              {SYM: first day its spot pair traded}, "2020-01-01" when it is older than that
  status.json             last run, last day, what went wrong

Since 2026-12-31 a second start (MARKET_KIND=TRADIFI_PERPETUAL, its own folders) does the same for Binance's futures on stocks, funds,
metals and energy: market/stocks/days/<day>.json, without "spot", which they don't have there. The coins' files are as before.

A day is written once, after it has ended, and never changed. deploy.sh starts this every ten minutes until yesterday's file is there;
each start works for at most BUDGET seconds, so the first run, which reads back to FIRST_DAY, takes a few of them and never holds up a
deploy. Standard library only, no keys.
"""
import concurrent.futures as cf, datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request

DATA = os.environ.get("MARKET_DATA", "/srv/tas/data/market")
PUB = os.environ.get("MARKET_PUBLIC", "/srv/tas/public/market")
KIND = os.environ.get("MARKET_KIND", "PERPETUAL"); COINS = KIND == "PERPETUAL"      # Binance's own name for the kind of future
FIRST_DAY = os.environ.get("MARKET_FIRST_DAY", "2026-06-15")
BUDGET = float(os.environ.get("MARKET_BUDGET", "240"))
FUNDING_PAUSE = float(os.environ.get("MARKET_FUNDING_PAUSE", "0.7"))   # Binance allows 500 funding requests per 5 minutes
UA = {"User-Agent": "TradingAgentStack-workers/1.0 (+https://tradingagentstack.com/about/; public data, once a day)", "Accept": "application/json"}
FAPI, SPOT = "https://fapi.binance.com/fapi/v1/", "https://data-api.binance.vision/api/v3/"
DAY = 86_400_000
ms = lambda day: int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
iso = lambda t: dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).date().isoformat()


class Busy(Exception): pass     # Binance asks for a pause: stop now, the next start goes on


def get(url, **q):
    try:
        with urllib.request.urlopen(urllib.request.Request(url + ("?" + urllib.parse.urlencode(q) if q else ""), headers=UA), timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (418, 429): raise Busy(f"{e.code} from {url}")
        if e.code == 400: return None                       # no such pair
        raise


def load(path, default):
    try: return json.load(open(path))
    except Exception: return default


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f: json.dump(obj, f, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def days_between(a, b):
    return [iso(t) for t in range(ms(a), ms(b) + 1, DAY)]


def candles(base, sym, first, last):
    """{day: [open, high, low, close, dollars traded]} for ended days, or None when there is no such pair."""
    rows = get(base + "klines", symbol=sym, interval="1d", startTime=ms(first), endTime=ms(last) + DAY - 1, limit=len(days_between(first, last)) + 1)  # a short list costs less of Binance's allowance
    return None if rows is None else {iso(r[0]): [float(r[1]), float(r[2]), float(r[3]), float(r[4]), round(float(r[7]))] for r in rows if iso(r[0]) <= last}


def funding(day):
    """{SYM: the day's funding rates added up}. All pairs come in one list, a few hours at a time; a full list is asked for again in halves.
    A payment is stamped a few milliseconds after the hour, so the one at midnight belongs to the day that starts."""
    out, todo = {}, [(ms(day) + h * 3_600_000, ms(day) + (h + 4) * 3_600_000 - 1) for h in range(0, 24, 4)]
    while todo:
        a, b = todo.pop()
        rows = get(FAPI + "fundingRate", startTime=a, endTime=b, limit=1000) or []
        time.sleep(FUNDING_PAUSE)
        if len(rows) >= 1000:
            if b - a < 2000: raise RuntimeError(f"more than 1,000 funding rates at once on {day}")
            todo += [(a, (a + b) // 2), ((a + b) // 2 + 1, b)]; continue
        for r in rows:
            if r["symbol"].endswith("USDT"): out[r["symbol"]] = out.get(r["symbol"], 0.0) + float(r["fundingRate"])
    return {k: round(v, 10) for k, v in sorted(out.items())}


def main(now=None):
    t0 = time.time(); left = lambda: BUDGET - (time.time() - t0)
    now = now or dt.datetime.now(dt.timezone.utc); last = (now.date() - dt.timedelta(days=1)).isoformat(); trouble = []
    want = [d for d in days_between(FIRST_DAY, last) if not os.path.exists(os.path.join(PUB, "days", d + ".json"))]
    if not want: return 0
    done = f"{want[0]} to {last}"; st = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        info = get(FAPI + "exchangeInfo"); syms = sorted(s["symbol"] for s in info["symbols"] if s.get("contractType") == KIND and s.get("quoteAsset") == "USDT" and s["symbol"].isascii())
        known = load(os.path.join(DATA, "pairs.json"), []); syms = sorted(set(syms) | set(known)); save(os.path.join(DATA, "pairs.json"), syms)
        first = load(os.path.join(DATA, "first.json"), {})
        def one(sym):
            """This pair's rows for the days still missing. Kept on disk, so the next start goes on where this one stopped."""
            if left() < 20: return "later"
            p = os.path.join(DATA, "pair", sym + ".json"); c = load(p, {"perp": {}, "spot": {}, "upto": None})
            if c["upto"] and c["upto"] >= last: return "ok"
            a = max(want[0], c["upto"] or want[0])
            for kind, base in (("perp", FAPI), ("spot", SPOT))[:2 if COINS else 1]:
                got = candles(base, sym, a, last)
                if got: c[kind].update(got)
            if COINS and not first.get(sym):   # asked again every day until there is a spot pair
                r = get(SPOT + "klines", symbol=sym, interval="1d", startTime=ms("2020-01-01"), limit=1); first[sym] = iso(r[0][0]) if r else None
            keep = days_between(want[0], last)[0]; c = {"perp": {d: v for d, v in c["perp"].items() if d >= keep}, "spot": {d: v for d, v in c["spot"].items() if d >= keep}, "upto": last}
            save(p, c); return "ok"
        later = 0
        with cf.ThreadPoolExecutor(4) as pool:
            for sym, f in [(s, pool.submit(one, s)) for s in syms]:
                try: later += f.result() == "later"
                except Busy: raise
                except Exception as e: trouble.append(f"{sym}: {e!r}"[:120])
        save(os.path.join(DATA, "first.json"), first)
        if later: raise Busy(f"{later} pairs left for the next start")
        if len(trouble) > len(syms) * 0.02: raise RuntimeError(f"{len(trouble)} of {len(syms)} pairs could not be read: {trouble[:3]}")
        C = {s: load(os.path.join(DATA, "pair", s + ".json"), {"perp": {}, "spot": {}}) for s in syms}
        for d in reversed(want):                             # yesterday first: it is the one that somebody waits for
            if left() < 15: raise Busy("more days left for the next start")
            f = funding(d); perp = {s: C[s]["perp"][d] for s in syms if d in C[s]["perp"]}; spot = {s: C[s]["spot"][d] for s in syms if d in C[s]["spot"]}
            if not COINS: f = {s: v for s, v in f.items() if s in perp}
            if COINS and not ("BTCUSDT" in perp and "BTCUSDT" in spot and "BTCUSDT" in f) or len(f) < 0.8 * len(perp): raise RuntimeError(f"{d} is not complete: {len(perp)} futures, {len(spot)} spot, {len(f)} with funding")
            save(os.path.join(PUB, "days", d + ".json"), {"day": d, "made_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "perp": perp, "spot": spot, "funding": f})
        if COINS: save(os.path.join(PUB, "coins.json"), {k: v for k, v in sorted(first.items()) if v})
        for s in syms: C[s]["perp"] = C[s]["spot"] = {}       # the day files have it all; the next run starts from here
        for s in syms: save(os.path.join(DATA, "pair", s + ".json"), {"perp": {}, "spot": {}, "upto": last})
        st["state"] = "ok"
    except Busy as e: st["state"] = "goes on"; st["why"] = str(e)
    except Exception as e: st["state"] = "failed"; st["why"] = repr(e)[:300]
    have = sorted(f[:-5] for f in os.listdir(os.path.join(PUB, "days"))) if os.path.isdir(os.path.join(PUB, "days")) else []
    st.update(asked_for=done, last_day=have[-1] if have else None, first_day=have[0] if have else None, days=len(have), seconds=round(time.time() - t0), pairs_not_read=trouble[:20])
    save(os.path.join(PUB, "status.json"), st); print(json.dumps(st)); return 0


if __name__ == "__main__": sys.exit(main())
