#!/usr/bin/env python3
"""What three groups of Hyperliquid accounts hold, every hour (2027-01-02). Nobody sells this afterwards: an account shows what it holds now, not what it held.

The question behind it: when the best traders are on one side of a coin and the worst on the other, what does the coin do next? A group is picked on the first
day of a month from Hyperliquid's public leaderboard and followed until the end of the next month, so nobody is picked by what came later:
  winners   the wallets our daily check of top traders follows (hyperliquid/traders.py), and the ones that were on that list before
  losers    the 200 accounts with the biggest loss over the last 30 days, among those that hold $20,000 or more
  busy      200 at random among those that hold $10,000 or more and traded $1 million or more in 30 days

  /data/groups-<YYYY-MM>.json      who is in which group (stays on the server)
  /data/<day>.jsonl.gz             every position of every account, every hour (stays on the server)
  /public/holders/<day>.json.gz    sums only, never an address: {"cols", "rows"}, one row per hour, group and coin
  /public/holders/status.json      health
About 530 accounts an hour, two weights each, spread over ten minutes: a small part of what Hyperliquid allows. Public endpoint, no keys, standard library only.
"""
import datetime as dt, gzip, json, os, random, sys, time, traceback, urllib.error, urllib.request
API, BOARD = "https://api.hyperliquid.xyz/info", "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
DATA, PUB, TRADERS = os.environ.get("HOLDERS_DATA", "/data"), os.environ.get("HOLDERS_PUBLIC", "/public/holders"), os.environ.get("HOLDERS_TRADERS", "/hl/traders.json")
UA = {"User-Agent": "TradingAgentStack-workers/1.0 (+https://tradingagentstack.com/about/; public data)", "Content-Type": "application/json"}
N_LOSERS, N_BUSY, SPREAD, MINUTE = 200, 200, 600, 5
COLS = ["hour", "group", "coin", "long", "short", "dollars_long", "dollars_short", "leverage_long", "leverage_short", "gain_long", "gain_short"]
utc = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc)


def ask(url, body=None, tries=4):
    """An answer as Python objects, or as text when nothing is posted (the leaderboard)."""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA, data=json.dumps(body).encode() if body else None), timeout=120) as r: return json.loads(r.read()) if body else r.read().decode()
        except Exception as e:
            if i == tries - 1: raise
            time.sleep((30 if getattr(e, "code", 0) == 429 else 5) * (i + 1))


def board(text):
    """The leaderboard's rows, one at a time, and of each only what the groups need: the whole file as Python objects takes more memory than this service has (49,000 rows)."""
    read, i, out = json.JSONDecoder(), text.index("[", text.index('"leaderboardRows"')) + 1, []
    while True:
        while text[i] in " \r\n\t,": i += 1
        if text[i] == "]": return out
        r, i = read.raw_decode(text, i); m = next((v for n, v in r.get("windowPerformances") or [] if n == "month"), {}); out.append((r["ethAddress"].lower(), float(r.get("accountValue") or 0), float(m.get("pnl") or 0), float(m.get("vlm") or 0)))


def write(path, blob):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f: f.write(blob)
    os.replace(path + ".tmp", path)


def load(path):
    try: return json.load(open(path))
    except (OSError, ValueError): return None


def pick(acc, month, top):
    """The month's groups from the leaderboard's (address, account value, 30-day result, 30-day volume): {address: group}. An account is in one group only, winners first."""
    out = {a: "winners" for a in top}
    for a, v, p, _ in sorted(acc, key=lambda x: x[2]):
        if sum(g == "losers" for g in out.values()) >= N_LOSERS or p >= 0: break
        if v >= 20_000 and a not in out: out[a] = "losers"
    rest = sorted(a for a, v, _, t in acc if v >= 10_000 and t >= 1e6 and a not in out); random.Random(month).shuffle(rest)
    for a in rest[:N_BUSY]: out[a] = "busy"
    return out


