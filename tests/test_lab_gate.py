#!/usr/bin/env python3
"""The gate between the daily runs (2026-12-23): queued files get their 45-day backtest while the lab is idle, and the daily run
only takes in what has one. Freqtrade is stubbed here; the whole path (queue, gate, daily run, first record day, retest) was
run with the real Freqtrade 2026.10 on made-up candles when this was written."""
import datetime as dt, json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "strategy-lab"))
fails = []
def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + str(extra)[:400]))
    if not cond: fails.append(name)
import lab
T = tempfile.mkdtemp(); lab.UD = os.path.join(T, "ud"); lab.PUB = os.path.join(T, "pub"); lab.REG = os.path.join(lab.UD, "registry.json")
lab.COLLECTIONS = os.path.join(T, "coll"); lab.CHECK_WORKERS = 2; lab.PINNED = []
for d in (lab.COLLECTIONS, lab.PUB, os.path.join(lab.UD, "queue"), os.path.join(lab.UD, "strategies")): os.makedirs(d)
today = dt.datetime.utcnow().date(); FAR = time.time() + 1e7
code = lambda c, extra="": f"from freqtrade.strategy import IStrategy\nclass {c}(IStrategy):\n    stoploss = -0.1\n{extra}"
ok = lambda p, t=50, **k: dict({"status": "ok", "profit_total": p, "trades": t, "timeframe": "1h", "max_drawdown": 0.1, "asks_for": 30}, **k)
WANT = {"Best": ok(0.4), "Fine": ok(0.1, 60), "Edge": ok(-0.1, 70), "Weak": ok(-0.3), "Quiet": ok(0.0, 2), "Broken": {"status": "error", "error": "Freqtrade stopped on this strategy: ValueError: x"},
        "Copy": ok(0.4), "Hog": {"status": "killed", "error": "stopped by the system"}, "Slow": {"status": "timeout", "error": "did not finish in 900 seconds"},
        "PairA": ok(0.2, 33), "PairB": ok(-0.9, 34)}
calls = []
def fake(n, start, tf=None, market=False, end=None, keep=False, detail=None, bdir=None, timeout=None, spath=None, wallet=None, warm=None):
    calls.append((n, detail, spath and sorted(f for f in os.listdir(spath) if f.endswith(".py")), end))
    if n == "OneMinuteSlow": return {"status": "timeout", "error": "x"} if detail else ok(0.05, 44)
    return dict(WANT[n])
lab.backtest = fake
def queue(reg, name, classes=None, text=None, prio=0, day="2026-12-21"):
    open(os.path.join(lab.UD, "queue", name + ".py"), "w").write(text or code(name))
    reg["queue"][name + ".py"] = {"label": "a/one@x:" + name + ".py", "queued": day, "priority": prio, **({"classes": classes} if classes else {})}
reg = {"files": {}, "strategies": {}, "data_through": str(today), "queue": {}, "queued_classes": ["Broken", "Best"]}
for n in ("Best", "Fine", "Edge", "Weak", "Quiet", "Broken", "Copy", "Hog", "Slow", "OneMinuteSlow"): queue(reg, n, [n], prio=5 if n == "Weak" else 0)
queue(reg, "Pair", None, code("PairA") + "class PairB(PairA):\n    stoploss = -0.2\n")          # queued before Dec 23: its classes are not kept yet
queue(reg, "Sneaky", None, "import logging\n" + code("Sneaky") + "x = logging.sys.modules\n")  # admitted by the old read, refused by today's
lab.save_json(lab.REG, reg)
check("no round without time for two full backtests before the next run", lab.gate_round(time.time() + 600) is False and not calls)
check("the first round tests the highest priority first, as many as there are workers", lab.gate_round(FAR) and calls[0][0] == "Weak" or calls[1][0] == "Weak", calls)
check("... minute by minute, each file alone in its folder, to the last day of candles", len(calls) == 2 and all(c[1] == "1m" and len(c[2]) == 1 and c[3] == today for c in calls), calls)
while lab.gate_round(FAR): pass
r = json.load(open(lab.REG)); q = r["queue"]; rej = r["rejected"]
check("every waiting file has its backtest or a reason", set(q) == {"Best.py", "Fine.py", "Edge.py", "Weak.py", "Quiet.py", "OneMinuteSlow.py", "Pair.py"}, list(q))
check("one that doesn't run isn't admitted, with Freqtrade's reason, and its name is free again", "ValueError" in rej["a/one@x:Broken.py"] and r["queued_classes"] == ["Best"], rej)
check("one that never finishes isn't admitted either", "did not finish" in rej["a/one@x:Slow.py"])
check("one that is killed gets a second try, then goes", "stopped by the system" in rej["a/one@x:Hog.py"] and sum(c[0] == "Hog" for c in calls) == 2, [c[0] for c in calls])
check("the same trades and result as another: not admitted, and it says whose", "exactly the same trades and result as Best" in rej["a/one@x:Copy.py"], rej)
check("a file admitted before the stricter read is read again before it runs", rej["a/one@x:Sneaky.py"] == "uses modules" and not any(c[0] == "Sneaky" for c in calls), rej)
check("both strategies of a two-strategy file are tested", set(q["Pair.py"]["pretest"]) == {"PairA", "PairB"})
check("too slow minute by minute: tested candle by candle, and remembered", q["OneMinuteSlow.py"]["pretest"]["OneMinuteSlow"].get("detail_off", "").startswith("minute by minute was too slow"))
d = r["gate_days"][str(today)]
check("the day's count adds up", d == {"tested": 12, "past_the_gate": 5, "parked": 3, "did_not_run": 3, "same_as_another": 1, "retests": 0}, d)
p = json.load(open(os.path.join(lab.PUB, "queue.json")))
check("queue.json says how many wait and what comes next", p["waiting_for_a_backtest"] == 0 and p["past_the_gate_waiting_to_start"] == 5 and p["strategies"][0]["strategy"] == "Best"
      and {x["strategy"]: x["next"] for x in p["strategies"]}["Weak"] == "parked", p)
