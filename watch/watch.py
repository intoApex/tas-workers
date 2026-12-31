#!/usr/bin/env python3
"""The watcher (2026-12-31): the futures of seven markets every minute, and every event followed for a week.

Why: the Strategy Lab replays bots that trade one coin on one exchange from its candles. Three kinds of strategy never fit in there: collecting
funding between two exchanges, price gaps between exchanges, and acting on events (a delisting notice, a hack, a wrapped coin that breaks from
the real one). None of them can be tested afterwards: nobody sells yesterday's order books of seven markets, and the minute a piece of
news became public is gone once it is past. So this keeps it, from now on, and measures what each event did to the price on every exchange.

Every minute, one or two requests per exchange (venues.py):
  prices     best bid and ask, funding and trading of every dollar future at Binance, Bybit, OKX, Hyperliquid, trade.xyz (Hyperliquid's market
             for stocks, metals and energy), Bitget and Gate, Binance's spot pairs, and the pool price of wrapped coins and dollars on chains (links.json, from DefiLlama). Kept raw, two files an hour.
  gaps       for every coin with two or more exchanges: the best price to sell at against the best price to buy at. Counted per day and coin.
  events     alone       a coin moved 5% or more against the other coins within 15 minutes
             gap         1% or more between two exchanges for two minutes in a row
             link        a wrapped coin or a dollar 2% or more away from what it stands for, three minutes in a row
             notice      an exchange announces a listing, a delisting, a tag, a new future or the end of one (notices.py)
             ends        an exchange has given a future an end date
             new         a future trades somewhere for the first time
  follow-up  each event's coin on every exchange after 1, 2, 3, 5, 10, 15 and 30 minutes, 1, 2, 4, 8 and 12 hours, 1, 2, 3, 5 and 7 days, with the highest
             and lowest price since, the funding a holder paid, and the other coins over the same time.

  /public/watch/status.json    health: last minute, each exchange's last answer, counts
  /public/watch/events.json    the events being followed, every ten minutes
  /public/watch/events/<day>.json  the ones whose week ended that day, never changed afterwards
  /public/watch/days/<day>.json  gaps and funding of the day by coin
  /data/raw/<day>/<HHMM>.bin.gz  every minute, half an hour a file, read with unpack() below. Never deleted: nobody can fetch it again.

It trades nothing and knows no strategy. No keys, standard library only. Test, no network: python3 tests/test_watch.py
"""
import array, collections, concurrent.futures as cf, datetime as dt, gzip, json, math, os, statistics, struct, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notices, venues

