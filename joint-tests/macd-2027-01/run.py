#!/usr/bin/env python3
"""TradingAgentStack's half of a joint forward test: the plain MACD cross on five coins, January 4 to February 1, 2027.

Two people run the same published rules with their own code and compare the trade lists at the end. The rules are in README.md
next to this file; this is our implementation of them. It needs nothing but Python 3 and Binance's public prices.

  python3 run.py                          the test, from the exchange's public candles, up to the last closed hour
  python3 run.py --out DIR                also write trades.csv and summary.json
  python3 run.py --start 2026-12-01 --end 2026-12-28 --warmup 2026-10-28     other dates, for checking the code

FROZEN before January 4, 2027, 00:00 UTC: after that this file is not edited, whatever the result. Paper money. Not advice.
"""
import argparse, csv, datetime as dt, json, os, sys, time, urllib.request

COINS = ["BTC", "ETH", "SOL", "XRP", "DOGE"]
START, END, WARMUP = "2027-01-04", "2027-02-01", "2026-12-01"   # all 00:00 UTC
MONEY, FEE = 200.0, 0.001                                       # dollars per coin; 0.1% of the value of every buy and sell
FAST, SLOW, SIGNAL = 12, 26, 9
HOUR = 3600_000
API = "https://data-api.binance.vision/api/v3/klines"           # Binance's public market-data host, no key

ms = lambda day: int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
clock = lambda t: dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")


def candles(coin, first, last):
    """[(open time, open price, close price)] of the 1-hour candles that open from first to last, as Binance has them."""
    out, at = [], first
    while at <= last:
        url = f"{API}?symbol={coin}USDT&interval=1h&startTime={at}&endTime={last}&limit=1000"
        for i in range(4):
            try: page = json.loads(urllib.request.urlopen(url, timeout=60).read()); break
            except Exception:
                if i == 3: raise
                time.sleep(3 * (i + 1))
        if not page: break
        out += [(int(k[0]), float(k[1]), float(k[4])) for k in page]
        at = out[-1][0] + HOUR
    return out


def fill_gaps(rows, first):
    """Every hour from first on: (open time, open, close, real). An hour Binance has no candle for repeats the last close, and
    counts like any other hour, except that no order is filled in it."""
    have, out, t = {r[0]: r for r in rows}, [], first
    if first not in have: raise ValueError("the first warm-up candle is missing")
    for t in range(first, rows[-1][0] + HOUR, HOUR):
        out.append((*have[t], True) if t in have else (t, out[-1][2], out[-1][2], False))
    return out


def ema(xs, n):
    """Weight 2/(n+1) on the newest value. The first value is the first input itself."""
    a, y, out = 2 / (n + 1), None, []
    for x in xs:
        y = x if y is None else a * x + (1 - a) * y
        out.append(y)
    return out


def crosses(close):
    """+1 where the MACD line crosses above its signal line on that candle's close, -1 where it crosses below, else 0."""
    macd = [f - s for f, s in zip(ema(close, FAST), ema(close, SLOW))]
    sig = ema(macd, SIGNAL)
    out = [0]
    for i in range(1, len(close)):
        out.append(1 if macd[i] > sig[i] and macd[i - 1] <= sig[i - 1] else -1 if macd[i] < sig[i] and macd[i - 1] >= sig[i - 1] else 0)
    return out


