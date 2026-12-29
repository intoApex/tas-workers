#!/usr/bin/env python3
"""The Strategy Lab's realism layer (strategy-lab/realism.py, 2026-12-03): order-book costs, the trade-through rule,
holding matched to time in market, random-entry twins, the luck adjustment and the stages.
Run: python3 tests/test_lab_realism.py   Needs numpy and pandas; no Freqtrade and no network."""
import json, math, os, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(REPO, "strategy-lab"))
import numpy as np
import realism

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

# ---- the book: half spread and the cost of walking it ----
bids = [(99.9, 1.0), (99.8, 10.0)]; asks = [(100.1, 1.0), (100.2, 10.0)]
r = realism.book_row("BTC/USDT", bids, asks, 0)
check("half spread of a 100.1/99.9 book is 10 bps", abs(r["half_spread_bps"] - 10.0) < 1e-6, r["half_spread_bps"])
check("a $100 buy fills at the best ask: 10 bps from mid", abs(r["buy_bps"]["100"] - 10.0) < 1e-3, r["buy_bps"])
check("a $250 buy walks to the second level and costs more", r["buy_bps"]["250"] > r["buy_bps"]["100"], r["buy_bps"])
check("a size the book shown can't fill has no cost (not a made-up one)", "5000" not in r["buy_bps"], r["buy_bps"].keys())

# ---- the cost model: median and 90th percentile, and a coin with too few samples is left out ----
d = tempfile.mkdtemp()
with open(os.path.join(d, "books-2026-12-02.jsonl"), "w") as f:
    for i in range(30):
        half = 1 + i / 10  # 1.0 .. 3.9 bps
        b = [(100 - half / 100, 1e6)]; a = [(100 + half / 100, 1e6)]
        f.write(json.dumps(realism.book_row("ETH/USDT", b, a, 1_796_000_000 + i)) + "\n")
    f.write(json.dumps(realism.book_row("SOL/USDT", [(99, 1e6)], [(101, 1e6)], 1_796_000_000)) + "\n")
m = realism.cost_model(d, now=1_796_000_100)
check("the cost model has the coin with 30 samples and not the coin with one", "ETH/USDT" in m and "SOL/USDT" not in m, list(m))
typ, st = m["ETH/USDT"]["buy"]["250"]["typical"], m["ETH/USDT"]["buy"]["250"]["stressed"]
check("typical is the median, stressed the 90th percentile", abs(typ - 2.45) < 0.01 and st > typ, (typ, st))
check("a size above the largest sampled one costs more, not the same", realism.side_cost(m, "ETH/USDT", "buy", 40000, "typical") > m["ETH/USDT"]["buy"]["10000"]["typical"])

# ---- every day of samples is kept: the newest 30 as they are, older ones packed (2026-12-22) ----
import gzip
d2 = tempfile.mkdtemp()
line = lambda i: json.dumps({"t": 1_796_000_000 + i, "pair": "ETH/USDT", "mid": 100.0 + i}) + "\n"
days = [f"2026-{'11' if i < 30 else '12'}-{(i % 30) + 1:02d}" for i in range(33)]
for i, day in enumerate(days): open(os.path.join(d2, f"books-{day}.jsonl"), "w").write(line(i) * 50)
done = realism.pack_books(d2)
left = sorted(os.listdir(d2))
check("33 days: the 3 oldest are packed, 30 stay plain, none is deleted", len(done) == 3 and len(left) == 33 and sum(f.endswith(".gz") for f in left) == 3
      and not any(f.endswith(".part") for f in left), left[:5])
check("a packed day reads back word for word", gzip.open(os.path.join(d2, f"books-{days[0]}.jsonl.gz"), "rt").read() == line(0) * 50)
check("packing again changes nothing", realism.pack_books(d2) == [] and sorted(os.listdir(d2)) == left)
open(os.path.join(d2, f"books-{days[0]}.jsonl"), "w").write(line(99))  # a late line for a day already packed
for i in range(33, 36): open(os.path.join(d2, f"books-2026-12-{i - 29:02d}.jsonl"), "w").write(line(i))
realism.pack_books(d2)
check("a late line joins its packed day, and the day keeps what it had", gzip.open(os.path.join(d2, f"books-{days[0]}.jsonl.gz"), "rt").read() == line(0) * 50 + line(99))
real_open = gzip.open
class Bad:
    def __init__(self, *a): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def write(self, b): pass