# the daily run
lab.COLLECTION_PER_DAY = 2
n = lab.start_queued(r, today); here = set(os.listdir(os.path.join(lab.UD, "strategies")))
check("the daily run starts the best backtests first, up to the limit, and lists the parked ones on top", here == {"Best.py", "Pair.py", "Weak.py", "Quiet.py"} and n == 4, here)
check("their backtests go with them", set(r["pretests"]) == {"Best", "PairA", "PairB", "Weak", "Quiet"} and r["pretests"]["Best"]["file"] == "Best.py" and r["pretests"]["Best"]["bt"]["as_of"] == str(today) and r["pretests"]["Best"]["asks"] == 30)
check("the others wait", set(r["queue"]) == {"Fine.py", "Edge.py", "OneMinuteSlow.py"})
lab.COLLECTION_PER_DAY = 60; lab.ROOM_TIGHT = 1
json.dump({"seconds": lab.RUN_ROOM + 1}, open(os.path.join(lab.PUB, "status.json"), "w"))
lab.start_queued(r, today)
check("after a run that took too long, only a few start", set(r["queue"]) == {"Edge.py", "OneMinuteSlow.py"} and lab.starts_allowed() == 1, list(r["queue"]))
late = today + dt.timedelta(days=lab.GATE_FRESH_DAYS + 3)
check("a backtest that got old starts nothing, and is done again", lab.start_queued(r, late) == 0 and {j[1] for j in lab.gate_jobs(r, late)} == {"Edge", "OneMinuteSlow"})
queue(r, "New", ["New"]); r["strategies"] = {"Old": {"parked": {"retest_on": str(today + dt.timedelta(days=1)), "kind": "backtest"}}, "Later": {"parked": {"retest_on": str(today + dt.timedelta(days=5))}},
                                            "Gone": {"retired": "x", "parked": {"retest_on": str(today)}}}
check("untested files come first, then parked bots due tomorrow", [j[:2] for j in lab.gate_jobs(r, today)] == [("new", "New"), ("retest", "Old")], lab.gate_jobs(r, today))
WANT["New"] = ok(0.01, 12); WANT["Old"] = ok(0.02, 40); lab.save_json(lab.REG, r); lab.gate_round(FAR); r = json.load(open(lab.REG))
check("the retest waits with the bot for the daily run", r["strategies"]["Old"]["pretest"]["bt"]["profit_total"] == 0.02 and lab.pretest_fresh(r["strategies"]["Old"]["pretest"], today + dt.timedelta(days=1)))
# new collections are read between the runs, one that can't be fetched once a day
json.dump({"repo": "b/two", "commit": "b" * 40}, open(os.path.join(lab.COLLECTIONS, "b.json"), "w")); got = []
lab.fetch_pinned = lambda reg, pinned=True, collections=None: got.append([c[0] for c in collections])
check("a new collection is read between the runs", lab.gate_round(FAR) and got == [["b/two"]], got)
lab.gate_round(FAR); check("... and not again the same day if it couldn't be fetched", got == [["b/two"]], got)
lab.GATE_BETWEEN = False
check("switched off, nothing runs between the runs", lab.gate_round(FAR) is False)
# the stricter read
bad = lambda body, imp="": lab.admit(f"import logging, json, operator\nimport pandas as pd\nimport numpy as np\n{imp}\n" + code("X", "    def f(self, d):\n        return " + body + "\n"))[0]
for body in ("pd.io.common.os.listdir('/')", "logging.sys.modules['os']", "json.codecs.open('/x')", "logging.FileHandler('/x')", "operator.attrgetter('os')(pd)", "pd.eval('1')", "d.query('@pd.x')", "np.f2py.compile('x')"):
    check("refused: " + body, bad(body), bad(body))
check("refused: the logging and scipy side doors", bad("1", "import logging.handlers") and bad("1", "from scipy import io") and bad("1", "import scipy.io"))
check("still fine: what strategies use", bad("d.open.rolling(3).mean() + np.lib.stride_tricks.sliding_window_view(d['close'], 3)") is None and bad("logging.getLogger(__name__).info('x')", "import talib.abstract as ta\nfrom scipy.signal import argrelextrema") is None)
src = open(os.path.join(HERE, "..", "strategy-lab", "lab.py")).read()
check("the daily run uses the backtest only for a bot without a record or an earlier backtest", 'if not pretest_fresh(pre, today) or pr.get("backtest"): pre = None' in src)
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
