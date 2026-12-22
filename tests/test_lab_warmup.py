# Warm-up as a live bot has it (2026-12-22, strategy-lab/lab.py). Run: python tests/test_lab_warmup.py
# The verdict comes from the strategy's own column of Freqtrade's table; new bots and bots that fail start with the candles a
# live Freqtrade bot gets from Binance; a bot that passes keeps its record; the league and the files are never touched.
import datetime as dt, json, os, sys, tempfile, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strategy-lab"))
import lab
bad = 0
def check(name, cond, extra=""):
    global bad
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{extra}]")); bad += not cond
D = dt.date; END = D(2026, 12, 21); arg = lambda c, k: c[c.index(k) + 1]
tmp = tempfile.mkdtemp(); lab.UD = tmp; lab.REG = os.path.join(tmp, "registry.json"); lab.PUB = os.path.join(tmp, "pub")
lab.candles_before = lambda tf, start: 100000
BOX = "Recursive Analysis\n┃ Indicators ┃      199 ┃ 400 (from strategy) ┃    499 ┃\n│        rsi │   0.000% │             -0.000% │      - │\n│        EWO │ -15.191% │              %s% │ 0.315% │\n"
log_line = lambda n, tf="5m": f"2026-12-22 INFO - Strategy using timeframe: {tf}\n2026-12-22 INFO - Strategy using startup_candle_count: {n}\n"

# ---- the right column (copied from Freqtrade 2026.10's output for a strategy that asks for 400) ----
t = lab.own_column(BOX.replace("%s", "1.424"), 400)
check("the strategy's own column is read, not the first", t == [("rsi", -0.0), ("EWO", 1.424)], t)
t = lab.own_column("┃ Indicators ┃ 60 (from strategy) ┃ 199 ┃ 499 ┃\n│ signal │ -1.202% │ -0.000% │ 0.000% │\n", 60)
check("a strategy that asks for less than 199: its column is the first", t == [("signal", -1.202)], t)
t = lab.own_column("┃ Indicators ┃ 199 ┃ 400 (from strategy) ┃ 499 ┃\n│ trend │ nan% │ nan% │ 3.0% │\n│ flag │ nan% │ nan% │ nan% │\n│ ema │ 9% │ - │ - │\n", 400)
check("values that can't be compared: the next longer warm-up decides, or none; '-' means no difference", t == [("trend", 3.0), ("flag", None), ("ema", 0.0)], t)
lab.sh = lambda cmd, timeout=0: (0, log_line(400) + BOX.replace("%s", "0.424"))
v, d = lab.wu_run("Bot", END - dt.timedelta(days=20), END)
check("off by 15% at 199 but 0.4% at its own 400: it passes", v is True and d["worst_diff_pct"] == 0.424 and d["startup"] == 400 and d["timeframe"] == "5m" and d["indicators"] == 2, (v, d))

# ---- what a live bot gets ----
check("spot: one Binance call is 1,000 candles, the last one still open", [lab.live_warmup(n) for n in (0, 30, 400, 999, 1000, 1500)] == [999, 999, 999, 999, 1999, 1999])
call = lab.LIVE_CALL; lab.LIVE_CALL = 499
check("futures: one call is 499", [lab.live_warmup(n) for n in (0, 30, 498, 499, 800)] == [498, 498, 498, 997, 997]); lab.LIVE_CALL = call
W = {"declared": 30, "used": 999, "timeframe": "1d"}
a = lab.warm_args(W, END); check("the replay gets a config that sets it", a[0] == "-c" and json.load(open(a[1])) == {"startup_candle_count": 999}, a)
lab.candles_before = lambda tf, start: 640
check("fewer candles on disk than that: as many as there are, so the record keeps its first day", lab.warm_n(W, END) == 640)
lab.candles_before = lambda tf, start: 12
check("but never less than the file asks for", lab.warm_n(W, END) == 30)
check("no warm-up set: nothing is added", lab.warm_args(None, END) == [] and lab.warm_args({}, END) == [])
lab.candles_before = lambda tf, start: 100000

