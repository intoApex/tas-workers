#!/usr/bin/env python3
"""The Strategy Lab's checks between daily runs, second round (strategy-lab/lab.py, 2026-12-06): lookahead on all the
lab's coins over 45 then 85 days, warm-up checks that end on the last day with candles, files that declare no warm-up,
fresh tries once, and several checks at a time.
Run: python3 tests/test_lab_checks.py   No Freqtrade and no network: the command runner is a stand-in.

Why this exists: on Dec 6, 135 spot strategies had no lookahead verdict and 156 no warm-up verdict. 75 warm-up checks
had failed with "No data found" (an open time range ends at "now", hours after the morning's candles) and 80 because the
file declares no warm-up candles. One check at a time had decided 3 warm-up checks in 3 days."""
import importlib.util, json, os, sys, tempfile, threading, time
import datetime as dt

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
spec = importlib.util.spec_from_file_location("lab", os.path.join(REPO, "strategy-lab", "lab.py"))
lab = importlib.util.module_from_spec(spec); spec.loader.exec_module(lab)
sys.path.insert(0, os.path.join(REPO, "strategy-lab"))
import realism

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

HEADER = "filename,strategy,has_bias,total_signals,biased_entry_signals,biased_exit_signals,biased_indicators\n"
def arg(cmd, flag):
    return cmd[cmd.index(flag) + 1] if flag in cmd else None

# ---- the time range: closed on the last day with candles ----
check("a closed range names both days", lab._range(dt.date(2026, 11, 1), dt.date(2026, 12, 5)) == "20261101-20261205")
check("an open range keeps the old form", lab._range(dt.date(2026, 11, 1), None) == "20261101-")
check("checks end on the day of the last good download", lab.check_end({"data_through": "2026-12-05"}) == dt.date(2026, 12, 5))
check("before the first download they end yesterday", lab.check_end({}) == dt.datetime.utcnow().date() - dt.timedelta(days=1))

# ---- la_run: its own file, the reason when it can't decide, and the trades it found ----
calls = []
def sh_csv(cmd, timeout=0):
    calls.append(cmd); f = arg(cmd, "--lookahead-analysis-exportfilename")
    open(f, "w").write(HEADER + "x.py,Bot,False,20,0,0,\n"); return 0, ""
lab.sh = sh_csv
v, d = lab.la_run("Bot", dt.date(2026, 10, 21), dt.date(2026, 12, 5), ["A/USDT", "B/USDT"], out_csv="/tmp/la-test-a.csv")
check("a clean check: False, with its row", v is False and d.get("total_signals") == "20", (v, d))
check("it runs on the coins and days it is given", arg(calls[-1], "--timerange") == "20261021-20261205"
      and calls[-1][calls[-1].index("-p") + 1:calls[-1].index("-p") + 3] == ["A/USDT", "B/USDT"], calls[-1])
check("it writes to the file it is given, so several can run at once", arg(calls[-1], "--lookahead-analysis-exportfilename") == "/tmp/la-test-a.csv")
def sh_few(cmd, timeout=0):
    open(arg(cmd, "--lookahead-analysis-exportfilename"), "w").write(HEADER)
    return 0, "INFO - found 4 trades which is less than minimum_trade_amount 10. Cancelling this backtest lookahead bias test."
lab.sh = sh_few
v, d = lab.la_run("Bot", dt.date(2026, 10, 21), dt.date(2026, 12, 5), out_csv="/tmp/la-test-b.csv")
check("too few trades: undecided, with Freqtrade's reason and the count", v is None and d.get("trades_found") == 4
      and d.get("has_bias") == "not decided: 4 trades in the test window, the check needs 10", d)
lab.sh = lambda cmd, timeout=0: (124, "timeout")
v, d = lab.la_run("Bot", dt.date(2026, 10, 21), dt.date(2026, 12, 5), out_csv="/tmp/la-test-c.csv")
check("a check that runs out of time says so", v is None and "did not finish" in d.get("has_bias", ""), d)

