#!/usr/bin/env python3
"""What holders of every future paid, and its daily prices, as far back as each exchange gives them (2026-12-31): Bybit, Gate, Hyperliquid
and trade.xyz, Hyperliquid's market for stocks, metals and energy. Binance's are published as files and kept by market/futures_daily.py. With these, a trade that is short on one exchange and long on another can be
tested on years instead of waiting for them. From December 31, 2026 on the watcher (watch/) records them all by the minute.

  /data/<exchange>/<coin>.json                 {"paid": [[ms, rate]], "days": {day: [open, high, low, close, dollars]}, "at"}
  /public/past/funding-<exchange>.json.gz      {"exchange", "note", "coins": {coin: {"from": day, "paid": [...], "open": [...], "dollars": [...]}}}
                                               paid: the day's rates added up, payments after its midnight up to and including the next one
Coins an exchange has taken off are missing where it no longer lists them (Hyperliquid keeps them in its list). Standard library only, no keys.
"""
import datetime as dt, gzip, json, os, sys, time, urllib.error, urllib.parse, urllib.request

DATA, PUB = os.environ.get("PAST_DATA", "/data"), os.environ.get("PAST_PUBLIC", "/public/past")
UA = {"User-Agent": "TradingAgentStack-workers/1.0 (+https://tradingagentstack.com/about/; public data)", "Accept": "application/json", "Content-Type": "application/json"}
DAY = 86_400_000
iso = lambda t: dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).date().isoformat()


def ask(url, body=None, pause=0.25, tries=6):
    """One polite request: a pause after every answer, a longer one when the exchange asks for it. None when the coin is unknown there."""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA, data=json.dumps(body).encode() if body else None), timeout=40) as r: x = json.loads(r.read())
            time.sleep(pause); return x
        except urllib.error.HTTPError as e:
            if e.code in (400, 404): return None
            if i == tries - 1: raise
            time.sleep((60 if e.code in (403, 418, 429) else 8) * (i + 1))
        except Exception:
            if i == tries - 1: raise
            time.sleep(8 * (i + 1))


# Each exchange: coins() -> [name]; paid(name, since ms) -> [[ms, rate]], all after since; days(name) -> {day: [open, high, low, close, dollars]}
class Bybit:
    U = "https://api.bybit.com/v5/market/"
    def coins(s):
        out, cur = [], ""
        while True:
            r = ask(s.U + "instruments-info?" + urllib.parse.urlencode({"category": "linear", "limit": 1000, **({"cursor": cur} if cur else {})}))["result"]
            out += [x["symbol"] for x in r["list"] if x.get("contractType") == "LinearPerpetual" and x["symbol"].endswith("USDT")]; cur = r.get("nextPageCursor")
            if not cur: return sorted(set(out))
    def paid(s, c, since):
        out, end = {}, int(time.time() * 1000)
        while True:
            r = ask(s.U + "funding/history?" + urllib.parse.urlencode({"category": "linear", "symbol": c, "limit": 200, "endTime": end})); L = (r or {}).get("result", {}).get("list") or []
            for x in L: out[int(x["fundingRateTimestamp"])] = float(x["fundingRate"])
            if len(L) < 200 or min(int(x["fundingRateTimestamp"]) for x in L) <= since: return [[t, v] for t, v in sorted(out.items()) if t > since]
            end = min(int(x["fundingRateTimestamp"]) for x in L) - 1
    def days(s, c):
        out, end = {}, int(time.time() * 1000)
        while True:
            r = ask(s.U + "kline?" + urllib.parse.urlencode({"category": "linear", "symbol": c, "interval": "D", "limit": 1000, "end": end})); L = (r or {}).get("result", {}).get("list") or []
            for x in L: out[iso(int(x[0]))] = [float(x[1]), float(x[2]), float(x[3]), float(x[4]), round(float(x[6]))]
            if len(L) < 1000: return out
            end = min(int(x[0]) for x in L) - 1


