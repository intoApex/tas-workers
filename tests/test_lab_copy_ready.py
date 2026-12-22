#!/usr/bin/env python3
"""Engine fix 2 (2026-12-20): a live paper copy on Hyperliquid for every bot at a stage, compared with the Lab's replay,
and the rule for when users may copy a bot (realism.copy_ready). Run: python3 tests/test_lab_copy_ready.py  No Freqtrade."""
import datetime as dt, importlib.util, os, sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
sys.path.insert(0, os.path.join(REPO, "strategy-lab"))
realism = load("realism", os.path.join(REPO, "strategy-lab", "realism.py"))
lab = load("lab", os.path.join(REPO, "strategy-lab", "lab.py"))

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

good_copy = {"days": 15.0, "gap_points": -0.8, "replay_trades": 40, "matched": 37, "venue": "hyperliquid"}
T = dt.date(2027, 1, 25)
shape = {"trade_days": 18, "best_day": "2027-01-10", "best_day_share": 0.22, "last_trade": "2027-01-24", "trades_14d": 9}
cand = {"status": "ok", "stage": "candidate", "lookahead_bias": False, "recursive_ok": True, "detail": "1m", "live_copy_hl": good_copy,
        "live": {"timeframe": "5m", "shape": shape}, "candidate_since": {"on": "2026-12-22", "stressed": 0.08}, "realism": {"after_costs": {"profit_total_stressed": 0.11}}}
_ready = realism.copy_ready; realism.copy_ready = lambda r: _ready(r, T)
c = realism.copy_ready(cand)
check("a Candidate with clean checks and 14+ days of a close Hyperliquid copy may be copied", c == {"ok": True, "needs": []}, c)
c = realism.copy_ready(dict(cand, live_copy_hl=dict(good_copy, days=6.0)))
check("not before 14 days of the copy", not c["ok"] and any("14 days" in x and "6 so far" in x for x in c["needs"]), c)
c = realism.copy_ready(dict(cand, live_copy_hl=dict(good_copy, gap_points=3.4)))
check("not while the copy is more than 2 points from the replay", not c["ok"] and any("within 2 points" in x and "+3.40" in x for x in c["needs"]), c)
c = realism.copy_ready(dict(cand, live_copy_hl=dict(good_copy, matched=20)))
check("not while the copy misses too many of the replay's trades", not c["ok"] and any("80%" in x for x in c["needs"]), c)
c = realism.copy_ready(dict(cand, live_copy_hl=None))
check("not without a Hyperliquid copy", not c["ok"] and any("live paper copy on Hyperliquid" in x for x in c["needs"]), c)
c = realism.copy_ready(dict(cand, lookahead_bias=None, recursive_ok=False))
check("not without both checks clean", not c["ok"] and "a clean lookahead check" in c["needs"] and "a clean warm-up check" in c["needs"], c)
c = realism.copy_ready(dict(cand, stage="testing"))
check("a bot below Candidate with a copy says it needs the stage first", not c["ok"] and c["needs"][0].startswith("reach Candidate"), c)
check("a bot below Candidate without a copy gets no copy check at all", realism.copy_ready({"status": "ok", "stage": "testing"}) is None)
check("a bot that doesn't run gets none", realism.copy_ready(dict(cand, status="error")) is None)
c = realism.copy_ready(dict(cand, detail=None))
check("not while the record is replayed candle by candle", not c["ok"] and any("minute-by-minute" in x for x in c["needs"]), c)
check("a bot on 1-minute candles needs nothing finer", realism.copy_ready(dict(cand, detail=None, live={"timeframe": "1m", "shape": shape}))["ok"])
c = realism.copy_ready(dict(cand, frozen={"on": "2026-12-20"}))
check("a frozen record is never copied", not c["ok"] and any("frozen" in x for x in c["needs"]), c)

