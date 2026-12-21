#!/usr/bin/env python3
"""Checks between runs keep out of both daily runs (2026-12-21): LAB_CHECK_QUIET (UTC hours, default 2-6)."""
import datetime as dt, importlib, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strategy-lab"))
fails = []
def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + str(extra)))
    if not cond: fails.append(name)
os.environ["LAB_RUN_HOUR"] = "4"  # the leverage board's lab
import lab
importlib.reload(lab)
E = lambda t: (t - dt.datetime(1970, 1, 1)).total_seconds()
d = dt.datetime(2026, 12, 21)
check("default window 02:00-06:00 UTC", lab.CHECK_QUIET == (2, 6), lab.CHECK_QUIET)
n = d.replace(hour=0, minute=30)
check("at 00:30 a check must end by 02:00, before the spot run (not 04:00, its own)", lab.check_deadline(n) == E(d.replace(hour=2)))
n = d.replace(hour=3, minute=10)
check("inside the window: no time, so no check starts", lab.check_deadline(n) == E(n))
n = d.replace(hour=7)
check("after the window: until 02:00 the next day", lab.check_deadline(n) == E((d + dt.timedelta(days=1)).replace(hour=2)))
check("lookahead_backlog starts nothing inside the window", lab.lookahead_backlog(lab.check_deadline(d.replace(hour=3))) is False)
check("a check needs room for a retried check (2x the time limit)", lab.lookahead_backlog(E(dt.datetime.utcnow()) + lab.BT_TIMEOUT + 600) is False)
check("parsing", lab._quiet("") is None and lab._quiet("6-2") is None and lab._quiet("1-5") == (1, 5))
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
