#!/usr/bin/env python3
"""Every sudden move of a single coin since 2021 (2026-12-31), from the 5-minute candles Binance publishes for its USDT perpetuals, coins it has since
taken off included: the same "alone" event as the watcher's (watch/watch.py), but for the past. A coin moved 5% or more against the other coins
within 15 minutes, with $3M or more traded in the 24 hours before; the same coin and side counts again after 24 hours.

  /public/past/moves/<YYYY-MM>.json.gz   {"cols", "steps", "rows"}: one row per event; prices as changes from the event's price in 0.01%:
                                         the coin, its high and low until then, the other coins, Bitcoin, after each step
A month is worked out once, when it and the month after it are published (an event is followed for 7 days), and never changed. Files are
read from data.binance.vision, not kept: they can always be read again. Standard library only, no keys.
"""
import array, bisect, concurrent.futures as cf, datetime as dt, gzip, io, json, math, os, re, statistics, sys, time, urllib.error, urllib.parse, urllib.request, zipfile

PUB = os.environ.get("PAST_PUBLIC", "/public/past")
LIST, FILES = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision", "https://data.binance.vision/data/futures/um/monthly/klines/"
UA = {"User-Agent": "TradingAgentStack-workers/1.0 (+https://tradingagentstack.com/about/; public data)"}
FIRST = os.environ.get("PAST_FIRST_MONTH", "2021-01")
STEPS = [5, 10, 15, 30, 60, 120, 240, 480, 720, 1440, 2880, 4320, 7200, 10080]
MOVE, MIN_VOL, MARKET_VOL, BAR = 0.05, 3e6, 2e7, 300
COLS = ["coin", "at", "move", "others", "price", "volume_24h", "volume_15m", "hour_before", "day_before", "same_time", "after", "high", "low", "market", "btc"]


