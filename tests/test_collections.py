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
# ---- same name, different code (2026-12-29) ----
src = (b"import talib.abstract as ta\nfrom freqtrade.strategy import IStrategy\n\nclass EMA(IStrategy):\n    # EMA cross\n    timeframe = '1h'\n"
       b"    def populate_indicators(self, d, m):\n        d['e'] = ta.EMA(d, 9)  # EMA\n        return super(EMA, self).x(d, 'EMA')\nclass EMAFast(EMA):\n    pass\n")
out = lab.rename_classes(src, {"EMA": "EMA_by_bob"})
check("only the class and its uses change: ta.EMA, strings and comments stay", out == src.replace(b"class EMA(", b"class EMA_by_bob(").replace(b"super(EMA,", b"super(EMA_by_bob,").replace(b"EMAFast(EMA)", b"EMAFast(EMA_by_bob)"), out)
check("a renamed file still counts as the same code", lab.code_key(a, ["Alpha"]) == lab.code_key(lab.rename_classes(a, {"Alpha": "Alpha_by_bob"}), ["Alpha_by_bob"]))
check("two classes on odd lines", lab.rename_classes("# é\nclass  A ( IStrategy ) : x = 'é'; y = A2\nclass A2(A): pass\n".encode(), {"A": "B", "A2": "C"}) == "# é\nclass  B ( IStrategy ) : x = 'é'; y = C\nclass C(B): pass\n".encode())
check("a file that doesn't parse, or a name that isn't there, gives nothing", lab.rename_classes(b"class A(:", {"A": "B"}) is None and lab.rename_classes(b"x = 1\n", {"A": "B"}) is None)
check("a free name, numbered when taken", lab.own_names("b-ob.x/r", ["A", "B"], {"A", "A_by_bobx"}) == {"A": "A_by_bobx_2"})

def names(old_reg=None):
    tmp = tempfile.mkdtemp(); os.environ.update(LAB_USER_DATA=tmp, LAB_COLLECTIONS=os.path.join(tmp, "coll")); os.environ.pop("LAB_MODE", None)
    m = importlib.reload(lab); m.UD = tmp; m.COLLECTIONS = os.path.join(tmp, "coll"); m.FUT = False; m.PINNED = []
    os.makedirs(m.COLLECTIONS); os.makedirs(os.path.join(tmp, "strategies"))
    body = lambda c, x: f"from freqtrade.strategy import IStrategy\nclass {c}(IStrategy):\n    stoploss = -0.{x}\n    def populate_indicators(self, d, m): return d\n".encode()
    zips = {}
    for repo, fs in (("ann/one", {"Same.py": body("Same", 1), "Other.py": body("Other", 2), "x/Dup.py": body("DupA", 5), "y/Dup.py": body("DupB", 6)}),
                     ("bob/two", {"Same.py": body("Same", 3), "Copy.py": body("Same", 1)})):
        bio = io.BytesIO(); z = zipfile.ZipFile(bio, "w")
        for n, raw in fs.items(): z.writestr(repo.split("/")[1] + "-x/" + n, raw)
        z.close(); zips[repo] = bio.getvalue()
        json.dump({"repo": repo, "commit": "a" * 40, "folders": [""], "board": "both"}, open(os.path.join(m.COLLECTIONS, repo.replace("/", "__") + ".json"), "w"))
    class R:
        def __init__(s, d): s.d = d
        def read(s): return s.d
    m.urllib.request.urlopen = lambda req, timeout=0: R(zips["ann/one" if "ann/one" in req.full_url else "bob/two"])
    return m, tmp
m, tmp = names(); reg = {"files": {}}; m.fetch_pinned(reg)
cl = sorted(c for q in reg["queue"].values() for c in q["classes"])
check("both strategies called Same are in, the second under its own name", cl == ["DupA", "DupB", "Other", "Same", "Same_by_bob"], cl)
check("the copy of the first one is refused for its code, not its name", [v for v in reg["rejected"].values()] == ["the same code as ann_one__Same.py, already here"], reg["rejected"])
check("its page can name the author's class and file", reg["renamed"]["Same_by_bob"]["class"] == "Same" and len(reg["renamed"]["Same_by_bob"]["sha256"]) == 64)
f = next(n for n, q in reg["queue"].items() if "Same_by_bob" in q["classes"]); check("the queued file holds the new name", b"class Same_by_bob(IStrategy)" in open(os.path.join(tmp, "queue", f), "rb").read())
check("two files with one file name in different folders are both kept", sum(n.startswith("ann_one__Dup") for n in reg["queue"]) == 2, list(reg["queue"]))
# a registry from before: Same was refused for its name; the other files are here
m, tmp = names(); k1, k2 = "ann/one@" + "a" * 40, "bob/two@" + "a" * 40
reg = {"files": {}}; m.fetch_pinned(reg, collections=[c for c in m.load_collections() if c[0] == "ann/one"])
reg["rejected"] = {k2 + ":Same.py": "a strategy with the same name is already in the lab (Same)", k2 + ":Bad.py": "imports os"}; reg["pinned_done"] = [k1, k2]
q0 = set(reg["queue"])
check("only the repo with a refused name is read again", m.reread_same_names(reg) == 1 and reg["pinned_done"] == [k1] and [c[0] for c in m.new_collections(reg)] == ["bob/two"], reg)
m.fetch_pinned(reg, collections=m.new_collections(reg))
new = [c for n, q in reg["queue"].items() if n not in q0 for c in q["classes"]]
check("it comes in, what was here stays, other refusals stay", new == ["Same_by_bob"] and q0 <= set(reg["queue"]) and reg["rejected"][k2 + ":Bad.py"] == "imports os", (new, reg["rejected"]))
check("and it happens once", m.reread_same_names(reg) == 0 and not m.new_collections(reg) and not reg["reread"])
print("FAILURES:", len(fails), fails)
sys.exit(1 if fails else 0)
