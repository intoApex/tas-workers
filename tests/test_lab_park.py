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
check("a backtest that didn't run parks nothing", lab.park_new({"status": "error"}, d) is None and lab.park_new({"status": "ok"}, d) is None)
# too quiet to test (2026-12-22)
n = lab.park_new({"status": "ok", "profit_total": 0.02, "trades": 3, "timeframe": "5m"}, d)
check("a new bot with 3 trades in 45 days is parked as too quiet, with the reason", n and n["quiet"] and n["kind"] == "backtest" and "only 3 trades" in n["why"] and "needs 10" in n["why"], n)
check("... with no trade at all too", "made no trade;" in lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "1h"}, d)["why"])
check("10 trades start", lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 10, "timeframe": "1h"}, d) is None)
check("4h needs 5; a daily bot may sit in cash", lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 5, "timeframe": "4h"}, d) is None and lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 4, "timeframe": "4h"}, d)
      and lab.park_new({"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "1d"}, d) is None)
check("the -15% reason comes first", "at or below" in lab.park_new({"status": "ok", "profit_total": -0.3, "trades": 1, "timeframe": "1h"}, d)["why"])
z = lab.park_running({"status": "ok", "profit_total": 0.0, "trades": 0}, 60, d)
check("a running bot with no trade in 60 days is parked", z and z["quiet"] and z["kind"] == "record" and "no trade in 60 days" in z["why"], z)
check("... not at 59 days, and not with one trade", lab.park_running({"status": "ok", "profit_total": 0.0, "trades": 0}, 59, d) is None and lab.park_running({"status": "ok", "profit_total": 0.0, "trades": 1}, 70, d) is None)
check("a running record at -16% after 29 days keeps running", lab.park_running({"status": "ok", "profit_total": -0.16}, 29, d) is None)
q = lab.park_running({"status": "ok", "profit_total": -0.16}, 30, d)
check("... and is parked at 30 days", q and q["kind"] == "record" and q["record_days"] == 30 and "-16.0%" in q["why"], q)
check("a record above the bar keeps running", lab.park_running({"status": "ok", "profit_total": -0.10}, 60, d) is None)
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
check("run_once keeps the earlier curve on a restart and counts it", "keep_earlier_curve(n, len(meta[" in src and "dstats[earlier_curve(n, k)] = st" in src)
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
