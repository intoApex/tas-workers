#!/usr/bin/env python3
"""The long record in the Lab's entry test (2026-12-29): who starts, who doesn't, and that it only counts for the very same file."""
import datetime as dt, hashlib, json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strategy-lab"))
fails = []
def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + str(extra)[:300]))
    if not cond: fails.append(name)
import lab
d = dt.date(2026, 12, 30)
L = lambda result, days=1771, trades=300, peeks=False, fine=True, **k: {"since": "2022-01-01", "days": days, "trades": trades, "result": result, "peeks": peeks, "minute_by_minute": fine, **k}
v = lab.long_verdict
check("up over two years, minute by minute, clean: good", v(L(0.5)) == "good")
check("not good without the minutes, or with under two years or 50 trades", [v(L(0.5, fine=False)), v(L(0.5, days=700)), v(L(0.5, trades=49))] == [None] * 3)
check("a lookahead check that found no answer doesn't keep it out: the Lab checks it again before any stage", v(L(0.5, peeks=None)) == "good")
check("a file that reads the future says nothing either way", v(L(900.0, peeks=True)) is None and v(L(-0.99, peeks=True)) is None)
check("candle by candle it takes two years to call it bad", v(L(-0.55, days=400, fine=False)) is None and v(L(-0.8, days=730, fine=False)) == "bad")
check("half its money a year or more, over a year: bad", v(L(-0.55, days=365)) == "bad" and v(L(-0.97)) == "bad" and v(L(-1.0)) == "bad")
check("down, but less than that: the 45 days decide", v(L(-0.9)) is None and v(L(-0.45, days=365)) is None)
check("under a year, or too few trades: the 45 days decide", v(L(-0.9, days=300)) is None and v(L(-0.99, trades=20)) is None and v(None) is None)
check("per year", abs(lab.long_yearly(L(0.21, days=730)) - 0.1) < 1e-9 and lab.long_yearly(L(-1.0)) == -1.0)
quiet = {"status": "ok", "profit_total": 0.0, "trades": 0, "timeframe": "5m"}; poor = {"status": "ok", "profit_total": -0.3, "trades": 40, "timeframe": "5m"}; fine = {"status": "ok", "profit_total": 0.05, "trades": 40, "timeframe": "5m"}
check("a good one starts, quiet or poor lately", lab.park_new(quiet, d, L(0.5)) is None and lab.park_new(poor, d, L(0.5)) is None)
p = lab.park_new(fine, d, L(-0.98))
check("a bad one doesn't, whatever its last 45 days say, and the reason says what it lost", p["long"] and "into $20 from January 1, 2022, just after" in p["why"] and p["retest_on"] == "2027-12-30", p)
check("without a long record nothing changes", lab.park_new(fine, d) is None and lab.park_new(quiet, d)["quiet"] and "at or below" in lab.park_new(poor, d)["why"])
check("one that didn't run stays an error", lab.park_new({"status": "error"}, d, L(-0.99)) is None)
z = {"status": "ok", "profit_total": 0.0, "trades": 0}
check("a good one isn't parked for 60 quiet days, any other is", lab.park_running(z, 60, d, L(0.5)) is None and lab.park_running(z, 60, d, L(-0.1))["quiet"])
check("a good one is still parked when its own forward record fails", lab.park_running({"status": "ok", "profit_total": -0.4, "trades": 9}, 40, d, L(0.5)) is not None)
# the years decide who starts (2026-12-30)
Y = lambda a, b, fine=True, **k: L(a, fine=fine, then={"result": b, "minute_by_minute": fine}, steady=k.pop("steady", 1.0), **k)
E = lab.long_entry
check("up, or down by less than 15%, on one coin list is enough to start; worse on both is not", [E(Y(0.2, -0.3)), E(Y(-0.3, 0.2)), E(Y(-0.14, -0.6)), E(Y(-0.6, -0.14)), E(Y(-0.15, -0.15)), E(Y(-0.3, -0.2))] == [True] * 4 + [False] * 2)
check("no word on a young or quiet file, one not run on both lists, or one that reads the future", [E(Y(-0.5, -0.5, days=364)), E(Y(-0.5, -0.5, trades=29)), E(L(-0.5)), E(Y(9, 9, peeks=True)), E(None)] == [None] * 5)
check("up on one list: it starts, whatever its last 45 days", lab.park_new(quiet, d, Y(-0.1, 0.2)) is None and lab.park_new(poor, d, Y(0.1, -0.2, fine=False)) is None)
w = lab.park_new(fine, d, Y(-0.3, -0.6))
check("down on both: it doesn't, and the reason has both numbers", w and w["long"] and "4.9 years" in w["why"] and "into $700 on today's coins and into $400" in w["why"] and w["retest_on"] == "2027-12-30", w)
rk = [lab.start_rank({"profit_total": 0.0}, Y(0.5, 0.5, steady=2.0)), lab.start_rank({"profit_total": 0.0}, Y(0.5, 0.5, steady=1.0)), lab.start_rank({}, Y(0.5, -0.5, steady=3.0)), lab.start_rank({}, Y(-0.1, 0.5, steady=9.0)), lab.start_rank({"profit_total": 0.9}, None), lab.start_rank({"profit_total": 0.1}, None)]
check("who starts first: solid by steadiness, good, up on one list, then the best 45 days", rk == sorted(rk, reverse=True) and len(set(rk)) == 6, rk)
lv = lambda pt: {"status": "ok", "profit_total": pt, "trades": 9, "market_change": 0.0}
check("a solid one is parked at -30%, a good one at the bar", lab.park_running(lv(-0.29), 90, d, Y(0.5, 0.5)) is None and lab.park_running(lv(-0.31), 90, d, Y(0.5, 0.5)) is not None and lab.park_running(lv(-0.2), 90, d, Y(0.5, -0.5)) is not None)
with tempfile.TemporaryDirectory() as t:
    lab.LONG_FILE = os.path.join(t, "long.json"); lab.UD = t; os.makedirs(os.path.join(t, "queue"))
    check("no file: no long records", lab.long_records() == {} and lab.long_of({}, "A") is None)
    raw = b"class Q: pass\n"; open(os.path.join(t, "queue", "q.py"), "wb").write(raw); q = hashlib.sha256(raw).hexdigest()
    json.dump({"records": {"a" * 64 + ":A": L(0.5), "b" * 64 + ":B": L(0.5), q + ":Q": L(0.5), "c" * 64 + ":R": L(0.5)}}, open(lab.LONG_FILE, "w"))
    reg = {"sha256": {"a.py": "a" * 64, "b.py": "x" * 64, "r.py": "y" * 64}, "strategies": {"A": {"file": "a.py"}, "B": {"file": "b.py"}, "R_by_bob": {"file": "r.py"}}, "renamed": {"R_by_bob": {"class": "R", "sha256": "c" * 64}}}
    check("it counts for the same file", lab.long_of(reg, "A") is not None)
    check("not for another file with the same name", lab.long_of(reg, "B") is None)
    check("a renamed bot is matched on its author's file", lab.long_of(reg, "R_by_bob") is not None)
    check("a waiting file is matched on its own", lab.long_of(reg, "Q", "q.py") is not None and lab.long_of(reg, "Q") is None)
    # parked bots with a good long record start again tomorrow, quiet ones too; the bad ones and the rest stay
    P = lambda **k: {"parked": {"on": "2026-12-23", "kind": "backtest", "retest_on": "2027-01-22", "why": "x", **k}}
    reg["strategies"] = {"A": dict(P(quiet=True), file="a.py"), "B": dict(P(quiet=True), file="b.py"), "C": dict(P(long=True), file="c.py")}
    r, near = lab.bar_moved(reg, {}, d)
    check("only the good one is brought forward", near == ["A"] and reg["strategies"]["A"]["parked"]["retest_on"] == "2026-12-31" and reg["strategies"]["B"]["parked"]["retest_on"] == "2027-01-22", (near, reg["strategies"]))
    # what the old rule about few trades turned away comes back, the steadiest years first; what the years refuse stays
    json.dump({"records": {"a" * 64 + ":A": Y(0.5, 0.5, steady=1.0), "b" * 64 + ":B": Y(-0.2, 0.3), "c" * 64 + ":C": Y(-0.2, -0.3), "e" * 64 + ":E": Y(0.5, 0.5, steady=2.0), q + ":Q": L(0.5)}}, open(lab.LONG_FILE, "w")); os.utime(lab.LONG_FILE, (1, 1))
    reg["sha256"] = {x + ".py": x * 64 for x in "abce"}; reg["strategies"] = {x.upper(): dict(P(quiet=True), file=x + ".py") for x in "abce"}; reg["strategies"].update(D=dict(P(quiet=True), file="d.py"), F=dict(P(quiet=True), file="f.py"))
    b2 = lambda n: {"backtest": {"status": "ok", "profit_total": 0.0, "trades": n, "timeframe": "5m", "market_change": 0.1}}
    r, near = lab.bar_moved(reg, {"C": b2(4), "D": b2(4), "F": b2(0)}, d)
    check("back tomorrow: up over the years, steadiest first, then a young one with a few trades", near == ["E", "A", "B", "D"], near)
    # a file too young for a record, run over the years its author could see: failing even there keeps it out, being up there means nothing
    old = lab.LONG_FILE; lab.LONG_FILE = os.path.join(t, "past.json"); X = lambda a, b, days=1771, n=200: {"days": days, "trades": n, "result": a, "then": b}
    json.dump({"past": {"a" * 64 + ":A": X(-0.9, -0.8), "b" * 64 + ":B": X(2.0, 1.0), "c" * 64 + ":C": X(-0.9, -0.1), "e" * 64 + ":E": X(-0.9, -0.9, n=20), q + ":Q": X(-0.5, -0.6)}, "records": {}}, open(lab.LONG_FILE, "w"))
    reg2 = {"sha256": {x + ".py": x * 64 for x in "abce"}, "strategies": {x.upper(): {"file": x + ".py"} for x in "abce"}}; pl = lambda n, f=None: lab.past_lost(reg2, n, f)
    check("only a loss of over 15% on both lists, over a year and 30 trades, counts", [bool(pl(n)) for n in "ABCE"] == [True, False, False, False] and bool(pl("Q", "q.py")) and pl("Z") is None)
    good = {"status": "ok", "profit_total": 0.4, "trades": 20, "timeframe": "5m", "market_change": 0.0}; w = lab.park_new(good, d, None, pl("A"))
    check("then it doesn't start, whatever its last 45 days say, and the reason has both numbers", w and w["past"] and "$100 on today's coins" in w["why"] and "$200 on the coins" in w["why"], w)
    check("being up over those years changes nothing: the 45 days decide", lab.park_new(good, d, None, pl("B")) is None and lab.park_new(dict(good, profit_total=-0.5), d, None, pl("B")) is not None)
    check("a long record comes first", lab.park_new(good, d, Y(0.5, 0.5), pl("A")) is None)
    check("it is not a long record: nothing of it reaches the bot's page", lab.long_of(reg2, "A") is None)
    lab.LONG_FILE = old
    # the queue: the good long record goes first
    os.makedirs(os.path.join(t, "strategies")); lab.PUB = t; lab.GATE_BETWEEN = True; lab.COLLECTION_PER_DAY = 1
    pre = lambda pt, n=40: {"on": "2026-12-30", "bt": {"status": "ok", "profit_total": pt, "trades": n, "timeframe": "5m"}}
    open(os.path.join(t, "queue", "w.py"), "w").write("class W: pass\n")
    reg.update(files={}, queue={"q.py": {"label": "l1", "classes": ["Q"], "pretest": {"Q": pre(-0.02, 2)}}, "w.py": {"label": "l2", "classes": ["W"], "pretest": {"W": pre(0.4)}}})
    lab.start_queued(reg, d)
    check("a quiet bot that is up for years starts before one with a great 45 days", os.path.exists(os.path.join(t, "strategies", "q.py")) and "w.py" in reg["queue"], list(reg["queue"]))