class Gate:
    U = "https://api.gateio.ws/api/v4/futures/usdt/"
    def coins(s): return sorted(x["name"] for x in ask(s.U + "contracts") if x["name"].endswith("_USDT"))
    def paid(s, c, since):
        out, end = {}, int(time.time())
        while True:
            L = ask(s.U + "funding_rate?" + urllib.parse.urlencode({"contract": c, "limit": 1000, "from": since // 1000 + 1, "to": end})) or []
            for x in L: out[int(x["t"]) * 1000] = float(x["r"])
            if len(L) < 1000 or min(int(x["t"]) for x in L) * 1000 <= since: return [[t, v] for t, v in sorted(out.items()) if t > since]
            end = min(int(x["t"]) for x in L) - 1
    def days(s, c): return {iso(int(x["t"]) * 1000): [float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"]), round(float(x.get("sum") or 0))] for x in ask(s.U + "candlesticks?" + urllib.parse.urlencode({"contract": c, "interval": "1d", "limit": 2000})) or []}


class Hyperliquid:
    U, DEX = "https://api.hyperliquid.xyz/info", {}
    def coins(s): return [x["name"] for x in ask(s.U, {"type": "meta", **s.DEX}, 1)["universe"]]
    def paid(s, c, since):
        out = []
        while True:                                              # oldest first, 500 at a time; one every eight seconds stays far below the limit that the other jobs on this server share
            L = ask(s.U, {"type": "fundingHistory", "coin": c, "startTime": max(since + 1, 1_680_000_000_000)}, 8) or []; out += [[int(x["time"]), float(x["fundingRate"])] for x in L]
            if len(L) < 500: return out
            since = out[-1][0]
    def days(s, c):
        L = ask(s.U, {"type": "candleSnapshot", "req": {"coin": c, "interval": "1d", "startTime": 1_680_000_000_000, "endTime": int(time.time() * 1000)}}, 4) or []
        return {iso(int(x["t"])): [float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"]), round(float(x["v"]) * float(x["c"]))] for x in L}


class TradeXyz(Hyperliquid): DEX = {"dex": "xyz"}                # its names are xyz:NVDA, xyz:GOLD


EXCHANGES = {"bybit": Bybit, "gate": Gate, "hyperliquid": Hyperliquid, "tradexyz": TradeXyz}
ONE_AFTER_THE_OTHER = [["bybit"], ["gate"], ["hyperliquid", "tradexyz"]]      # the last two are the same server and share its limit


def load(path, default=None):
    try: return json.load(open(path))
    except Exception: return default


def write(path, blob):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f: f.write(blob)
    os.replace(path + ".tmp", path)


def by_day(paid):
    """{day: sum}. A payment at midnight closes the day before: whoever holds from one midnight to the next gets that one too."""
    out = {}
    for t, v in paid: d = iso(t - 60_000); out[d] = out.get(d, 0.0) + v
    return out


def table(name):
    """All coins of one exchange in one file."""
    coins = {}
    for f in sorted(os.listdir(os.path.join(DATA, name))):
        if not f.endswith(".json"): continue
        c = load(os.path.join(DATA, name, f)) or {}; p = by_day(c.get("paid", [])); d = c.get("days", {}); every = sorted(set(p) | set(d))
        if not every: continue
        a, b = dt.date.fromisoformat(every[0]), dt.date.fromisoformat(every[-1]); span = [(a + dt.timedelta(i)).isoformat() for i in range((b - a).days + 1)]
        coins[f[:-5]] = {"from": every[0], "paid": [round(p[x], 8) if x in p else None for x in span], "open": [d[x][0] if x in d else None for x in span], "dollars": [d[x][4] if x in d else None for x in span]}
    return {"exchange": name, "made_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "note": "paid: the day's funding rates added up as a fraction; a holder pays a positive one. open at 00:00 UTC.", "coins": coins}


def run(name, status, stop=lambda: False, max_age=6.5 * 86400):
    """One exchange, coin by coin; a coin that was read in the last six days is left alone, so a restart goes on where it stopped."""
    x = EXCHANGES[name](); new = 0; bad = []; coins = x.coins()
    for n, c in enumerate(coins):
        if stop(): return 1
        p = os.path.join(DATA, name, c.replace("/", "_").replace(":", "_") + ".json"); old = load(p) or {"paid": [], "days": {}}
        if time.time() - old.get("at", 0) < max_age: continue
        try:
            paid = old["paid"] + x.paid(c, old["paid"][-1][0] if old["paid"] else 0); days = {**old["days"], **x.days(c)}
            write(p, json.dumps({"paid": paid, "days": days, "at": round(time.time())}, separators=(",", ":")).encode()); new += 1
        except Exception as e: bad.append(f"{c}: {e!r}"[:100])
        if n % 20 == 0: status(f"funding {name}: {n + 1} of {len(coins)} coins, {len(bad)} not read")
    if new: write(os.path.join(PUB, f"funding-{name}.json.gz"), gzip.compress(json.dumps(table(name), separators=(",", ":")).encode(), 9))
    status(f"funding {name}: all {len(coins)} coins, {new} read, {len(bad)} not read {bad[:3]}"); return 0
