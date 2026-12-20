#!/usr/bin/env python3
"""Engine fix 2 (2026-12-20): a live paper copy on Hyperliquid for every bot at a stage, compared with the Lab's replay,
and the rule for when users may copy a bot (realism.copy_ready). Run: python3 tests/test_lab_copy_ready.py  No Freqtrade."""
import importlib.util, os, sys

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
cand = {"status": "ok", "stage": "candidate", "lookahead_bias": False, "recursive_ok": True, "detail": "1m", "live_copy_hl": good_copy}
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
check("a bot on 1-minute candles needs nothing finer", realism.copy_ready(dict(cand, detail=None, live={"timeframe": "1m"}))["ok"])
c = realism.copy_ready(dict(cand, frozen={"on": "2026-12-20"}))
check("a frozen record is never copied", not c["ok"] and any("frozen" in x for x in c["needs"]), c)

check("a Hyperliquid pair lines up with the Lab's", lab.binance_pair("BTC/USDC:USDC") == "BTC/USDT" and lab.binance_pair("ARB/USDC:USDC") == "ARB/USDT")
src = open(os.path.join(REPO, "strategy-lab", "lab.py")).read()
run = src[src.index("def run_once():"):src.index("def code_sig(")]
check("Hyperliquid copies are compared with the replay of their own bot", "by[base_of(n)][\"live_copy_hl\" if hl else \"live_copy\"]" in run and "binance_pair(e.get(\"pair\"))" in run)
check("the copy check runs after the stages are worked out", run.index("luck = finish_realism(") < run.index("realism.copy_ready(r)") < run.index("results = split_sealed("))
comp = open(os.path.join(REPO, "compose.yaml")).read()
check("compose: Hyperliquid copies switched on, with room for them", 'RUNNER_HL_MAX: "2"' in comp and "mem_limit: 3000m" in comp.split("runner-signals:")[1].split("security_opt")[0])

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