# ---- the league keeps its own check: 3 coins, open-ended, LA_DETAIL ----
calls.clear(); lab.sh = sh_csv
got = lab.lookahead("Bot", dt.date(2026, 11, 1))
check("the league's check is unchanged: open-ended, the 3 check coins", got is False and arg(calls[-1], "--timerange") == "20261101-"
      and lab.LA_PAIRS[0] in calls[-1] and lab.LA_DETAIL.get("total_signals") == "20", (calls[-1], lab.LA_DETAIL))

# ---- wu_run: a file that declares no warm-up is checked with 199, and says so ----
TABLE = ("Recursive Analysis\n│ indicator │ 199 │ 499 │\n│ ema_slow │ 0.40% │ - │\n│ rsi │ 2.50% │ - │\n")
wcalls = []
def sh_zero(cmd, timeout=0):
    wcalls.append(cmd)
    if lab.WARMUP_CFG not in cmd:
        return 0, "ERROR - Configuration error: The strategy defines invalid startup candle count of 0. This will lead to recursive issues"
    return 0, TABLE
lab.sh = sh_zero
v, d = lab.wu_run("Bot", dt.date(2026, 11, 15), dt.date(2026, 12, 5))
check("declares none: run again with the 199-candle config", len(wcalls) == 2 and lab.WARMUP_CFG in wcalls[1] and lab.WARMUP_CFG not in wcalls[0], wcalls)
check("the extra config comes after the lab's own, so it wins", wcalls[1].index(lab.WARMUP_CFG) > wcalls[1].index(lab.CFG))
check("and the verdict says what was checked", v is False and d.get("declared_startup") == 0 and d.get("checked_with") == 199
      and d.get("worst_indicator") == "rsi" and d.get("worst_diff_pct") == 2.5, (v, d))
check("the warm-up config asks for 199 candles", json.load(open(lab.WARMUP_CFG)) == {"startup_candle_count": 199})
wcalls.clear()
lab.sh = lambda cmd, timeout=0: (wcalls.append(cmd) or (2, "2026-12-06 - freqtrade - ERROR - No data found. Terminating."))
v, d = lab.wu_run("Bot", dt.date(2026, 11, 15), dt.date(2026, 12, 5))
check("no candles: undecided with the reason, and no second run", v is None and d.get("error") == "No data found. Terminating." and len(wcalls) == 1, (v, d))
check("the warm-up check ends on the given day", arg(wcalls[0], "--timerange") == "20261115-20261205", wcalls[0])

# ---- the backlog: fresh tries once, priority, windows, several at a time ----
tmp = tempfile.mkdtemp(); lab.UD = tmp; lab.REG = os.path.join(tmp, "registry.json"); lab.PUB = os.path.join(tmp, "pub")
cfg = os.path.join(tmp, "config.json"); json.dump({"exchange": {"pair_whitelist": [f"C{i}/USDT" for i in range(20)]}}, open(cfg, "w")); lab.CFG = cfg
def row(n, needs, profit, trades):
    return {"strategy": n, "status": "ok", "stage_needs": needs, "live": {"profit_total": profit, "trades": trades}}
prev = [row("Near", ["30 days of forward record (23 so far)", "30 trades (29 so far)", "a clean lookahead check", "a clean warm-up check"], 0.01, 29),
        row("Far", ["to be up after stressed costs", "to beat holding the coins for the same time in market", "a clean lookahead check"], -0.2, 400),
        row("Mid", ["to beat holding the coins for the same time in market", "a clean warm-up check"], 0.02, 50),
        row("Done", ["30 days of forward record (23 so far)"], 0.05, 80)]
lab.save_json(os.path.join(lab.PUB, "results.json"), {"results": prev})
lab.save_json(lab.REG, {"data_through": "2026-12-05", "strategies": {
    "Near": {"lookahead_bias": None, "lookahead_tries": 2, "recursive_ok": None, "recursive_tries": 2},
    "Far": {"lookahead_bias": None, "lookahead_tries": 2, "recursive_ok": True},
    "Mid": {"lookahead_bias": False, "recursive_ok": None, "recursive_tries": 2},
    "Done": {"lookahead_bias": False, "recursive_ok": True, "lookahead_tries": 1}}})