def trade(rows, start, end, money=MONEY):
    """One coin. rows: fill_gaps' hours, the last one at most the hour that opens at end. Returns (trades, value now, open trade)."""
    sig, cash, pos, trades, want = crosses([r[2] for r in rows]), money, None, [], 0
    for i in range(1, len(rows)):
        t, price, _, real = rows[i]
        if t > end: break
        if sig[i - 1]: want = sig[i - 1]                        # a cross on the candle that has just closed: act at this open.
                                                                # It replaces an order still waiting for a real candle
        if t < start:
            want = 0                                            # nothing is bought or carried over from before the start
            continue
        if t == end: break                                      # no order is filled at the end itself: what is open is only valued
        if not real: continue                                   # no candle, no fill: the order waits for the next real one
        if want == 1 and pos is None:
            qty = cash / (price * (1 + FEE)); pos = {"bought": t, "price": price, "qty": qty, "cost": cash}; cash = 0.0
        elif want == -1 and pos is not None:
            cash = pos["qty"] * price * (1 - FEE)
            trades.append({**pos, "sold": t, "sell_price": price, "got": cash}); pos = None
        want = 0
    # what it is worth: at the end's open price, or before the end at the last close, with the selling fee taken off
    done = rows[-1][0] >= end
    mark = next(r[1] for r in rows if r[0] == end) if done else rows[-1][2]
    if pos: trades.append({**pos, "sold": None, "sell_price": mark, "got": pos["qty"] * mark * (1 - FEE)})
    return trades, (trades[-1]["got"] if pos else cash), done


def hold(rows, start, end, money=MONEY):
    """The same money put into the coin at the start's open price and valued like an open trade."""
    inside = [r for r in rows if start <= r[0] and r[3]]        # like any order, it waits for a real candle
    if not inside: return money
    mark = next((r[1] for r in rows if r[0] == end), rows[-1][2])
    return money / (inside[0][1] * (1 + FEE)) * mark * (1 - FEE)


def test(start=START, end=END, warmup=WARMUP, get=candles, now=None):
    s, e, w = ms(start), ms(end), ms(warmup)
    now = int(time.time() * 1000) if now is None else now
    last = min(e, now // HOUR * HOUR - HOUR) if now < e + HOUR else e   # closed candles only; at the end, the candle that opens then
    out, trades, missing_end = {}, [], []
    for c in COINS:
        rows = fill_gaps(get(c, w, last), w)
        tr, value, done = trade(rows, s, e)
        trades += [{"coin": c, **x} for x in tr]
        if not done: missing_end.append(c)
        out[c] = {"usd": value, "holding_usd": hold(rows, s, e), "trades": len(tr), "missing_hours": sum(not r[3] for r in rows)}
    total = lambda k: sum(x[k] for x in out.values())
    # Over, but a coin has no candle that opens at the end: that coin is valued at its last real close and the result says so.
    incomplete = missing_end if now >= e + HOUR else []
    return {"start": start, "end": end, "finished": not missing_end, "incomplete": incomplete, "money": MONEY * len(COINS), "usd": total("usd"), "holding_usd": total("holding_usd"), "trades": total("trades"), "coins": out}, trades


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=START); p.add_argument("--end", default=END); p.add_argument("--warmup", default=WARMUP); p.add_argument("--out")
    a = p.parse_args()
    if time.time() * 1000 < ms(a.start) + 2 * HOUR: sys.exit(f"The test starts on {a.start}, 00:00 UTC.")
    r, trades = test(a.start, a.end, a.warmup)
    state = "finished" if r["finished"] else "INCOMPLETE, no last candle for " + ", ".join(r["incomplete"]) if r["incomplete"] else "running"
    print(f"{state}: ${r['money']:,.0f} became ${r['usd']:,.2f} in {r['trades']} trades; holding the five coins: ${r['holding_usd']:,.2f}")
    for c, x in r["coins"].items(): print(f"  {c:5}${x['usd']:8.2f}  {x['trades']:3} trades  holding ${x['holding_usd']:.2f}  missing hours {x['missing_hours']}")
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        json.dump(r, open(os.path.join(a.out, "summary.json"), "w"), indent=1)
        with open(os.path.join(a.out, "trades.csv"), "w", newline="") as f:
            w = csv.writer(f, lineterminator="\n"); w.writerow(["coin", "bought_utc", "buy_price", "sold_utc", "sell_price", "quantity", "paid_usd", "got_usd", "result_usd"])
            for t in trades: w.writerow([t["coin"], clock(t["bought"]), repr(t["price"]), clock(t["sold"]) if t["sold"] else "still open", repr(t["sell_price"]), repr(t["qty"]), repr(t["cost"]), repr(t["got"]), repr(t["got"] - t["cost"])])


if __name__ == "__main__":
    main()
