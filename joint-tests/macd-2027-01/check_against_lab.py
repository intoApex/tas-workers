#!/usr/bin/env python3
"""Does run.py trade like the same strategy in the Strategy Lab? The Lab runs TvMacd1h (MACD 12/26/9, 1 hour, long only) on Freqtrade
since November, on 20 coins with five slots, so it can't take every signal. Every trade it did make on our five coins should be
one of ours, at the same hour and price. Needs the network. Exit code 1 if fewer than 95% match."""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run as R
URL = "https://workers.tradingagentstack.com/strategy-lab/trades/TvMacd1h.json"
q = urllib.request.Request(URL, headers={"User-Agent": "TradingAgentStack-joint-test/1.0 (+https://tradingagentstack.com/about/)"})
lab = [t for t in json.loads(urllib.request.urlopen(q, timeout=60).read())["trades"] if t["pair"].split("/")[0] in R.COINS]
first = min(t["open_timestamp"] for t in lab); last = max(t["close_timestamp"] for t in lab)
day = lambda t: R.clock(t)[:10]
start, end = day(first), day(last)
warm = R.dt.date.fromisoformat(start) - R.dt.timedelta(days=34)
r, mine = R.test(start, end, warm.isoformat())
ours = {(t["coin"], t["bought"]): t for t in mine}
near = lambda a, b: abs(a / b - 1) < 1e-6
buys = sells = done = 0; odd = []
for t in lab:
    if not R.ms(start) <= t["open_timestamp"] < R.ms(end): continue
    done += 1; m = ours.get((t["pair"].split("/")[0], t["open_timestamp"]))
    b = bool(m and near(m["price"], t["open_rate"])); s = bool(m and (m["sold"] is None or t["exit_reason"] == "force_exit" or (m["sold"] == t["close_timestamp"] and near(m["sell_price"], t["close_rate"]))))
    buys += b; sells += b and s
    if not (b and s): odd.append((t["pair"], R.clock(t["open_timestamp"]), t["open_rate"], m and m["price"], R.clock(t["close_timestamp"]), m and m["sold"] and R.clock(m["sold"]), t["exit_reason"]))
print(f"{start} to {end}: the Lab made {done} trades on these five coins, {buys} of them are ours at the same hour and price, {sells} also sold the same way. We made {len(mine)}, because the Lab's five slots are shared with 15 other coins.")
for x in odd[:12]: print("  different:", x)
print(f"five coins, $200 each: ${r['usd']:.2f}; holding ${r['holding_usd']:.2f}; missing hours {sum(x['missing_hours'] for x in r['coins'].values())}")
sys.exit(0 if done and sells >= .95 * done else 1)
