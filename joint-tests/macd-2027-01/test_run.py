#!/usr/bin/env python3
"""run.py on made-up prices, no network. The same rules are written a second time here, the slow way, and both must agree."""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as R
n = 0
def check(what, ok):
    global n
    if not ok: sys.exit("FAIL " + what)
    n += 1
near = lambda a, b: abs(a - b) < 1e-9 * max(1, abs(a), abs(b))
W, S, E = (R.ms(d) for d in (R.WARMUP, R.START, R.END)); H = R.HOUR
check("816 hours of warm-up, 672 hours of test", (S - W) // H == 816 and (E - S) // H == 672)

def walk(seed, vol=0.006):
    r, p, out = random.Random(seed), 100.0, []
    for t in range(W, E + H, H):
        o = p * (1 + r.gauss(0, vol / 6)); p = o * (1 + r.gauss(0, vol)); out.append((t, o, p))
    return out

def slow(rows):
    """The terms once more, written as differently as possible: each EMA from its full weighted sum, one hour at a time."""
    close = [r[2] for r in rows]
    def ema(x, k, i):
        a = 2 / (k + 1); return sum(a * (1 - a) ** j * x[i - j] for j in range(i)) + (1 - a) ** i * x[0]
    m = [ema(close, 12, i) - ema(close, 26, i) for i in range(len(rows))]; g = [ema(m, 9, i) for i in range(len(rows))]
    pot, coins, log = 200.0, 0.0, []
    for i in range(1, len(rows)):
        t, o, _ = rows[i]
        if not S <= t < E: continue
        d, e = m[i - 1] - g[i - 1], (m[i - 2] - g[i - 2]) if i > 1 else 0
        if d > 0 >= e and not coins: coins, pot = pot / 1.001 / o, 0.0; log.append(("buy", t, o))
        elif d < 0 <= e and coins: pot, coins = coins * o - coins * o * 0.001, 0.0; log.append(("sell", t, o))
    end = next(r[1] for r in rows if r[0] == E)
    return log, pot + coins * end * 0.999

for seed in range(3):
    rows = walk(seed); tr, v, done = R.trade(R.fill_gaps(rows, W), S, E); log, w = slow(rows)
    mine = [x for t in tr for x in ([("buy", t["bought"], t["price"])] + ([("sell", t["sold"], t["sell_price"])] if t["sold"] else []))]
    check(f"both versions agree on every trade ({len(tr)}) and on the result", mine == log and near(v, w) and done and len(tr) > 10)

rows = walk(1); F = R.fill_gaps(rows, W); tr, v, _ = R.trade(F, S, E)
t = tr[0]
check("a buy pays the whole pot, fee included", near(t["qty"] * t["price"] * 1.001, 200) and near(t["got"], t["qty"] * t["sell_price"] * 0.999))
check("the next trade uses what the last one returned", near(tr[1]["cost"], t["got"]))
check("nothing before the start, nothing filled at the end", min(x["bought"] for x in tr) >= S and all((x["sold"] or 0) < E for x in tr))
i = next(k for k, r in enumerate(F) if r[0] == t["bought"]); sig = R.crosses([r[2] for r in F])
check("bought at the open right after the cross", sig[i - 1] == 1 and F[i][1] == t["price"])

# the first hour: a cross on the candle that closes at 00:00 on January 4 counts, one an hour earlier doesn't
def shaped(turn): return [(q, 100.0, 100.0 - 0.01 * k if q < turn else 130.0) for k, q in enumerate(range(W, E + H, H))]
a = R.trade(R.fill_gaps(shaped(S - H), W), S, E)[0]; b = R.trade(R.fill_gaps(shaped(S - 2 * H), W), S, E)[0]
check("a cross on the last candle before the start is bought at the start", a and a[0]["bought"] == S)
check("an older cross is ignored", not b or b[0]["bought"] > S)

# a missing hour: filled with the last close, and the order waits for the next real open
gone = [r for r in rows if r[0] != t["bought"]]; G = R.fill_gaps(gone, W)
j = next(k for k, r in enumerate(G) if r[0] == t["bought"])
check("the missing hour repeats the last close", G[j] == (t["bought"], G[j - 1][2], G[j - 1][2], False) and len(G) == len(F))
u = R.trade(G, S, E)[0][0]
check("the order is filled at the next real open", u["bought"] == t["bought"] + H and u["price"] == G[j + 1][1])

# an order waiting through missing hours, and the opposite cross before the next real open: they cancel out
Z = S + 200 * H
def waits(now, later, holding):
    """Crosses put in by hand: `now` before two missing hours, `later` during them. Holding: a buy filled a day earlier."""
    hrs = [(q, 100.0, 100.0, not Z <= q < Z + 2 * H) for q in range(W, E + H, H)]
    at = {Z - 24 * H: 1 if holding else 0, Z - H: now, Z: later}; keep = R.crosses
    R.crosses = lambda close: [at.get(q[0], 0) for q in hrs]
    try: return R.trade(hrs, S, E)[0]
    finally: R.crosses = keep
check("a waiting buy fills at the next real open", [x["bought"] for x in waits(1, 0, False)] == [Z + 2 * H])
check("a waiting buy is cancelled by a sell cross", waits(1, -1, False) == [])
check("a waiting sell fills at the next real open", [x["sold"] for x in waits(-1, 0, True)] == [Z + 2 * H])
check("a waiting sell is cancelled by a buy cross: the coin is kept", [(x["bought"], x["sold"]) for x in waits(-1, 1, True)] == [(Z - 23 * H, None)])
late = [(q, 100.0 + k, 100.0 + k, q != S) for k, q in enumerate(range(W, E + H, H))]
check("holding waits for a real candle too", near(R.hold(late, S, E), 200 / (late[(S - W) // H + 1][1] * 1.001) * late[-1][1] * 0.999))

# the end: an open trade is valued at the end's open, minus the fee
up = [(q, 100 + k * .01, 100 + k * .01 + (5 if q >= S + 5 * H else 0)) for k, q in enumerate(range(W, E + H, H))]
z, val, done = R.trade(R.fill_gaps(up, W), S, E); last = z[-1]
if last["sold"] is None: check("valued at the end's open price with the fee off", near(val, last["qty"] * up[-1][1] * 0.999))
check("holding: bought at the start's open, valued the same way", near(R.hold(F, S, E), 200 / (next(r[1] for r in rows if r[0] == S) * 1.001) * rows[-1][1] * 0.999))

# the whole run, before the end and after it, with a stand-in for the exchange
data = {c: walk(k + 10) for k, c in enumerate(R.COINS)}
get = lambda c, first, end: [r for r in data[c] if first <= r[0] <= end]
r1, _ = R.test(get=get, now=S + 100 * H + 5); r2, t2 = R.test(get=get, now=E + 2 * H)
check("running: only closed candles are used", not r1["finished"] and r2["finished"])
check("five pots of $200 add up", r2["money"] == 1000 and near(r2["usd"], sum(x["usd"] for x in r2["coins"].values())) and r2["trades"] == len(t2))
r3, _ = R.test(get=get, now=E + 900 * H); check("later runs give the same result", r3 == r2)
short = lambda c, first, end: [r for r in get(c, first, end) if not (c == "BTC" and r[0] == E)]
r4, _ = R.test(get=short, now=E + 2 * H)
check("no last candle for one coin: marked incomplete, valued at its last close", not r4["finished"] and r4["incomplete"] == ["BTC"] and r1["incomplete"] == r2["incomplete"] == [])
check("the other four are not touched", all(r4["coins"][c] == r2["coins"][c] for c in R.COINS[1:]))
print(f"ok: {n} checks")