f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strategy-lab", "long-records.json")
if os.path.exists(f):
    j = json.load(open(f)); rows = j["records"]
    check(f"the file itself: {len(rows)} records, each complete", all(len(k.split(":")[0]) == 64 and r["days"] > 0 and r["result"] >= -1 and r["trades"] >= 0 and dt.date.fromisoformat(r["since"]) >= dt.date(2022, 1, 1) for k, r in rows.items()))
    n = [v(r) for r in rows.values()]; check(f"{n.count('good')} good, {n.count('bad')} bad, {n.count(None)} undecided", sum(E(r) is True for r in rows.values()) >= 100 and sum(E(r) is False for r in rows.values()) >= 300 and n.count("good") >= 5 and n.count("bad") >= 100, (n.count("good"), n.count("bad")))
# the leverage board's own file (2027-01-02)
g = f.replace("long-records.json", "long-records-futures.json"); k = json.load(open(g))["records"]
check(f"the leverage board's file: {len(k)} records, each complete", len(k) > 250 and all(len(a.split(":")[0]) == 64 and r["days"] >= 30 and -1 <= r["result"] and 0 <= r["shorts"] <= r["trades"] and r["liquidated"] <= r["trades"]
      and ("minute_by_minute" in r) and (r["then"] is None or set(r["then"]["years"]) == set(r["years"])) for a, r in k.items()))
check("more than 50 times the money is never anybody's skill", all(r["peeks"] is True for r in k.values() if r["result"] > 50))
import subprocess
q = lambda mode: subprocess.run([sys.executable, "-c", "import lab; print(lab.LONG_FILE)"], capture_output=True, text=True, cwd=os.path.dirname(os.path.abspath(f)), env=dict({x: y for x, y in os.environ.items() if x != "LAB_LONG_RECORDS"}, LAB_MODE=mode)).stdout.strip()
check("each board reads its own years", q("spot").endswith("/long-records.json") and q("futures").endswith("/long-records-futures.json"), (q("spot"), q("futures")))
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