running, peak, seen = [0], [0], []
lock = threading.Lock()
def sh_slow(cmd, timeout=0):
    with lock:
        running[0] += 1; peak[0] = max(peak[0], running[0]); seen.append(cmd)
    time.sleep(0.3)
    with lock: running[0] -= 1
    if cmd[1] == "lookahead-analysis":
        open(arg(cmd, "--lookahead-analysis-exportfilename"), "w").write(HEADER)
        return 0, "INFO - found 6 trades which is less than minimum_trade_amount 10. Cancelling"
    return 0, TABLE.replace("2.50%", "0.10%")
lab.sh = sh_slow; lab.CHECK_WORKERS = 3
far_future = time.time() + 10 * 86400
check("the backlog runs checks", lab.lookahead_backlog(far_future) is True)
reg = json.load(open(lab.REG)); S = reg["strategies"]
check("three checks ran at the same time", peak[0] == 3 and len(seen) == 3, (peak[0], len(seen)))
picked = sorted(f"{c[1]}:{arg(c, '--strategy')}" for c in seen)
check("the strategy one rule from a stage goes first: both its checks, then the next nearest", picked ==
      ["lookahead-analysis:Near", "recursive-analysis:Mid", "recursive-analysis:Near"], picked)
check("strategies without a verdict got their tries back once", S["Far"]["lookahead_tries"] == 0 and S["Far"]["check_round"] == lab.CHECK_ROUND
      and S["Done"]["lookahead_tries"] == 1, S)
la = next(c for c in seen if c[1] == "lookahead-analysis")
check("the first lookahead try: 45 days to the last data day, on all 20 coins", arg(la, "--timerange") == "20261021-20261205"
      and len(la[la.index("-p") + 1:la.index("--lookahead-analysis-exportfilename")]) == 20, la)
check("tries counted and verdicts kept", S["Near"]["lookahead_tries"] == 1 and S["Near"]["recursive_ok"] is True and S["Mid"]["recursive_ok"] is True
      and S["Near"]["lookahead_detail"]["window_days"] == 45 and S["Near"]["lookahead_detail"]["coins"] == 20 and S["Near"]["lookahead_detail"]["trades_found"] == 6, S["Near"])
check("nothing is left marked as running", reg.get("checking") == [] and not reg.get("running"))
seen.clear()
lab.lookahead_backlog(far_future)
la = [c for c in seen if c[1] == "lookahead-analysis" and arg(c, "--strategy") == "Near"]
check("the second try of a check that found too few trades looks at every day of fast candles on disk (95), with a minimum of 5 trades",
      la and arg(la[0], "--timerange") == "20260901-20261205" and arg(la[0], "--minimum-trade-amount") == "5", seen)
S = json.load(open(lab.REG))["strategies"]
check("a second round never hands the tries back again", S["Near"]["lookahead_tries"] == 2, S["Near"])
for _ in range(5): lab.lookahead_backlog(far_future)
seen.clear()
check("with every try used, nothing is left to check", lab.lookahead_backlog(far_future) is False and seen == [], seen)
check("no time before the next run: nothing starts", lab.lookahead_backlog(time.time() + 60) is False)

# ---- a stage for a file that declares no warm-up ----
base = {"days_live": 40, "lookahead_bias": False, "recursive_ok": True, "live": {"trades": 50, "timeframe": "1h"},
        "realism": {"after_costs": {"profit_total_stressed": 0.05}, "holding": {"holding_matched": 0.01}, "twins": {"beat_share": 0.99}}}
st, needs = realism.stage(dict(base, recursive_detail={"declared_startup": 0, "checked_with": 199}))
check("1h, declares no warm-up: not a candidate yet, and the page says why", st == "testing" and any("declares none" in x for x in needs), (st, needs))
st, needs = realism.stage(dict(base, live={"trades": 50, "timeframe": "5m"}, recursive_detail={"declared_startup": 0, "checked_with": 199}))
check("5m, declares no warm-up but passes with 199: a candidate", st == "candidate", (st, needs))
st, needs = realism.stage(base)
check("1h with its own warm-up: a candidate", st == "candidate", (st, needs))