def followed(now):
    """This month's groups (picked now if they aren't yet) and last month's, which are followed one month longer."""
    m = utc(now).strftime("%Y-%m"); p = os.path.join(DATA, f"groups-{m}.json"); G = load(p)
    if not G:
        t = load(TRADERS) or {}; top = sorted({x["address"].lower() for k in ("traders", "watched") for x in t.get(k) or [] if x.get("address")})
        G = {"month": m, "picked": round(now), "who": pick(board(ask(BOARD)), m, top)}; write(p, json.dumps(G).encode())
    last = load(os.path.join(DATA, f"groups-{(utc(now).replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')}.json"))
    return {**{a: g for a, g in (last or {"who": {}})["who"].items()}, **G["who"]}


def positions(x):
    """[coin, size in dollars with its sign, leverage, gain since it was opened in dollars] of one account."""
    out = []
    for a in x.get("assetPositions") or []:
        p = a["position"]; s = float(p["szi"])
        if s: out.append([p["coin"], round(float(p["positionValue"]) * (1 if s > 0 else -1)), int((p.get("leverage") or {}).get("value") or 0), round(float(p.get("unrealizedPnl") or 0))])
    return out


def sums(hour, held, groups):
    by = {}
    for a, P in held.items():
        for coin, usd, lev, gain in P: by.setdefault((groups[a], coin), []).append((usd, lev, gain))
    avg = lambda S: round(sum(abs(u) * l for u, l, _ in S) / max(sum(abs(u) for u, _, _ in S), 1), 1); rows = []
    for (g, c), S in sorted(by.items()): L, K = [x for x in S if x[0] > 0], [x for x in S if x[0] < 0]; rows.append([hour, g, c, len(L), len(K), sum(x[0] for x in L), -sum(x[0] for x in K), avg(L), avg(K), sum(x[2] for x in L), sum(x[2] for x in K)])
    return rows


def hour(now, pause=None):
    """One round: ask every account, keep what each holds, publish the sums."""
    G = followed(now); day, h = utc(now).strftime("%Y-%m-%d"), utc(now).strftime("%Y-%m-%dT%H:00Z"); held, bad = {}, 0; gap = SPREAD / max(len(G), 1) if pause is None else pause
    for a in G:
        t = time.time()
        try: held[a] = positions(ask(API, {"type": "clearinghouseState", "user": a}))
        except Exception as e: bad += 1; print("not read:", repr(e)[:100], flush=True)
        time.sleep(max(0, gap - (time.time() - t)))
    with gzip.open(os.path.join(DATA, f"{day}.jsonl.gz"), "at") as f: f.write(json.dumps({"hour": h, "held": {a: p for a, p in held.items() if p}, "read": len(held)}, separators=(",", ":")) + "\n")
    p = os.path.join(PUB, f"{day}.json.gz"); old = json.loads(gzip.open(p).read()) if os.path.exists(p) else {"cols": COLS, "accounts": {}, "rows": []}; n = {g: sum(G[a] == g for a in held) for g in ("winners", "losers", "busy")}
    old["rows"] = [r for r in old["rows"] if r[0] != h] + sums(h, held, G); old["accounts"][h] = n; write(p, gzip.compress(json.dumps(old, separators=(",", ":")).encode(), 9))
    write(os.path.join(PUB, "status.json"), json.dumps({"at": utc(time.time()).strftime("%Y-%m-%dT%H:%M:%SZ"), "hour": h, "accounts": n, "not_read": bad, "with_a_position": sum(bool(x) for x in held.values())}).encode()); print(h, n, bad, "not read", flush=True)


if __name__ == "__main__":
    code = os.path.getmtime(os.path.abspath(__file__)); done = None; write(os.path.join(PUB, "status.json"), json.dumps({"at": utc(time.time()).strftime("%Y-%m-%dT%H:%M:%SZ"), "is": "started"}).encode())
    while os.path.getmtime(os.path.abspath(__file__)) == code:                         # new code on disk: stop, Docker starts it again
        now = time.time(); k = int(now // 3600)
        if k != done and utc(now).minute >= MINUTE:
            try: hour(now)
            except Exception as e: traceback.print_exc(); write(os.path.join(PUB, "status.json"), json.dumps({"at": utc(time.time()).strftime("%Y-%m-%dT%H:%M:%SZ"), "error": repr(e)[:300]}).encode())
            done = k
        time.sleep(15)
