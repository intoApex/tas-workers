#!/usr/bin/env python3
"""Community collections from strategy-lab/collections/ (2026-12-21): every file valid; copies refused by code; each file to
the board it can run on; admitted files queued and started COLLECTION_PER_DAY a run, highest priority first."""
import datetime as dt, glob, io, json, os, sys, tempfile, zipfile, importlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "strategy-lab"))
fails = []
def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else " " + str(extra)[:300]))
    if not cond: fails.append(name)

import lab
cs = lab.load_collections()
files = glob.glob(os.path.join(HERE, "..", "strategy-lab", "collections", "*.json"))
check(f"every collection file is valid ({len(files)})", len(cs) == len(files) and len(cs) >= 1)
check("no repo twice at the same commit", len({(r, c) for r, c, *_ in cs}) == len(cs))
a = b"from freqtrade.strategy import IStrategy\nclass Alpha(IStrategy):\n    # a comment\n    minimal_roi = {'0': 0.1}\n    stoploss = -0.1\n"
b = b"from freqtrade.strategy import IStrategy\n\nclass Beta(IStrategy):\n    minimal_roi = {'0':0.1}\n    stoploss=-0.1   # other\n"
check("a renamed copy has the same code key", lab.code_key(a, ["Alpha"]) == lab.code_key(b, ["Beta"]))
check("different code, different key", lab.code_key(a, ["Alpha"]) != lab.code_key(a.replace(b"0.1}", b"0.2}"), ["Alpha"]))
check("can_short decides the board", bool(lab._SHORTS.search(b"    can_short = True\n")) and bool(lab._SHORTS.search(b"    can_short: bool = True\n"))
      and not lab._SHORTS.search(b"    can_short = False\n") and not lab._SHORTS.search(b"# can_short = True later\n"))

def run(fut, per_day):
    tmp = tempfile.mkdtemp()
    os.environ.update(LAB_USER_DATA=tmp, LAB_COLLECTIONS=os.path.join(tmp, "coll"), LAB_COLLECTION_PER_DAY=str(per_day))
    if fut: os.environ["LAB_MODE"] = "futures"
    else: os.environ.pop("LAB_MODE", None)
    m = importlib.reload(lab)
    m.UD = tmp; m.COLLECTIONS = os.path.join(tmp, "coll"); m.COLLECTION_PER_DAY = per_day; m.FUT = fut; m.PINNED = []; m.GATE_BETWEEN = False  # the order without the gate between the runs (test_lab_gate.py has that)
    os.makedirs(m.COLLECTIONS); os.makedirs(os.path.join(tmp, "strategies"))
    body = lambda c, extra=b"": (b"from freqtrade.strategy import IStrategy\nclass " + c + b"(IStrategy):\n    minimal_roi = {'0': 0.1}\n    stoploss = -0.1\n" + extra
                                  + b"    def populate_indicators(self, d, m): return d\n")
    zips = {}
    for repo, files, pr in (("a/one", {"s/A1.py": body(b"A1"), "s/A2.py": body(b"A2", b"    timeframe = '1h'\n"), "s/Copy.py": body(b"ACopy"),
                                        "s/Short.py": body(b"S1", b"    can_short = True\n")}, 1),
                             ("b/two", {"B1.py": body(b"B1", b"    timeframe = '4h'\n")}, 5)):
        bio = io.BytesIO(); z = zipfile.ZipFile(bio, "w")
        for n, raw in files.items(): z.writestr(repo.split("/")[1] + "-x/" + n, raw)
        z.close(); zips[repo] = bio.getvalue()
        json.dump({"repo": repo, "commit": "a" * 40, "folders": [""], "board": "both", "priority": pr}, open(os.path.join(m.COLLECTIONS, repo.replace("/", "__") + ".json"), "w"))
    class R:
        def __init__(s, d): s.d = d
        def read(s): return s.d
    m.urllib.request.urlopen = lambda req, timeout=0: R(zips["a/one" if "a/one" in req.full_url else "b/two"])
    reg = {"files": {}}
    m.fetch_pinned(reg)
    first = m.start_queued(reg, dt.date(2026, 12, 22))
    return m, reg, tmp, first

m, reg, tmp, first = run(False, 2)
started = sorted(os.listdir(os.path.join(tmp, "strategies")))
check("spot: the copy refused by its code, the shorting one left to the leverage board", any("same code" in v for v in reg["rejected"].values())
      and not any("Short" in n for n in list(reg["queue"]) + started), reg["rejected"])
check("two start on the first run, the higher priority first", first == 2 and any("B1" in n for n in started) and len(started) == 2, started)
check("the rest wait in the queue, with their source labels", len(reg["queue"]) == 1 and all(v["label"].startswith(("a/one@", "b/two@")) for v in reg["queue"].values()))
m.fetch_pinned(reg)
check("a second read queues nothing twice", len(reg["queue"]) == 1)
check("the next run starts the last one", m.start_queued(reg, dt.date(2026, 12, 23)) == 1 and not reg["queue"])
m, reg, tmp, first = run(True, 25)
started = sorted(os.listdir(os.path.join(tmp, "strategies")))
check("leverage board: only the shorting file", started == ["a_one__Short.py"], started)
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