DATA, PUB = os.environ.get("WATCH_DATA", "/data"), os.environ.get("WATCH_PUBLIC", "/public/watch")
HERE = os.path.dirname(os.path.abspath(__file__))
MIN_VOL, MIN_SIDE, MARKET_VOL, KEEP_VOL = 3e6, 1e6, 2e7, 3e5     # dollars a day: an event's coin, each side of a gap, a coin of "the other coins", a raw row
ALONE, GAP, LINK = 0.05, 0.01, 0.02
STEPS = [0, 1, 2, 3, 5, 10, 15, 30, 60, 120, 240, 480, 720, 1440, 2880, 4320, 7200, 10080]      # minutes after the event
QUIET = {"alone": 1440, "gap": 360, "link": 1440, "notice": 0, "ends": 0, "new": 0}               # minutes before the same thing counts again
LEVELS = (0.002, 0.005, 0.01, 0.02)
RULE = 2                                                       # which rule for tickers that two things share the saved state was made with (same_coin)
iso = lambda m: dt.datetime.fromtimestamp(m * 60, dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
day_of = lambda m: iso(m)[:10]
r6 = lambda x: None if x is None else float(f"{x:.6g}")


def load(path, default=None):
    try: return json.load(open(path))
    except Exception: return default


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f: json.dump(obj, f, separators=(",", ":"))
    os.replace(path + ".tmp", path)


# ---------- the raw file: one block a minute, small and exact enough ----------

def pack(names, minutes):
    """names: ["binance|BTC", ...]; minutes: [(minute, [(place in names, mid, half of the gap between bid and ask in 0.01%)])]"""
    head = json.dumps(names).encode(); out = [struct.pack("<I", len(head)), head]
    for m, rows in minutes:
        i, p, s = array.array("H", (r[0] for r in rows)), array.array("f", (r[1] for r in rows)), array.array("B", (min(255, max(0, round(r[2]))) for r in rows))
        out += [struct.pack("<II", m, len(rows)), i.tobytes(), p.tobytes(), s.tobytes()]
    return gzip.compress(b"".join(out), 6)


def unpack(blob):
    b = gzip.decompress(blob); n = struct.unpack_from("<I", b)[0]; names = json.loads(b[4:4 + n]); at = 4 + n; out = []
    while at < len(b):
        m, k = struct.unpack_from("<II", b, at); at += 8; i, p, s = array.array("H"), array.array("f"), array.array("B")
        i.frombytes(b[at:at + 2 * k]); at += 2 * k; p.frombytes(b[at:at + 4 * k]); at += 4 * k; s.frombytes(b[at:at + k]); at += k
        out.append((m, [(names[a], x, y) for a, x, y in zip(i, p, s)]))
    return out


class Watch:
    def __init__(self, links=None):
        self.links = links or load(os.path.join(HERE, "links.json")); self.hist, self.index = {}, collections.deque(maxlen=1500)      # mid of every coin, and the other coins together, by minute
        self.level = 0.0; self.last = None; self.odd = {}; self.run = collections.Counter(); self.quiet = {}; self.ratio = {}
        self.names, self.place, self.block, self.block_from = [], {}, [], None
        self.stat, self.stat_day, self.seen, self.known, self.ended, self.before = {}, None, None, {}, {}, {}
        self.events = {}
        for f in sorted(os.listdir(os.path.join(DATA, "open"))) if os.path.isdir(os.path.join(DATA, "open")) else []:
            e = load(os.path.join(DATA, "open", f)); self.events.update({e["id"]: e} if e else {})
        s = load(os.path.join(DATA, "state.json"), {}); self.known = {k: set(v) for k, v in s.get("notices", {}).items()}; self.ended, self.quiet = s.get("ended", {}), s.get("quiet", {}); self.seen = set(s["seen"]) if s.get("seen") else None
        self.stat, self.stat_day = s.get("stat", {}), s.get("stat_day")
        if s.get("rule") == RULE: self.odd = {tuple(k.split("|")): 0 for k in s.get("same", [])}
        else:                                                 # written under an older rule for who belongs together: judged again, and what came of it is dropped
            for i in [i for i, e in self.events.items() if e["kind"] == "gap"]:
                del self.events[i]; os.remove(os.path.join(DATA, "open", i + ".json"))
            self.stat = {}

    def keep(self):
        """What a restart must not forget."""
        q = {k: v for k, v in self.quiet.items() if self.last is None or self.last - v < 2 * 1440}
        save(os.path.join(DATA, "state.json"), {"notices": {k: sorted(v)[-2000:] for k, v in self.known.items()}, "ended": self.ended, "seen": sorted(self.seen or []), "quiet": q, "stat": self.stat, "stat_day": self.stat_day, "rule": RULE, "same": ["|".join(k) for k, n in self.odd.items() if not n]})

    # ----- one minute -----

    def minute(self, m, table, spot, chain):
        """table: {exchange: {coin: [bid, ask, funding a day, dollars a day]}}; spot: {coin: [bid, ask, ...]}; chain: {id: price}. Returns the new events."""
        if self.last is not None and m <= self.last: return []
        gone = 0 if self.last is None else m - self.last - 1
        if gone > 0:                                          # minutes we missed stay empty, so a move is never measured over the wrong time
            for d in self.hist.values(): d.extend([None] * min(gone, 1500))
            self.index.extend([self.level] * min(gone, 1500))
        if day_of(m) != self.stat_day:
            if self.stat_day: self.close_day()
            self.stat_day, self.stat = day_of(m), {}
        by = collections.defaultdict(dict)
        for v, t in table.items():
            for c, r in t.items(): by[c][v] = r
        mids, vols = {}, {}
        for c, at in by.items():
            self.same_coin(c, at); q = [(r[0] + r[1]) / 2 for v, r in at.items() if not self.odd.get((c, v))]
            if q: mids[c] = statistics.median(q); vols[c] = sum(r[3] or 0 for v, r in at.items() if not self.odd.get((c, v)))
        step = [math.log(p / self.before[c]) for c, p in mids.items() if vols[c] >= MARKET_VOL and c in self.before]; self.before = mids
        if step: self.level += statistics.median(step)                # the middle coin's move since the last minute we saw, however long ago
        self.index.append(self.level)
        for c in set(self.hist) | set(mids):
            if c not in self.hist: self.hist[c] = collections.deque([None] * (len(self.index) - 1), maxlen=1500)
            self.hist[c].append(mids.get(c))
        self.last = m; new = []
        new += self.alone(m, mids, vols) + self.gaps(m, by) + self.linked(m, mids, spot, chain) + self.first_seen(m, {**table, **({"binance-spot": spot} if spot else {})})
        self.raw(m, table, spot)
        for e in new: self.events[e["id"]] = e
        self.follow(m, by, mids, spot, chain)
        return new

    def same_coin(self, c, at):
        """Two things can share a ticker: BB is a coin at Binance and BlackBerry at trade.xyz. When we first see a ticker, the exchanges whose prices lie within
        5% of each other belong together: the largest group is in, and of two groups of the same size the one that trades more. Everyone else is
        left out until it has been with them for an hour. One that drifts away later is a gap and stays in, unless it is at half or double."""
        price = {v: (r[0] + r[1]) / 2 for v, r in at.items()}; inside = [v for v in at if self.odd.get((c, v)) == 0]
        if not inside: near = {v: [w for w in at if abs(price[w] / price[v] - 1) < 0.05] for v in at}; inside = near[max(at, key=lambda v: (len(near[v]), sum(at[w][3] or 0 for w in near[v])))]
        mid = statistics.median(price[v] for v in inside)
        for v in at:
            x, was = price[v] / mid, self.odd.get((c, v)); far = abs(x - 1) >= 0.05
            if was is None: self.odd[(c, v)] = 60 if far else 0
            elif was: self.odd[(c, v)] = 60 if far else was - 1
            elif len(inside) >= 3 and not 0.5 < x < 2: self.odd[(c, v)] = 60

    def event(self, m, kind, coin, key, **more):
        k = f"{kind}|{key}"
        if QUIET[kind] and m - self.quiet.get(k, -10 ** 9) < QUIET[kind]: return []
        self.quiet[k] = m
        return [{"id": f"{iso(m).replace(':', '').replace('-', '')}-{kind}-{key}".replace("/", "_").replace("|", "_")[:90], "kind": kind, "coin": coin, "at": iso(m), "minute": m, **more, "path": {}}]

    def alone(self, m, mids, vols):
        out = []
        if len(self.index) < 16: return out
        for c, p in mids.items():
            old = self.hist[c][-16]
            if vols[c] < MIN_VOL or not old: continue
            mv = p / old / math.exp(self.index[-1] - self.index[-16]) - 1
            if abs(mv) >= ALONE: out += self.event(m, "alone", c, c + ("+" if mv > 0 else "-"), move=round(mv, 4), others=round(math.exp(self.index[-1] - self.index[-16]) - 1, 4), traded=round(vols[c]))
        return out

    def gaps(self, m, by):
        out = []
        for c, at in by.items():
            q = {v: r for v, r in at.items() if not self.odd.get((c, v)) and (r[3] or 0) >= MIN_SIDE}
            if len(q) < 2: continue
            sell, buy = max(q, key=lambda v: q[v][0]), min(q, key=lambda v: q[v][1]); g = q[sell][0] / q[buy][1] - 1
            if g >= 1: continue                               # double the price is another coin, not a gap
            s = self.stat.setdefault(c, {"n": 0, "over": [0] * len(LEVELS), "max": 0.0, "pairs": {}, "fund": {}}); s["n"] += 1
            for i, l in enumerate(LEVELS): s["over"][i] += g >= l
            if g > s["max"]: s["max"], s["at"], s["max_pair"] = g, iso(m), f"{buy}>{sell}"
            if g >= LEVELS[0]: s["pairs"][f"{buy}>{sell}"] = s["pairs"].get(f"{buy}>{sell}", 0) + 1
            for v, r in q.items():
                if r[2] is not None: f = s["fund"].setdefault(v, [0.0, 0]); f[0] += r[2]; f[1] += 1
            self.run[c] = self.run[c] + 1 if g >= GAP else 0
            if self.run[c] == 2: out += self.event(m, "gap", c, c, gap=round(g, 4), buy=buy, sell=sell, buy_at=r6(q[buy][1]), sell_at=r6(q[sell][0]), traded=round(min(q[buy][3], q[sell][3])))
        return out

    def link_prices(self, mids, spot, chain):
        for where, rows in (("spot", self.links["spot"]), ("chain", self.links["chain"])):
            for l in rows:
                p = ((spot[l["name"]][0] + spot[l["name"]][1]) / 2 if l["name"] in spot else None) if where == "spot" else chain.get(l["id"])
                base = 1.0 if l["of"] == "$" else (((spot[l["of"]][0] + spot[l["of"]][1]) / 2) if l["of"] in spot else mids.get(l["of"]))
                if p and base: yield f"{l['name']}@{where}", l, p / base

    def linked(self, m, mids, spot, chain):
        out = []
        for key, l, x in self.link_prices(mids, spot, chain):
            d = self.ratio.setdefault(key, collections.deque(maxlen=1440)); fair = 1.0 if l.get("rate") != "own" else (statistics.median(d) if len(d) >= 60 else None); d.append(x)
            if fair is None: continue
            off = x / fair - 1; self.run[key] = self.run[key] + 1 if abs(off) >= LINK else 0
            if self.run[key] == 3: out += self.event(m, "link", l["of"] if l["of"] != "$" else l["name"], key + ("+" if off > 0 else "-"), link=key, off=round(off, 4), fair=r6(fair))
        return out

    def first_seen(self, m, table):
        """A future we see for the first time. The very first minute, and an exchange's first answer, only fill the list."""
        now = {f"{v}|{c}" for v, t in table.items() for c in t}
        if self.seen is None: self.seen = now; return []
        have = {x.split("|")[0] for x in self.seen}; new = sorted(x for x in now - self.seen if x.split("|")[0] in have); self.seen |= now
        return [e for x in new for e in self.event(m, "new", x.split("|")[1], x, venue=x.split("|")[0])] if len(new) <= 30 else []

    def notices(self, m, rows, coins):
        """rows: [(exchange, id, published ms, title)]. Old ones are only remembered on the first look."""
        out = []; old = {ex for ex, *_ in rows if ex in self.known}
        for ex, i, t, title in rows:
            if i in self.known.setdefault(ex, set()): continue
            self.known[ex].add(i)
            if ex not in old or m * 60000 - t > 6 * 3.6e6: continue
            k = notices.kind_of(title)
            for c in notices.coins_in(title, coins) if k else []: out += self.event(m, "notice", c, f"{ex}|{k}|{c}|{i}", exchange=ex, what=k, title=title, published=dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), ref=i)
        for e in out: self.events[e["id"]] = e
        return out

    def endings(self, m, slow):
        """slow: {exchange: its hourly answer}. An exchange's first answer only fills the list."""
        out = []
        for v, s in slow.items():
            if not s.get("since"): continue
            old = self.ended.get(v)
            for c, t in s["ends"].items():
                if old is not None and c not in old: out += self.event(m, "ends", c, f"{v}|{c}", venue=v, end=dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ") if t > 1e12 else None)
            self.ended[v] = {**(old or {}), **s["ends"]}
        for e in out: self.events[e["id"]] = e
        return out

    # ----- what happens afterwards -----

    def follow(self, m, by, mids, spot, chain):
        links = {k: x for k, _, x in self.link_prices(mids, spot, chain)} if any(e["kind"] == "link" for e in self.events.values()) else {}
        for i, e in list(self.events.items()):
            age, c = m - e["minute"], e["coin"]; at, p = by.get(c, {}), mids.get(c); touched = False
            if p: e["high"], e["low"] = r6(max(e.get("high") or p, p)), r6(min(e.get("low") or p, p))
            f = e.setdefault("funding", {})
            for v, r in at.items():
                if r[2] is not None: f[v] = round(f.get(v, 0) + r[2] / 1440, 8)         # what a holder of the future has paid so far; someone short got it
            for s in STEPS:
                if str(s) in e["path"] or age < s: continue
                if age > s + max(3, s // 20): e["path"][str(s)] = None; touched = True; continue        # we weren't looking
                x = {"late": age - s, "others": r6(math.exp(self.level)), "btc": r6(mids.get("BTC")), "high": e.get("high"), "low": e.get("low"), "funding": dict(f), "at": {v: [r6(r[0]), r6(r[1])] for v, r in at.items() if not self.odd.get((c, v))}}
                if c in spot: x["spot"] = [r6(spot[c][0]), r6(spot[c][1])]
                if e.get("link"): x["ratio"] = r6(links.get(e["link"]))
                e["path"][str(s)] = {k: v for k, v in x.items() if v not in (None, {}, 0) or k == "late"}; touched = True
            if age >= STEPS[-1]:
                p = os.path.join(PUB, "events", day_of(m) + ".json"); done = [x for x in load(p, []) if x["id"] != i] + [e]; save(p, done); del self.events[i]
                try: os.remove(os.path.join(DATA, "open", i + ".json"))
                except OSError: pass
            elif touched: save(os.path.join(DATA, "open", i + ".json"), e)

    def raw(self, m, table, spot):
        rows = []
        for v, t in list(table.items()) + [("binance-spot", spot)]:
            for c, r in t.items():
                if v != "binance-spot" and (r[3] or 0) < KEEP_VOL: continue
                if v == "binance-spot" and c not in self.hist: continue
                k = f"{v}|{c}"
                if k not in self.place:
                    if len(self.names) >= 65000: continue
                    self.place[k] = len(self.names); self.names.append(k)
                mid = (r[0] + r[1]) / 2; rows.append((self.place[k], float(f"{mid:.6g}"), (r[1] - r[0]) / 2 / mid * 1e4))
        if self.block and m // 30 != self.block[0][0] // 30: self.flush()
        self.block.append((m, rows))

    def flush(self):
        if not self.block: return
        a = iso(self.block[0][0]); p = os.path.join(DATA, "raw", a[:10], a[11:13] + a[14:16] + ".bin.gz"); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "wb") as f: f.write(pack(self.names, self.block))
        os.replace(p + ".tmp", p); self.block, self.names, self.place = [], [], {}

    def summary(self):
        coins = {}
        for c, s in self.stat.items():
            f = {v: round(a / n, 6) for v, (a, n) in s["fund"].items() if n}
            coins[c] = {"minutes": s["n"], "over": s["over"], "max": round(s["max"], 4), "at": s.get("at"), "max_pair": s.get("max_pair"), "pairs": dict(sorted(s["pairs"].items(), key=lambda x: -x[1])[:3]), "funding": f}
        return {"day": self.stat_day, "levels": LEVELS, "note": "over: minutes in which the best bid on one exchange was this much above the best ask on another, before fees. funding: average rate a day, as a fraction; a holder pays a positive one.", "coins": coins}

    def close_day(self): save(os.path.join(PUB, "days", self.stat_day + ".json"), self.summary())

    def status(self, m, health):
        save(os.path.join(PUB, "status.json"), {"at": iso(m), "exchanges": health, "coins": sum(1 for d in self.hist.values() if d and d[-1]), "following": dict(collections.Counter(e["kind"] for e in self.events.values())), "left_out_other_coin": sorted(f"{v} {c}" for (c, v), n in self.odd.items() if n)[:80]})

    def publish(self, m): save(os.path.join(PUB, "events.json"), {"at": iso(m), "steps": STEPS, "events": sorted(self.events.values(), key=lambda e: e["minute"])})


def chain_prices(links):
    q = [l["id"] for l in links["chain"]]; d = venues.get("https://coins.llama.fi/prices/current/" + ",".join(q))["coins"]; want = {l["id"].lower(): l for l in links["chain"]}; out = {}
    for k, v in d.items():
        l = want.get(k.lower())
        if l and str(v.get("symbol", "")).lower() == l["name"].lower() and time.time() - (v.get("timestamp") or 0) < 1800: out[l["id"]] = v["price"]      # another coin at that address, or an old price: not used
    return out


def code_time(): return max(os.path.getmtime(os.path.join(HERE, f)) for f in os.listdir(HERE) if f.endswith((".py", ".json")))


def main():
    w = Watch(); born = code_time(); slow, slow_at, health = {v: dict(venues.EMPTY) for v in venues.FUTURES}, {}, {}; pool = cf.ThreadPoolExecutor(12)
    def ask(name, f, *a):
        try: r = f(*a); health.setdefault(name, {}).update(ok=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), n=len(r)); return r
        except Exception as e: h = health.setdefault(name, {}); h["failed"] = h.get("failed", 0) + 1; h["why"] = repr(e)[:160]; return None
    while True:
        if code_time() > born: w.flush(); w.keep(); print("new code on disk: restarting", flush=True); return
        t = time.time(); m = int(t // 60); hourly = [v for v, (_, s) in venues.FUTURES.items() if s and t - slow_at.get(v, 0) > 3600]
        for v, r in zip(hourly, pool.map(lambda v: ask(v + " (hourly)", venues.FUTURES[v][1]), hourly)):
            slow_at[v] = t if r else t - 3300                     # not answered: asked again in five minutes
            if r: slow[v] = {**venues.EMPTY, **r}
        jobs = {v: pool.submit(ask, v, f, slow[v]) for v, (f, _) in venues.FUTURES.items()}; jobs["spot"] = pool.submit(ask, "binance-spot", venues.binance_spot, None); jobs["chain"] = pool.submit(ask, "chain", chain_prices, w.links)
        for n, f in notices.SOURCES.items(): jobs["n:" + n] = pool.submit(ask, "notices " + n, f)
        got = {k: j.result() for k, j in jobs.items()}; table = {v: got[v] for v in venues.FUTURES if got[v]}
        try:
            coins, new = {c for x in table.values() for c in x} | set(got["spot"] or {}), []
            for n in notices.SOURCES:                           # before the prices, so that a notice's first price is this minute's
                if got["n:" + n]: new += w.notices(m, got["n:" + n], coins)
            if hourly: new += w.endings(m, {v: slow[v] for v in hourly})
            if table: new += w.minute(m, table, got["spot"] or {}, got["chain"] or {})
            for e in new: print(e["at"], e["kind"], e["coin"], {k: v for k, v in e.items() if k in ("move", "gap", "buy", "sell", "off", "link", "what", "venue", "title")}, flush=True)
            w.status(m, health)
            if m % 10 == 0: w.publish(m); w.keep()
        except Exception as e: import traceback; traceback.print_exc(); health["watcher"] = {"why": repr(e)[:200], "at": iso(m)}
        time.sleep(max(1, 60 - (time.time() - m * 60) + 2))


if __name__ == "__main__": main()
