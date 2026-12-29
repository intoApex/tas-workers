#!/usr/bin/env python3
"""The gate before the forward test (2026-12-21): park_new, park_running and park_exempt. The whole path (parked before a
record, retested and started again, a running record parked and later started again with its earlier record kept) was run
through run_once() with the offline harness (strategy-lab/harness, LAB_PARK_BAR=0.99 / -0.99) when this was written."""
import datetime as dt, json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strategy-lab"))
fails = []
def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + str(extra)))
    if not cond: fails.append(name)
import lab
d = dt.date(2026, 12, 22)
check("the bar is -15% by default, 30 days for a running record, a retest every 30 days", lab.PARK_BAR == -0.15 and lab.PARK_AFTER_DAYS == 30 and lab.PARK_RETEST_DAYS == 30)
p = lab.park_new({"status": "ok", "profit_total": -0.22}, d)
check("a new bot at -22% is parked, with the reason and its retest day", p and p["kind"] == "backtest" and "-22.0%" in p["why"] and p["retest_on"] == "2027-01-21", p)
check("exactly -15% is parked (the bar is 'more than -15%')", lab.park_new({"status": "ok", "profit_total": -0.15}, d) is not None)
check("-14.9% starts", lab.park_new({"status": "ok", "profit_total": -0.149}, d) is None)
# the bar follows the market (2026-12-24)
bt = lambda pt, m, **k: dict({"status": "ok", "profit_total": pt, "market_change": m, "trades": 50, "timeframe": "1h"}, **k)
check("the coins fell 32%: the bar is -32%, so a bot at -22% starts", lab.park_bar(-0.32) == -0.32 and lab.park_new(bt(-0.22, -0.32), d) is None)
w = lab.park_new(bt(-0.35, -0.32), d)
check("... and one that did worse than its coins is parked, with the bar and the reason", w and w["bar"] == -0.32 and "-35.0%" in w["why"] and "the -32.0% bar (what its coins did over the same days)" in w["why"], w)
check("the coins rose or fell a little: the bar stays at -15%", lab.park_bar(0.4) == -0.15 and lab.park_bar(-0.05) == -0.15 and lab.park_new(bt(-0.16, 0.4), d) and "the -15% bar for" in lab.park_new(bt(-0.16, 0.4), d)["why"])
check("a crash never takes the bar below -40%", lab.park_bar(-0.7) == -0.40 and lab.park_new(bt(-0.45, -0.7), d) and "the bar stops there" in lab.park_new(bt(-0.45, -0.7), d)["why"])
check("no market figure, or a broken one: -15%", lab.park_bar(None) == lab.park_bar("x") == lab.park_bar(float("nan")) == -0.15)
check("too quiet is still too quiet, whatever the coins did", lab.park_new(bt(-0.02, -0.32, trades=0), d)["quiet"])
check("a backtest that didn't run parks nothing", lab.park_new({"status": "error"}, d) is None and lab.park_new({"status": "ok"}, d) is None)
# too quiet to test (2026-12-22)
n = lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "5m"}, d)
check("a new bot with no trade in 45 days is parked as too quiet, with the reason", n and n["quiet"] and n["kind"] == "backtest" and "made no trade;" in n["why"] and "needs 1 " in n["why"], n)
check("3 trades are enough on spot since December 30: the good bots trade seldom", lab.park_new({"status": "ok", "profit_total": 0.02, "trades": 3, "timeframe": "5m"}, d) is None)
b = lab.park_new({"status": "ok", "profit_total": 0.3, "trades": 151, "timeframe": "5m"}, d)
check("more than 150 trades in 45 days are too many, even when they made money", b and b["busy"] and "151 trades" in b["why"] and lab.park_new({"status": "ok", "profit_total": 0.3, "trades": 150, "timeframe": "5m"}, d) is None, b)
check("... with no trade at all too", "made no trade;" in lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "1h"}, d)["why"])
check("10 trades start", lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 10, "timeframe": "1h"}, d) is None)
check("4h needs one too; a daily bot may sit in cash", lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 1, "timeframe": "4h"}, d) is None and lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "4h"}, d)
      and lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "1d"}, d) is None)
check("the -15% reason comes first", "at or below" in lab.park_new({"status": "ok", "profit_total": -0.3, "trades": 1, "timeframe": "1h"}, d)["why"])
z = lab.park_running({"status": "ok", "profit_total": 0.0, "trades": 0}, 60, d)
check("a running bot with no trade in 60 days is parked", z and z["quiet"] and z["kind"] == "record" and "no trade in 60 days" in z["why"], z)
check("... not at 59 days, and not with one trade", lab.park_running({"status": "ok", "profit_total": 0.0, "trades": 0}, 59, d) is None and lab.park_running({"status": "ok", "profit_total": 0.0, "trades": 1}, 70, d) is None)
check("a running record at -16% after 29 days keeps running", lab.park_running({"status": "ok", "profit_total": -0.16}, 29, d) is None)
q = lab.park_running({"status": "ok", "profit_total": -0.16}, 30, d)
check("... and is parked at 30 days", q and q["kind"] == "record" and q["record_days"] == 30 and "-16.0%" in q["why"], q)
check("a record above the bar keeps running", lab.park_running({"status": "ok", "profit_total": -0.10}, 60, d) is None)
lv = lambda pt, m: {"status": "ok", "profit_total": pt, "market_change": m, "trades": 40}
check("a running record is held against its own coins too", lab.park_running(lv(-0.22, -0.34), 45, d) is None and lab.park_running(lv(-0.36, -0.34), 45, d)["bar"] == -0.34)
# bots the old bar parked (2026-12-24): records go on, backtests are run again tomorrow, the rest stay
pk = lambda kind, **k: dict({"on": "2026-12-22", "kind": kind, "why": "old bar", "retest_on": "2027-01-21"}, **k)
reg = {"strategies": {"RecUp": {"added": "2026-11-07", "parked": pk("record", record_days=45), "retest_tries": 1}, "RecDown": {"added": "2026-11-07", "parked": pk("record", record_days=45)},
                      "BtUp": {"parked": pk("backtest")}, "BtBest": {"parked": pk("backtest")}, "BtDown": {"parked": pk("backtest")}, "Quiet": {"parked": pk("backtest", quiet=True)},
                      "Gone": {"parked": pk("record", record_days=45), "retired": "x"}, "Soon": {"parked": pk("backtest", retest_on="2026-12-23")}, "Runs": {"added": "2026-11-07"}}}