d3 = tempfile.mkdtemp()
for i, day in enumerate(days[:32]): open(os.path.join(d3, f"books-{day}.jsonl"), "w").write(line(i))
realism.gzip.open = lambda path, mode="rb": Bad() if mode == "wb" else real_open(path, mode)
got = realism.pack_books(d3); realism.gzip.open = real_open
check("if the packed copy can't be read back, the plain file stays", got == [] and len([f for f in os.listdir(d3) if f.endswith(".jsonl")]) == 32, os.listdir(d3)[:4])

# ---- the trade-through rule on 1-minute candles ----
class FakeCandles:
    def __init__(self, rows): self.rows = rows
    def m1(self, pair):
        ms = np.array([r[0] for r in self.rows], dtype="int64")
        return ms, np.array([r[1] for r in self.rows]), np.array([r[2] for r in self.rows]), np.array([r[3] for r in self.rows])
    def h1(self, pair): return None
T0 = 1_796_000_000_000
# a 5m candle that opened at 100 and never went below it, then one that dipped to 99.5
rows = [(T0 + i * 60_000, 101.0, 100.0, 100.8) for i in range(10)] + [(T0 + (10 + i) * 60_000, 100.4, 99.5, 99.8) for i in range(5)]
c = FakeCandles(rows)
check("a buy at the low of the window is not traded through", realism.traded_through(c, "X", "buy", 100.0, T0, 600_000, 0.01) is False)
check("a buy at 100 is traded through when a later minute reaches 99.5", realism.traded_through(c, "X", "buy", 100.0, T0, 900_000, 0.01) is True)
check("a sell at the high of the window is not traded through", realism.traded_through(c, "X", "sell", 101.0, T0, 600_000, 0.01) is False)
check("no candles for the window: undecided", realism.traded_through(c, "X", "buy", 100.0, T0 + 10**9, 60_000, 0.01) is None)

def order(entry, side, price, ts, amount=1.0, tag=""):
    return {"ft_is_entry": entry, "ft_order_side": side, "safe_price": price, "order_filled_timestamp": ts, "amount": amount, "ft_order_tag": tag}
s = {"starting_balance": 1000, "timeframe": "5m", "trades": [
    # entry at 100, which the price never went below in its window: dropped (it made +5)
    {"pair": "X", "profit_abs": 5.0, "exit_reason": "roi", "orders": [order(True, "buy", 100.0, T0), order(False, "sell", 105.0, T0 + 600_000, tag="roi")]},
    # entry at 100.9 (traded through: lows of 100); ROI exit at 101.0 never traded through: moved to the window's close (99.8)
    {"pair": "X", "profit_abs": 0.1, "exit_reason": "roi", "orders": [order(True, "buy", 100.9, T0), order(False, "sell", 101.0, T0 + 60_000, tag="roi")]},
    # a stop-loss exit is a market order: no trade-through check, but it pays the typical cost
    {"pair": "X", "profit_abs": -2.0, "exit_reason": "stop_loss", "orders": [order(True, "buy", 100.9, T0), order(False, "sell", 98.0, T0 + 600_000, tag="stop_loss")]},
]}
model = {"X": {"samples": 99, "half_spread_bps": 1, "buy": {"100": {"typical": 10.0, "stressed": 20.0}, "250": {"typical": 10.0, "stressed": 20.0}},
               "sell": {"100": {"typical": 10.0, "stressed": 20.0}, "250": {"typical": 10.0, "stressed": 20.0}}}}