# ---- the third round (2026-12-20, engine fix 3) ----
end = dt.date(2026, 12, 19)
lab.lab_pairs = lambda: [f"C{i}/USDT" for i in range(20)]
a, days = lab.la_job("Slow", {"check_round": 3, "lookahead_tries": 0}, end, {"live": {"timeframe": "4h"}})
check("a 4h strategy is checked over 180 days on its first try", days == 180 and a["start"] == end - dt.timedelta(days=180), (days, a))
a, days = lab.la_job("Slow", {"check_round": 3, "lookahead_tries": 1, "lookahead_detail": {"trades_found": 3}}, end, {"live": {"timeframe": "1d"}})
check("and over a year on its second, with the lower trade minimum", days == 365 and a.get("min_trades") == 5, (days, a))
a, days = lab.la_job("NoTf", {"check_round": 3, "lookahead_tries": 0}, end, {"backtest": {"timeframe": "5m", "timeframe_note": "not set by the strategy; run on 5m"}})
check("a strategy that leaves the timeframe to the user is checked on the one its backtest used", a.get("tf") == "5m" and days == 45, a)
a, days = lab.la_job("Heavy", {"check_round": 3, "lookahead_tries": 0, "lookahead_detail": {"has_bias": "not decided: the check did not finish in 900 seconds"}}, end, {"live": {"timeframe": "5m"}})
check("one that ran out of time gets twice as long on 6 coins", a.get("timeout") == 2 * lab.BT_TIMEOUT and len(a["pairs"]) == 6, a)
a, days = lab.la_job("Old", {"check_round": 2, "lookahead_tries": 1}, end, {"live": {"timeframe": "1h"}})
check("before the third round the old windows hold", days == 85 and "min_trades" not in a and "tf" not in a, (days, a))
calls.clear()
def sh_r3(cmd, timeout=0):
    calls.append((cmd, timeout)); open(arg(cmd, "--lookahead-analysis-exportfilename"), "w").write(HEADER + "x.py,Bot,False,7,0,0,\n"); return 0, ""
lab.sh = sh_r3
v, d = lab.la_run("Bot", end - dt.timedelta(days=365), end, ["A/USDT"], out_csv="/tmp/la-test-r3.csv", tf="5m", min_trades=5, timeout=1800)
cmd, to = calls[-1]
check("la_run passes the timeframe, the trade minimum and the time limit", arg(cmd, "--timeframe") == "5m" and arg(cmd, "--minimum-trade-amount") == "5" and to == 1800, (cmd, to))
check("a verdict says how many trades it rests on", v is False and d.get("trades_checked") == 7 and d.get("min_trades") == 5, d)

# ---- the warm-up check settles a lookahead check that never decides (2026-12-27) ----
day = dt.date(2026, 12, 27)
crash = {"has_bias": "not decided: ValueError: Insufficient data points for FFT: 14. Need at least 150 data points.", "window_days": 95}
def bot(**kw): return dict({"lookahead_bias": None, "lookahead_tries": lab.LOOKAHEAD_TRIES, "lookahead_detail": dict(crash), "recursive_detail": {"indicator_lookahead": True}}, **kw)
m = bot()
check("undecided, and its indicators use later candles: flagged", lab.settle_lookahead(m, day) and m["lookahead_bias"] is True)
check("it says which check found it, and why the first one couldn't", m["lookahead_detail"] == {"has_bias": "True", "window_days": 95, "undecided": crash["has_bias"], "found_by": "recursive-analysis"}, m["lookahead_detail"])
m = bot(lookahead_bias=False)
check("a lookahead check that passed still wins", not lab.settle_lookahead(m, day) and m["lookahead_bias"] is False)
m = bot(lookahead_tries=lab.LOOKAHEAD_TRIES - 1)
check("not before the lookahead check has had all its tries", not lab.settle_lookahead(m, day) and m["lookahead_bias"] is None)
for rd in ({}, None, {"error": "ValueError"}, {"worst_diff_pct": 40.0}):
    m = bot(recursive_detail=rd)
    check(f"no such report, no flag ({rd})", not lab.settle_lookahead(m, day) and m["lookahead_bias"] is None)
check("the daily run settles them before it replays anything", "settle_lookahead(meta, today)" in open(os.path.join(REPO, "strategy-lab", "lab.py")).read().split("def one(item")[0])

print("FAILURES:", 0 if ok else "see above"); sys.exit(0 if ok else 1)