prev = {"RecUp": {"live": lv(-0.22, -0.34)}, "RecDown": {"live": lv(-0.37, -0.34)}, "Gone": {"live": lv(-0.22, -0.34)}, "BtUp": {"backtest": bt(-0.30, -0.32)}, "BtBest": {"backtest": bt(-0.16, -0.32)},
        "BtDown": {"backtest": bt(-0.50, -0.32)}, "Quiet": {"backtest": bt(0.0, -0.32, trades=0)}, "Soon": {"backtest": bt(-0.2, -0.32)}, "Runs": {"live": lv(0.1, -0.34)}}
was = json.loads(json.dumps(reg)); got = lab.bar_moved(reg, prev, d); S = reg["strategies"]
check("a stopped record above the new bar goes on, from its own first day, and says so", got[0] == ["RecUp"] and "parked" not in S["RecUp"] and S["RecUp"]["added"] == "2026-11-07" and S["RecUp"]["resumed"] == {"on": "2026-12-22", "parked_on": "2026-12-22", "why": "old bar"}, S["RecUp"])
check("parked backtests above the new bar are run again tomorrow, furthest above their coins first", got[1] == ["BtBest", "BtUp"] and S["BtUp"]["parked"]["retest_on"] == "2026-12-23" and S["BtUp"]["parked"]["brought_forward"] == "2026-12-22", got)
check("worse than its coins, too quiet, retired, due already or running: untouched", all(S[k] == was["strategies"][k] for k in ("RecDown", "BtDown", "Quiet", "Gone", "Soon", "Runs")))
lab.RELEASE_PER_DAY = 1; r1 = json.loads(json.dumps(was)); check("no more than RELEASE_PER_DAY a run", lab.bar_moved(r1, prev, d)[1] == ["BtBest"])
check("a second look the same day changes nothing more", lab.bar_moved(r1, prev, d)[1] == ["BtUp"] and lab.bar_moved(r1, prev, d) == ([], []))
check("paid runs are never parked: closed and sealed files", lab.park_exempt({"source": "closed:x.py"}) and lab.park_exempt({"source": "sealed:y.py"}))
with tempfile.TemporaryDirectory() as t:
    lab.DESCRIBED = t
    json.dump({"TASPaid.py": {"paid": "0xabc", "on": "2026-12-22"}}, open(os.path.join(t, "paid.json"), "w"))
    pre = "tas-workers:strategy-lab/" + os.path.basename(t) + "/"
    check("a described file listed in paid.json is a paid run", lab.park_exempt({"source": pre + "TASPaid.py"}))
    check("a free described run is gated", not lab.park_exempt({"source": pre + "TASFree.py"}))
check("open and scouted bots are gated", not lab.park_exempt({"source": "freqtrade/freqtrade-strategies@abc:x.py"}) and not lab.park_exempt({"source": "tas-workers:strategy-lab/scouted/TASX.py"}))
check("the yardsticks keep running: holding BTC or five coins, and the leverage ladder", lab.park_exempt({}, "TASHoldBTC") and lab.park_exempt({}, "TASHoldTop5")
      and lab.park_exempt({}, "TASLevHoldBTC10x") and lab.park_exempt({}, "TASLevRsiDip1h3x") and not lab.park_exempt({}, "TASBtcRegime1d"))
# a parked bot that starts again: its earlier record stays a try in the luck adjustment (2026-12-22)
with tempfile.TemporaryDirectory() as t:
    lab.PUB = t; os.makedirs(os.path.join(t, "curves"))
    days = [(dt.date(2026, 11, 20) + dt.timedelta(days=i)).isoformat() for i in range(31)]
    json.dump({"daily": {"t": days, "equity": [1000 - 7 * i - (i % 3) for i in range(31)]}}, open(os.path.join(t, "curves", "Foo.json"), "w"))
    lab.keep_earlier_curve("Foo", 1)
    json.dump({"daily": {"t": days[:12], "equity": [1000 + i for i in range(12)]}}, open(os.path.join(t, "curves", "Foo.json"), "w"))  # its new record
    st, _ = lab.frozen_stats(lab.earlier_curve("Foo", 1), d)
    check("the earlier record's daily returns are still read after the restart", st and st["sr"] < 0 and st["days"] == 32, st)
    lab.keep_earlier_curve("Missing", 1)  # logged, never raises
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strategy-lab", "lab.py")).read()
check("every gate in run_once passes the bot's name", "park_exempt(meta)" not in src and src.count("park_exempt(meta, n)") >= 3)
check("run_once looks at parked bots again before the replays, and every gate goes through park_new or park_running", src.index("bar_moved(reg, prev, today); save_json") < src.index("def one(item, retry=False)") and "> PARK_BAR" not in src)
check("run_once keeps the earlier curve on a restart and counts it", "keep_earlier_curve(n, len(meta[" in src and "dstats[earlier_curve(n, k)] = st" in src)
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