ac = realism.after_costs(s, model, {"X": 0.01}, c)
check("the entry that was only touched is dropped", ac["dropped_entries"] == 1, ac)
check("the take-profit that was only touched is moved", ac["moved_exits"] >= 1, ac)
# typical: trade 2 = 0.1 + (99.8 - 101.0) = -1.1 (limit fills pay no spread); trade 3 = -2.0 - 98.0 * 10 bps (the stop) = -2.098
want = (-1.1 - 2.098) / 1000
check("after costs: dropped trade removed, moved exit repriced, the stop pays the spread", abs(ac["profit_total"] - want) < 1e-6, (ac["profit_total"], want))
check("stressed costs are worse than typical", ac["profit_total_stressed"] < ac["profit_total"], ac)
check("no cost model yet: no after-costs number", realism.after_costs(s, {}, {}, c) is None)
mo = realism.after_costs(s, model, {"X": 0.01}, c, market_orders=True)
check("a strategy with market orders gets no trade-through check, and pays on every fill", mo["dropped_entries"] == 0 and mo["profit_total"] < (5 + 0.1 - 2) / 1000)

# ---- the size limit (2026-12-09): the same record priced at bigger wallets ----
chk = realism.check_fills(s, {"X": 0.01}, c)
check("checking the fills once gives the same after-costs number", realism.after_costs(s, model, {"X": 0.01}, c, checked=chk) == ac)
# a record that is up: one market-order trade of ~$100 that made $3. A cost that grows with size eats it at some wallet.
up = {"starting_balance": 1000, "timeframe": "1h", "trades": [
    {"pair": "X", "profit_abs": 3.0, "exit_reason": "exit_signal",
     "orders": [order(True, "buy", 100.0, T0, amount=1.0, tag="m"), order(False, "sell", 103.0, T0 + 3_600_000, amount=1.0, tag="m")]}]}
deep = {"X": {"samples": 99, "half_spread_bps": 1,
              "buy": {"100": {"typical": 2.0, "stressed": 5.0}, "1000": {"typical": 10.0, "stressed": 30.0}, "10000": {"typical": 60.0, "stressed": 150.0}},
              "sell": {"100": {"typical": 2.0, "stressed": 5.0}, "1000": {"typical": 10.0, "stressed": 30.0}, "10000": {"typical": 60.0, "stressed": 150.0}}}}
chk_up = realism.check_fills(up, {}, c, market_orders=True)
sl = realism.size_limit(up, deep, chk_up)
at1k = realism.after_costs(up, deep, {}, c, market_orders=True, checked=chk_up)["profit_total_stressed"]
check("the size limit's $1,000 figure is the after-costs stressed figure", abs(sl["by_wallet"]["1000"] - at1k) < 1e-9, (sl["by_wallet"]["1000"], at1k))
check("bigger orders cost more, so the result shrinks with the wallet", sl["by_wallet"]["1000"] > sl["by_wallet"]["10000"] > sl["by_wallet"]["100000"], sl["by_wallet"])
# $3 on a $100 trade = 300 bps. A $25,000 wallet makes it a $2,500 order, charged the next sampled size's cost ($10,000:
# 150 bps a side), which takes the whole 300 bps: the last wallet still up is $10,000 ($1,000 orders at 30 bps a side).
check("the limit is the last wallet still up, every smaller one up too", sl["limit_usd"] == 10000 and sl["by_wallet"]["25000"] <= 0, sl)
check("orders bigger than the largest sampled size are flagged as estimated", realism.size_limit(up, {"X": {k: v for k, v in deep["X"].items() if k != "buy" and k != "sell"} | {
    "buy": {"100": {"typical": 1, "stressed": 1}}, "sell": {"100": {"typical": 1, "stressed": 1}}}}, chk_up)["estimated"] is True)
down = realism.size_limit(s, model, chk)
check("a record down after stressed costs has no size limit, and says why", down["limit_usd"] is None and "not up" in down["why"], down)
check("no cost model: no size limit", realism.size_limit(up, {}, chk_up) is None)