def fetch(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if i == tries - 1: raise
        except Exception:
            if i == tries - 1: raise
        time.sleep(5 * (i + 1))


def keys(prefix, tag):
    """Names under a folder of Binance's public bucket: tag "Prefix" for folders, "Key" for files. 1,000 at a time."""
    out, marker = [], ""
    while True:
        x = fetch(LIST + "?" + urllib.parse.urlencode({"delimiter": "/", "prefix": prefix, "marker": marker})).decode(); got = [k for k in re.findall(rf"<{tag}>([^<]+)</{tag}>", x) if k != prefix]; out += got
        if "<IsTruncated>true" not in x: return out
        marker = (re.findall(r"<NextMarker>([^<]+)</NextMarker>", x) or got[-1:])[0]


month_start = lambda m: int(dt.datetime(int(m[:4]), int(m[5:]), 1, tzinfo=dt.timezone.utc).timestamp())
def after(m, n=1): y, k = divmod(int(m[:4]) * 12 + int(m[5:]) - 1 + n, 12); return f"{y}-{k + 1:02d}"


def bars(blob, start, n):
    """[close, high, low, dollars] of a month as arrays with one place per 5 minutes; nan and 0 where nothing traded."""
    c, h, l = (array.array("f", [float("nan")]) * n for _ in range(3)); v = array.array("f", [0.0]) * n
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for line in z.read(z.namelist()[0]).decode().splitlines():
            r = line.split(",")
            if not r[0].isdigit(): continue
            t = int(r[0]); i = (t // (1000 if t < 1e14 else 1_000_000) - start) // BAR; q = float(r[7])
            if 0 <= i < n and q > 0: c[i], h[i], l[i], v[i] = float(r[4]), float(r[2]), float(r[3]), q       # no trade: a frozen price, so none
    return c, h, l, v


class Month:
    def __init__(self, m, coins, pool, get=fetch):
        self.m, self.start = m, month_start(m); self.n = (month_start(after(m)) - self.start) // BAR
        def one(s): b = get(f"{FILES}{s}/5m/{s}-5m-{m}.zip"); return s, bars(b, self.start, self.n) if b else None
        self.x = {s: b for s, b in pool.map(one, coins) if b}


def join(ms, s, k):
    """One coin's column k over months in a row; a month without the coin is empty."""
    out = array.array("f")
    for m in ms: out.extend(m.x[s][k] if m and s in m.x else array.array("f", [0.0 if k == 3 else float("nan")]) * (m.n if m else 0))
    return out


def events(prev, cur, nxt):
    """The events that begin in cur's month. prev gives the 24 hours before, nxt the 7 days after."""
    ms = [m for m in (prev, cur, nxt) if m]; off = prev.n if prev else 0; total = sum(m.n for m in ms); DAY = 86400 // BAR; coins = sorted(cur.x); C = {}; vol = {}
    for s in coins:
        c, v = join(ms, s, 0), join(ms, s, 3); C[s] = c; t = 0.0; w = array.array("f", bytes(4 * total))      # w: dollars of the 24 hours that ended with this bar
        for i in range(total): t += v[i] - (v[i - DAY] if i >= DAY else 0); w[i] = t
        vol[s] = w
    level = array.array("d", bytes(8 * total)); lo = max(1, off - 3 * DAY); hi = min(total, off + cur.n + 7 * DAY + 4); big = {}
    for i in range(1, total):
        if not lo <= i < hi: level[i] = level[i - 1]; continue
        d = i // DAY
        if d not in big: big = {d: [s for s in coins if vol[s][max(0, d * DAY - 1)] >= MARKET_VOL]}
        r = [math.log(C[s][i] / C[s][i - 1]) for s in big[d] if C[s][i] == C[s][i] and C[s][i - 1] == C[s][i - 1]]
        level[i] = level[i - 1] + (statistics.median(r) if len(r) >= 5 else 0.0)
    btc = C.get("BTCUSDT"); found = []
    for s in coins:
        c, w, quiet = C[s], vol[s], {}
        for i in range(max(off, 3), off + cur.n):
            p, q = c[i], c[i - 3]
            if p != p or q != q or w[i - 3] < MIN_VOL: continue
            mv = p / q / math.exp(level[i] - level[i - 3]) - 1
            if abs(mv) < MOVE: continue
            side = mv > 0
            if i - quiet.get(side, -10 ** 9) < DAY: continue
            quiet[side] = i; found.append((i, s, mv))
    found.sort(); at = [f[0] for f in found]; rows = []; bp = lambda x: None if x is None or x != x else round((x - 1) * 1e4)
    def near(c, i):                                              # the last price at or before a moment, at most an hour old
        for k in range(i, max(-1, i - 13), -1):
            if 0 <= k < total and c[k] == c[k]: return c[k]
        return None
    for i, s, mv in found:
        c, p = C[s], C[s][i]; h, l, v = (join(ms, s, k) for k in (1, 2, 3)); A, H, L, M, B = [], [], [], [], []; top = bot = p; k = i
        for t in STEPS:
            e = i + t * 60 // BAR
            while k < min(e, total - 1):
                k += 1
                if h[k] == h[k]: top, bot = max(top, h[k]), min(bot, l[k])
            x = near(c, e) if e < total else None; A.append(bp(x / p) if x else None); H.append(bp(top / p) if e < total else None); L.append(bp(bot / p) if e < total else None)
            M.append(bp(math.exp(level[e] - level[i])) if e < total else None); y, z = (near(btc, e), near(btc, i)) if btc and e < total else (None, None); B.append(bp(y / z) if y and z else None)
        a, b = near(c, i - 12), near(c, i - DAY); n = bisect.bisect_right(at, i + 3) - bisect.bisect_left(at, i - 3) - 1
        rows.append([s[:-4], cur.start + (i - off + 1) * BAR, bp(1 + mv), bp(math.exp(level[i] - level[i - 3])), float(f"{p:.6g}"), round(vol[s][i - 3]), round(sum(v[i - 2:i + 1])), bp(p / a) if a else None, bp(p / b) if b else None, n, A, H, L, M, B])
    return rows


def run(status, stop=lambda: False, now=None, wait=lambda: None):
    """Works off one month after the other. status: called with a line about where it is; wait: called before each month, comes back when it may go on."""
    now = now or dt.datetime.now(dt.timezone.utc); os.makedirs(os.path.join(PUB, "moves"), exist_ok=True); have = {f[:7] for f in os.listdir(os.path.join(PUB, "moves"))}
    last = after(f"{now:%Y-%m}", -2 if now.day > 3 else -3)                       # the newest month whose next month is complete too
    todo = [m for m in (after(FIRST, i) for i in range(600)) if m <= last and m not in have]
    if not todo: return 0
    coins = [k.rstrip("/").split("/")[-1] for k in keys("data/futures/um/monthly/klines/", "Prefix")]; coins = [s for s in coins if re.fullmatch(r"[A-Z0-9]+USDT", s)]; months = {}
    with cf.ThreadPoolExecutor(6) as pool:
        for s, ks in zip(coins, pool.map(lambda s: keys(f"data/futures/um/monthly/klines/{s}/5m/", "Key"), coins)): months[s] = {k[-11:-4] for k in ks if k.endswith(".zip")}
        cache = {}
        def month(m):
            if m not in cache: cache[m] = Month(m, [s for s in coins if m in months[s]], pool)
            return cache[m]
        for m in todo:
            wait()
            if stop(): return 1
            for k in list(cache):
                if k < after(m, -1): del cache[k]
            t = time.time(); rows = events(month(after(m, -1)) if m > "2020-01" else None, month(m), month(after(m))); p = os.path.join(PUB, "moves", m + ".json.gz")
            with open(p + ".tmp", "wb") as f: f.write(gzip.compress(json.dumps({"month": m, "coins": len(cache[m].x), "cols": COLS, "steps": STEPS, "rows": rows}, separators=(",", ":")).encode(), 9))
            os.replace(p + ".tmp", p); status(f"moves {m}: {len(rows)} events, {len(cache[m].x)} coins, {time.time() - t:.0f} s")
    return 0