# ---- a failed check moves the bot to a live bot's warm-up, once, and it is checked again ----
m = {"recursive_tries": 2}; lab.apply_warmup(m, False, {"startup": 30, "timeframe": "5m", "worst_diff_pct": 9.0}, END)
check("a bot that fails at its own number gets 999 and a new check", m["warmup"]["used"] == 999 and m["warmup"]["declared"] == 30 and m["recursive_ok"] is None and m["recursive_tries"] == 0, m)
lab.apply_warmup(m, False, {"declared_startup": 30, "checked_with": 999, "worst_diff_pct": 140.0}, END)
check("if it still fails, that is the verdict", m["recursive_ok"] is False and m["warmup"]["since"] == str(END), m)
m = {}; lab.apply_warmup(m, True, {"startup": 30, "timeframe": "5m"}, END)
check("a bot that passes keeps its own warm-up", m["recursive_ok"] is True and "warmup" not in m, m)
m = {"frozen": {"kind": "graveyard"}}; lab.apply_warmup(m, False, {"startup": 30, "timeframe": "5m"}, END)
check("a frozen record is not reopened", m["recursive_ok"] is False and "warmup" not in m, m)
seen = []
def sh_warm(cmd, timeout=0): seen.append(cmd); return 0, log_line(999) + BOX.replace("%s", "0.004")
lab.sh = sh_warm; v, d = lab.wu_run("Bot", END - dt.timedelta(days=20), END, warm=W)
check("the second check runs with that warm-up and says so", v is True and "startup-999.json" in " ".join(seen[0]) and d["checked_with"] == 999 and d["declared_startup"] == 30 and "startup" not in d, d)

# ---- failed checks are read again, once ----
reg = {"strategies": {"F": {"recursive_ok": False, "recursive_tries": 2, "check_round": 9}, "P": {"recursive_ok": True, "check_round": 9}}}
check("every failed check is run again once", lab.new_check_round(reg) is True and reg["strategies"]["F"]["recursive_ok"] is None and reg["strategies"]["F"]["recursive_tries"] == 0
      and reg["strategies"]["P"]["recursive_ok"] is True, reg)
reg["strategies"]["F"]["recursive_ok"] = False
check("and only once", lab.new_check_round(reg) is False and reg["strategies"]["F"]["recursive_ok"] is False)

# ---- the replay and its fixed past ----
cmds = []
lab.parse_last_backtest = lambda bdir=None: {"strategy": {"Bot": {"trades": [], "timeframe": "5m", "total_trades": 0, "profit_total": 0.0}}}
lab.marked_drawdown = lambda s: 0.0
lab.sh = lambda cmd, timeout=0: (cmds.append(cmd) or (0, log_line(30)))
r = lab.backtest("Bot", END); check("without it the command is unchanged, and the file's own number is noted", not any("startup-" in x for x in cmds[-1]) and r["asks_for"] == 30, (cmds[-1], r))
r = lab.backtest("Bot", END, warm=W)
check("with it the config comes after the Lab's own, so it wins", cmds[-1].index(lab.warm_args(W, END)[1]) > cmds[-1].index(lab.CFG) and "asks_for" not in r, cmds[-1])
r = lab.backtest("Bot", END, keep=True); check("a forward record carries no extra field", "asks_for" not in r)
meta = {"added": "2026-12-01", "recursive_ok": True}
ck = lab.make_ck("Bot", {"trades": [], "timeframe": "5m"}, 1764633600000, meta, "abc", None, "2026.10")
check("a fixed past made before stays valid", "warmup" not in ck and lab.ck_valid(ck, meta, "abc", None, "2026.10") is None)
check("and is dropped once the warm-up changes", lab.ck_valid(ck, dict(meta, warmup=W), "abc", None, "2026.10") == "warm-up changed")
ck = lab.make_ck("Bot", {"trades": [], "timeframe": "5m"}, 1764633600000, dict(meta, warmup=W), "abc", None, "2026.10")
check("one made with it is valid with it", ck["warmup"] == 999 and lab.ck_valid(ck, dict(meta, warmup=W), "abc", None, "2026.10") is None)

# ---- the stage rule for files that ask for none ----
base = {"days_live": 40, "lookahead_bias": False, "recursive_ok": True, "live": {"trades": 50, "timeframe": "1h"}, "recursive_detail": {"declared_startup": 0, "checked_with": 999},
        "realism": {"after_costs": {"profit_total_stressed": 0.05}, "holding": {"holding_matched": 0.01}, "twins": {"beat_share": 0.99}}}
st, needs = lab.realism.stage(base); check("asks for none and was replayed that way: not a candidate", st == "testing" and any("declares none" in x for x in needs), needs)
st, needs = lab.realism.stage(dict(base, warmup=dict(W, declared=0))); check("replayed with a live bot's: it can be one", st == "candidate", (st, needs))
src = open(os.path.join(os.path.dirname(os.path.abspath(lab.__file__)), "lab.py")).read()
lg = src[src.index("def run_league"):] if "def run_league" in src else src[src.index("# ---- AI league"):src.index("def check_end")]
check("the AI league's replays are not changed", "warm=" not in lg[:lg.find("\ndef ", 10)], "")
print("FAILURES:", bad); sys.exit(1 if bad else 0)