# ---- the live paper copy against the replay (2026-12-09) ----
D0 = 1_796_256_000_000  # a UTC midnight
H = 3_600_000
rep = {"backtest_end_ts": D0 + 48 * H, "timeframe": "1h", "trades": [
    {"pair": "BTC/USDT", "open_timestamp": D0 + 2 * H, "close_timestamp": D0 + 5 * H, "profit_abs": 4.0},
    {"pair": "ETH/USDT", "open_timestamp": D0 + 10 * H, "close_timestamp": D0 + 12 * H, "profit_abs": -1.0},
    {"pair": "SOL/USDT", "open_timestamp": D0 + 20 * H, "close_timestamp": D0 + 48 * H, "profit_abs": 2.0},  # closed at the end
    {"pair": "XRP/USDT", "open_timestamp": D0 - 3 * H, "close_timestamp": D0 + H, "profit_abs": 9.0}]}      # before the window
iso = lambda ms: realism.dt.datetime.fromtimestamp(ms / 1000, realism.dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S") + "+00:00"
ev = [
    {"event": "entry_fill", "trade_id": 1, "pair": "BTC/USDT", "open_date": iso(D0 + 2 * H + 40_000), "open_rate": 100, "amount": 2, "stake_amount": 200},
    {"event": "exit_fill", "trade_id": 1, "pair": "BTC/USDT", "close_date": iso(D0 + 5 * H + 30_000), "profit_ratio": 0.015, "stake_amount": 200},
    {"event": "entry_fill", "trade_id": 2, "pair": "SOL/USDT", "open_date": iso(D0 + 21 * H), "open_rate": 10, "amount": 20, "stake_amount": 200},
    {"event": "entry_fill", "trade_id": 3, "pair": "DOGE/USDT", "open_date": iso(D0 + 30 * H), "open_rate": 1, "amount": 100, "stake_amount": 100},
    {"event": "exit_fill", "trade_id": 3, "pair": "DOGE/USDT", "close_date": iso(D0 + 31 * H), "profit_ratio": -0.01, "stake_amount": 100},
    {"event": "entry_fill", "trade_id": 4, "pair": "ADA/USDT", "open_date": iso(D0 + 50 * H), "open_rate": 1, "amount": 1, "stake_amount": 1}]  # after the end
cl = realism.compare_live(rep, ev, D0, lambda pair, ms: 10.05 if pair == "SOL/USDT" else None)
# live: BTC +3.00, DOGE -1.00, SOL open, valued at 10.05: +1.00 => +3.00; replay in the window: 4 - 1 + 2 = +5.00
check("live and replay are each summed over the same window", cl["replay_profit_pct"] == 0.5 and abs(cl["live_profit_pct"] - 0.3) < 1e-9, cl)
check("the gap is live minus replay, in points of the wallet", abs(cl["gap_points"] - (-0.2)) < 1e-9, cl)
check("trades pair up within one candle: BTC and SOL; ETH missed, DOGE extra", cl["matched"] == 2 and cl["missed_by_live"] == 1 and cl["extra_in_live"] == 1, cl)
check("a fill after the replay's end is left out, and a replay trade before the window too", cl["live_trades"] == 3 and cl["replay_trades"] == 3, cl)
check("per matched closed trade: BTC made 3 live against 4 replayed", abs(cl["per_matched_trade_gap_points"] - (-0.1)) < 1e-9, cl)

# ---- luck: the deflated Sharpe ratio and its bar (2026-12-06) ----
rng = np.random.default_rng(3)
def series(mu, days, sd=0.01):  # daily returns with exactly this mean and standard deviation
    x = rng.standard_normal(days); x = (x - x.mean()) / x.std(ddof=1); return list(mu + sd * x)
def stat(r):
    r = np.array(r); z = (r - r.mean()) / r.std(ddof=0)
    return {"sr": float(r.mean() / r.std(ddof=1)), "skew": float((z ** 3).mean()), "kurt": float((z ** 4).mean()), "days": len(r), "r": list(r)}
stats = {f"s{i}": stat(series(0.0005 * i - 0.005, 60)) for i in range(20)}
dsr, sr0, n, how = realism.deflated_sharpe(stats)
check("the deflated Sharpe ratio rises with the Sharpe ratio", dsr["s19"] > dsr["s10"] >= dsr["s0"] and all(dsr[f"s{i+1}"] >= dsr[f"s{i}"] for i in range(19)), (dsr["s19"], dsr["s10"], dsr["s0"]))
check("the best of 20 is not called proven by luck alone", dsr["s19"] < 0.95, dsr["s19"])
check("20 strategies tried and a positive bar", n == 20 and sr0 > 0, (n, sr0))
noise = {f"n{i}": stat(list(0.01 * rng.standard_normal(90))) for i in range(150)}
bar_noise, h = realism.luck_bar(noise)
losers = dict(noise, **{f"burn{i}": stat(series(-0.03, 90)) for i in range(30)})
bar_losers, h2 = realism.luck_bar(losers)
old_way = math.sqrt(np.var([v["sr"] for v in losers.values()])) * realism._expected_max(len(losers))
check("30 steady losers barely move the bar (the old way it was ten times higher)", bar_losers < bar_noise * 1.2 and old_way > 5 * bar_losers, (bar_noise, bar_losers, old_way))
clones = dict(noise, **{f"n0_clone{i}": dict(noise["n0"]) for i in range(10)}, **{"n1_3x": stat([3 * x for x in noise["n1"]["r"]])})
bar_clones, h3 = realism.luck_bar(clones)
check("clones and a leverage variant count as the same try", h3["distinct_tries"] == 150 and h3["strategies_tried"] == 161, h3)
check("the bar is never below the noise of a Sharpe ratio on that many days", h["spread"] >= 1 / math.sqrt(89) - 1e-9 and h["window_days"] == 90, h)
edge = dict(noise, edge=stat(series(0.006, 90)))  # a daily Sharpe ratio of 0.6 over 90 days
d_edge, bar_edge, _, _ = realism.deflated_sharpe(edge)
check("a real edge over 90 days clears the bar among 150 coin-flips", d_edge["edge"] >= 0.95 and bar_edge < 0.4, (d_edge["edge"], bar_edge))
check("and the best coin-flip does not", max(v for k, v in d_edge.items() if k != "edge") < 0.95)
short = dict(noise, newbie=stat(series(0.002, 12)))
_, hs = realism.luck_bar(short)
check("a record under 20 days counts as tried but not in the spread", hs["window_days"] == 90 and hs["distinct_tries"] == 151, hs)
# each record against the luck of its own length (2026-12-29): new bots keep the window short, and that must not hold a long record down
young = {f"y{i}": stat(list(0.01 * rng.standard_normal(21))) for i in range(120)}
board = dict(young, **{f"o{i}": stat(list(0.01 * rng.standard_normal(1400))) for i in range(40)})
_, hb = realism.luck_bar(board)
b21, b90, b1400 = (realism.luck_bar_at(hb, d) for d in (21, 90, 1400))
check("at the window's own length the bar is the one luck_bar gives", abs(b21 - realism.luck_bar(board)[0]) < 1e-3, (b21, realism.luck_bar(board)[0]))
check("a longer record faces a lower bar, a shorter one a higher bar", b1400 < b90 < b21 < realism.luck_bar_at(hb, 12), (b1400, b90, b21))
real = {"spread": 0.3, "noise_floor": 0.2, "distinct_tries": 100}
check("a real spread between the strategies is never averaged away", realism.luck_bar_at(real, 10 ** 6) > 0.99 * math.sqrt(0.3 ** 2 - 0.2 ** 2) * realism._expected_max(100))
good = realism.deflated_sharpe(dict(board, good=stat(series(0.0035, 1400))))[0]  # a daily Sharpe ratio of 0.35 for almost four years
check("a strong four-year record passes on a board full of new bots", good["good"] >= 0.95, good["good"])
check("and none of the 160 coin-flips does", max(v for k, v in good.items() if k != "good") < 0.95)
st = realism.daily_stats(None, np.array([1000.0 * (1.001 ** i) + (5 if i % 2 else 0) for i in range(24 * 40)]))
check("daily statistics from an hourly wallet", st and st["days"] == 39 and st["sr"] > 0, st)

# ---- stages ----
base = {"status": "ok", "days_live": 40, "lookahead_bias": False, "recursive_ok": True,
        "live": {"trades": 50, "timeframe": "5m", "max_drawdown_marked": 0.1},
        "realism": {"after_costs": {"profit_total": 0.08, "profit_total_stressed": 0.05}, "holding": {"holding_matched": -0.02},
                    "twins": {"beat_share": 0.97}, "luck": {"deflated_sharpe": 0.5}}}
stg, need = realism.stage(base, (1, 1))
check("all first checks passed: candidate", stg == "candidate", (stg, need))
check("a candidate's page says what it still needs for proven", any("90 days" in x for x in need) and any("author" in x for x in need), need)
b2 = json.loads(json.dumps(base)); b2["lookahead_bias"] = None
stg, need = realism.stage(b2, (1, 1))
check("not yet checked for lookahead: still testing", stg == "testing" and any("lookahead" in x for x in need), (stg, need))
b3 = json.loads(json.dumps(base)); b3["realism"]["twins"]["beat_share"] = 0.80
stg, need = realism.stage(b3, (1, 1))
check("beats only 80% of its twins: still testing, and the page says so", stg == "testing" and any("80%" in x for x in need), need)
b4 = json.loads(json.dumps(base)); b4["live"]["timeframe"] = "1d"; b4["live"]["trades"] = 16
check("a daily strategy needs 15 trades, not 30", realism.stage(b4, (1, 1))[0] == "candidate")
b5 = json.loads(json.dumps(base)); b5["realism"]["after_costs"]["profit_total_stressed"] = -0.03; b5["realism"]["holding"]["holding_matched"] = -0.2
check("down after stressed costs: still testing even though it beats holding", realism.stage(b5, (1, 1))[0] == "testing")
# proven on paper, and what a long record can stand in for (2026-12-29)
def at(days, trades, luck, long=None, dd=0.1):
    b = json.loads(json.dumps(base)); b["days_live"] = days; b["live"].update(trades=trades, max_drawdown_marked=dd); b["realism"]["luck"]["deflated_sharpe"] = luck
    if long: b["long_record"] = long
    return realism.stage(b, (1, 1))
LG = {"verdict": "good", "trades": 616, "chance": 0.033, "then": {"result": 0.6, "minute_by_minute": True, "chance": 0.04}}
check("90 days, the luck test and a good long record: proven", at(90, 120, 0.96, LG) == ("proven_paper", []), at(90, 120, 0.96, LG))
check("a full year of forward record does without the long record", at(365, 300, 0.96)[0] == "proven_paper" and at(364, 300, 0.96)[0] == "candidate")
check("the luck test can be passed on the long record, and its trades count", at(95, 36, 0.1, LG)[0] == "proven_paper", at(95, 36, 0.1, LG))
check("not with a chance over 5%, nor with none worked out", at(95, 36, 0.1, dict(LG, chance=0.053))[0] == "candidate" and at(95, 36, 0.1, dict(LG, chance=None))[0] == "candidate")
for why, then in {"down on the coins of the time": {"result": -0.1, "minute_by_minute": True, "chance": None}, "never run on them": None, "only candle by candle there": {"result": 0.6, "minute_by_minute": False, "chance": 0.04}}.items():
    check("today's coins alone are not enough: " + why, at(95, 120, 0.96, dict(LG, then=then))[0] == "candidate")
check("the chance has to hold on both coin lists", at(95, 36, 0.1, dict(LG, then=dict(LG["then"], chance=0.6)))[0] == "candidate" and at(95, 120, 0.96, dict(LG, then=dict(LG["then"], chance=0.6)))[0] == "proven_paper")
check("not with a long record that isn't good", at(95, 120, 0.96, dict(LG, verdict=None))[0] == "candidate" and at(95, 36, 0.96, dict(LG, verdict="bad"))[0] == "candidate")
check("a good long record never replaces the 90 days, the drop limit or a Candidate rule", at(60, 120, 0.96, LG)[0] == "candidate" and at(95, 120, 0.96, LG, dd=0.3)[0] == "candidate" and at(25, 120, 0.96, LG)[0] == "testing")
check("its trades count towards the 30 of a Candidate, but only when it is up on both coin lists", at(40, 12, 0.96, LG)[0] == "candidate" and at(40, 12, 0.96, dict(LG, then=None))[0] == "testing" and at(40, 12, 0.96, None)[0] == "testing")

# ---- the harder luck test: the whole list of trades slides together (2026-12-27) ----
class _Tape:
    """One coin, 1-minute closes over 30 days: flat, apart from a crash on day 10 and its bounce."""
    def __init__(self, bounce=True):
        D = 86_400_000; self.ms = np.arange(0, 30 * D, 60_000, dtype="int64"); cl = np.full(len(self.ms), 100.0)
        a, b = 10 * 1440, 10 * 1440 + 600
        cl[a:a + 60] = np.linspace(100, 80, 60); cl[a + 60:b] = np.linspace(80, 100, b - a - 60) if bounce else 80.0
        if not bounce: cl[b:] = 80.0
        self.cl = cl
    def m1(self, pair): return None if pair == "GONE/USDT" else (self.ms, self.cl, self.cl, self.cl)
def _rec(opens, hold, tape, days=30, pair="BTC/USDT", **k):
    tr = []
    for o in opens:
        i = o // 60_000; j = (o + hold) // 60_000
        tr.append({"pair": pair, "open_timestamp": o, "close_timestamp": o + hold, "stake_amount": 100.0, "profit_abs": 100.0 * (tape.cl[j] / tape.cl[i] - 1), **k})
    return {"backtest_start_ts": 0, "backtest_end_ts": days * 86_400_000 - 60_000, "starting_balance": 1000.0, "trades": tr}
M, D = 60_000, 86_400_000
tape = _Tape(); dip = 10 * D + 60 * M
s1 = _rec([dip + k * 5 * M for k in range(10)], 120 * M, tape)
sh = realism.shifted_twins("Dip", s1, tape, day="d")
check("ten buys at the bottom of the one crash beat nearly every slide", sh["beat_share"] > 0.97 and sh["trades_used"] == 10, sh)
check("the same seed gives the same answer", sh == realism.shifted_twins("Dip", s1, tape, day="d"))
check("twins() carries the harder test next to the old one", realism.twins("Dip", s1, tape, day="d").get("shifted") == sh)
s2 = _rec([10 * D + k * 5 * M for k in range(10)], 60 * M, tape)
check("ten buys into the crash lose to nearly every slide", realism.shifted_twins("Early", s2, tape, day="d")["beat_share"] < 0.03)
flat = _Tape(); flat.cl = np.full(len(flat.ms), 100.0)
f = realism.shifted_twins("Flat", _rec([k * D for k in range(1, 20)], 2 * D, flat), flat, day="d")
check("on a flat coin every slide earns nothing, also over the end of the record", f["twin_median"] == 0 and f["twin_p95"] == 0 and f["beat_share"] == 0, f)
down = _Tape(bounce=False)
g = realism.shifted_twins("Hold", _rec([M * k for k in range(1, 6)], 29 * D - 10 * M, down), down, day="d")
check("a trade that runs over the end carries on from the start (a hold of nearly the whole record loses 20% wherever it starts)",
      abs(g["twin_median"] + 5 * 100 * 0.2 / 1000) < 0.002, g)
check("a record under 14 days gets no harder test", realism.shifted_twins("Short", _rec([k * D for k in range(1, 8)], D, tape, days=10), tape) is None)
check("fewer than 5 trades: none", realism.shifted_twins("Few", _rec([D, 2 * D], D, tape), tape) is None)
check("a coin without candles is left out", realism.shifted_twins("Gone", _rec([k * D for k in range(1, 8)], D, tape, pair="GONE/USDT"), tape) is None)
sr = realism.shifted_twins("ShortSell", _rec([10 * D + k * M for k in range(10)], 55 * M, tape, is_short=True), tape, day="d")
check("shorts are slid as shorts", sr["twin_p95"] >= 0, sr)
b6 = json.loads(json.dumps(base)); b6["realism"]["twins"]["shifted"] = {"beat_share": 0.10}
check("no stage depends on the harder test", realism.stage(b6, (1, 1))[0] == "candidate")

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