# four more rules (2026-12-22)
one = lambda c, word: not c["ok"] and len(c["needs"]) == 1 and word in c["needs"][0]
sh = lambda **k: dict(cand, live={"timeframe": "5m", "shape": dict(shape, **k)})
c = realism.copy_ready(sh(trade_days=8)); check("not on trades from 8 days", one(c, "10 separate days (8 so far)"), c)
c = realism.copy_ready(sh(best_day_share=0.88, best_day="2026-12-05")); check("not when one day made 88% of it", one(c, "2026-12-05, made 88%"), c)
c = realism.copy_ready(sh(trades_14d=0, last_trade="2026-12-10")); check("not when it has stopped trading", one(c, "its last was 2026-12-10"), c)
c = realism.copy_ready(sh(best_day_share=None)); check("not when it isn't up", one(c, "a record that is up"), c)
c = realism.copy_ready(dict(cand, candidate_since={"on": "2027-01-10", "stressed": 0.08})); check("not 15 days after it became a Candidate", one(c, "(15 so far)"), c)
c = realism.copy_ready(dict(cand, candidate_since={"on": "2026-12-22", "stressed": 0.12})); check("not when it hasn't gained since then", one(c, "since it became a Candidate on 2026-12-22"), c)
c = realism.copy_ready(dict(cand, candidate_since=None)); check("no start day yet counts as 0 days", one(c, "(0 so far)"), c)
r0 = {"stage": "candidate", "realism": {"after_costs": {"profit_total_stressed": 0.05}}}
cs = realism.candidate_since(None, r0, T)
check("the day it became a Candidate is kept with its worth then", cs == {"on": "2027-01-25", "stressed": 0.05} and realism.candidate_since(cs, r0, T + dt.timedelta(days=9)) == cs, cs)
check("... and is dropped if it loses the stage", realism.candidate_since(cs, {"stage": "testing"}, T) is None)
ms = lambda d, h=0: int(dt.datetime(2026, 12, d, h, tzinfo=dt.timezone.utc).timestamp() * 1000)
tr = lambda a, b, pr: {"open_timestamp": ms(a, 3), "close_timestamp": ms(b, 9), "profit_abs": pr}
s1 = realism.record_shape([tr(1, 1, 2), tr(5, 5, 60), tr(5, 5, 28), tr(9, 9, -10), tr(10, 11, 20)], ms(21))
check("a record's shape: days with trades, the best day's share, the last trade", s1 == {"trade_days": 4, "best_day": "2026-12-05", "best_day_share": 0.88, "last_trade": "2026-12-10", "trades_14d": 2,
                                                                                             "best_day_usd": 88.0, "best_week_usd": 98.0}, s1)
check("the best week is any 7 days in a row, also in a losing record", realism.record_shape([tr(1, 1, -50), tr(3, 3, 10), tr(9, 9, 10), tr(10, 10, 5)], ms(21))["best_week_usd"] == 20.0)
check("the middle day, from the wallet at each midnight; too short a record has none", realism.median_day({"daily": {"equity": [1000, 1001, 999, 999, 1004, 1005]}}) == 1.0
      and realism.median_day({"daily": {"equity": [1000, 1001]}}) is None and realism.median_day(None) is None)
import tempfile, json as _j  # a record that stopped before these numbers existed gets them from its saved trades
lab.PUB = tempfile.mkdtemp(); os.makedirs(os.path.join(lab.PUB, "trades"))
_j.dump({"trades": [tr(1, 1, 5), tr(9, 9, 7)], "end": "2026-12-20 02:00:00"}, open(os.path.join(lab.PUB, "trades", "Old.json"), "w"))
o = {"live": {"trades": 2, "profit_total": 0.012}}; was = o["live"]; lab.saved_shape("Old", o, {"daily": {"equity": [1000, 1005, 1005, 1005, 1005, 1012]}})
check("a frozen record gets its shape from its saved trades, its other numbers untouched", o["live"]["shape"]["best_week_usd"] == 7.0 and o["live"]["shape"]["median_day_usd"] == 0.0 and o["live"]["trades"] == 2 and "shape" not in was, o)
o = {"live": {"trades": 3}}; lab.saved_shape("Old", o, None); check("... but not from another record's trades", o == {"live": {"trades": 3}}, o)
check("a losing record has no best-day share; an empty one has no trade", realism.record_shape([tr(1, 1, -2)], ms(21))["best_day_share"] is None and realism.record_shape([], ms(21))["trade_days"] == 0)

check("a Hyperliquid pair lines up with the Lab's", lab.binance_pair("BTC/USDC:USDC") == "BTC/USDT" and lab.binance_pair("ARB/USDC:USDC") == "ARB/USDT")
src = open(os.path.join(REPO, "strategy-lab", "lab.py")).read()
run = src[src.index("def run_once():"):src.index("def code_sig(")]
check("Hyperliquid copies are compared with the replay of their own bot", "by[base_of(n)][\"live_copy_hl\" if hl else \"live_copy\"]" in run and "binance_pair(e.get(\"pair\"))" in run)
check("the copy check runs after the stages are worked out", run.index("luck = finish_realism(") < run.index("realism.copy_ready(r, today)") < run.index("results = split_sealed("))
comp = open(os.path.join(REPO, "compose.yaml")).read()
check("compose: Hyperliquid copies switched on, with room for them", 'RUNNER_HL_MAX: "2"' in comp and "mem_limit: 3000m" in comp.split("runner-signals:")[1].split("security_opt")[0])

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
