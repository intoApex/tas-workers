#!/usr/bin/env python3
"""What options on Bitcoin and Ether really traded at, one day a week since November 2024 (2027-01-02): Deribit, every Friday from 08:00 UTC for 24 hours.

Friday 08:00 is when the week's options end and the next ones begin. Trades, not quotes: the price somebody who sells got is the price of trades in which the
taker sold. With the prices at which each option was settled later (delivery.json), selling or buying options can be tried on years.

  /data/options/<BTC|ETH>/<friday>.json.gz         one day's table, kept
  /public/past/options/<BTC|ETH>-<year>.json.gz    {"cols", "days": {friday: rows}}: one row per option that traded
  /public/past/options/delivery.json               {"BTC": {day: price}, "ETH": ...}: what options ending that day were settled against
Block trades and combinations are counted in `amount` only, their prices aren't the book's. Public history host, no keys, standard library only.
"""
import datetime as dt, gzip, json, os, time, urllib.parse
from funding import DATA, PUB, ask, load, write
U, D = "https://history.deribit.com/api/v2/public/", "https://www.deribit.com/api/v2/public/"
COINS, FIRST, DAY = ("BTC", "ETH"), dt.date(2024, 11, 22), 86_400_000                                                # a Friday. Deribit answers with nothing for the days before it (asked on January 2, 2027, back to 2021)
COLS = ["option", "trades", "amount", "sold", "sold_price", "sold_iv", "bought", "bought_price", "bought_iv", "mark", "index"]
q = urllib.parse.urlencode
ms = lambda d: int(dt.datetime(d.year, d.month, d.day, 8, tzinfo=dt.timezone.utc).timestamp() * 1000)


def fridays(now):
    """Every Friday whose 24 hours are over."""
    d, out = FIRST, []
    while ms(d) + DAY + 3_600_000 < now: out.append(d); d += dt.timedelta(7)
    return out


def trades(coin, a, b):
    """All option trades from a to b (ms), oldest first. A page is at most 1,000, and the next one starts at the last one's time."""
    seen, out, start = set(), [], a
    while start < b:
        r = (ask(U + "get_last_trades_by_currency_and_time?" + q({"currency": coin, "kind": "option", "start_timestamp": start, "end_timestamp": b, "count": 1000, "sorting": "asc", "include_old": "true"})) or {}).get("result") or {}; T = r.get("trades") or []
        new = [t for t in T if t["trade_id"] not in seen]; seen |= {t["trade_id"] for t in new}; out += new
        if not r.get("has_more") or not T: break
        start = max(t["timestamp"] for t in T) + (0 if new else 1)                     # more than a page within one thousandth of a second: step over it
    return [t for t in out if a <= t["timestamp"] < b]


def table(T):
    """One row per option: how much traded, and the average price of what takers sold and what they bought, weighted by size."""
    by = {}
    for t in T: by.setdefault(t["instrument_name"], []).append(t)
    def side(ts, way):
        S = [t for t in ts if t["direction"] == way and not t.get("block_trade_id") and not t.get("combo_id")]; n = sum(t["amount"] for t in S); w = lambda k: round(sum((t.get(k) or 0) * t["amount"] for t in S) / n, 6) if n else None; return [round(n, 4), w("price"), w("iv")]
    mid = lambda ts, k: (lambda v: round(sum(v) / len(v), 6) if v else None)([t[k] for t in ts if t.get(k) is not None])
    return [[o, len(ts), round(sum(t["amount"] for t in ts), 4), *side(ts, "sell"), *side(ts, "buy"), mid(ts, "mark_price"), mid(ts, "index_price")] for o, ts in sorted(by.items())]


def delivery():
    out = {}
    for c in COINS:
        days, at = {}, 0
        while True:
            r = (ask(D + "get_delivery_prices?" + q({"index_name": c.lower() + "_usd", "offset": at, "count": 1000})) or {}).get("result") or {}; L = r.get("data") or []; days.update({x["date"]: x["delivery_price"] for x in L}); at += len(L)
            if not L or at >= (r.get("records_total") or 0): break
        out[c] = dict(sorted(days.items()))
    return out


def publish(coin):
    folder, years = os.path.join(DATA, "options", coin), {}
    for f in sorted(os.listdir(folder)):
        if f.endswith(".json.gz"): years.setdefault(f[:4], {})[f[:10]] = json.loads(gzip.open(os.path.join(folder, f)).read())
    for y, days in years.items(): write(os.path.join(PUB, "options", f"{coin}-{y}.json.gz"), gzip.compress(json.dumps({"coin": coin, "cols": COLS, "days": days}, separators=(",", ":")).encode(), 9))
    return sum(map(len, years.values()))


def run(status, stop=lambda: False, now=None):
    now = now or int(time.time() * 1000); new = bad = 0
    for coin in COINS:
        folder = os.path.join(DATA, "options", coin); os.makedirs(folder, exist_ok=True); todo = [d for d in fridays(now) if not os.path.exists(os.path.join(folder, f"{d}.json.gz"))]
        for n, d in enumerate(todo):
            if stop(): return 1
            try: rows = table(trades(coin, ms(d), ms(d) + DAY))
            except Exception as e: bad += 1; print("not read:", coin, d, repr(e)[:120], flush=True); continue
            if not rows: bad += 1; continue                                           # an empty answer is no proof that nothing traded: asked again next time
            write(os.path.join(folder, f"{d}.json.gz"), gzip.compress(json.dumps(rows, separators=(",", ":")).encode(), 9)); new += 1
            if n % 10 == 0: status(f"options {coin}: {d}, {len(rows)} options, {n + 1} of {len(todo)} Fridays")
    if new: write(os.path.join(PUB, "options", "delivery.json"), json.dumps(delivery()).encode()); status(f"options: {', '.join(f'{c} {publish(c)} Fridays' for c in COINS)}, {bad} not read")
    elif bad: status(f"options: {bad} Fridays not read")
    return 0
