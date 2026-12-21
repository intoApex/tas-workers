#!/usr/bin/env python3
"""The daily strategy scout (2026-12-20): scout_check.py (the gate before a scouted file is committed) and the Lab's side
(install_scouted: up to SCOUT_PER_DAY a day, oldest card first, never replaced, refused if its name runs already or it has
no card; the scout credit in results).
Run: python3 tests/test_scout.py   No Freqtrade, no network (the smoke run is not exercised here)."""
import ast, datetime as dt, importlib.util, json, os, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
sc = load("scout_check", os.path.join(REPO, "strategy-lab", "scout_check.py"))
lab = load("lab", os.path.join(REPO, "strategy-lab", "lab.py"))

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

GOOD = '''"""RSI dip above the 200 EMA.

Source: https://example.com/post by @someone
"""
from freqtrade.strategy import IStrategy
from pandas import DataFrame
import talib.abstract as ta


class {c}(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    minimal_roi = {{"0": 100}}
    stoploss = -0.08
    startup_candle_count = 210
    can_short = {short}

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)
        dataframe["hi"] = dataframe["close"].rolling(20).max()
        dataframe["row"] = dataframe[["open", "close"]].max(axis=1)
{extra}        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["rsi"] < 30, "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["rsi"] > 60, "exit_long"] = 1
        return dataframe
'''
def card(c, board="spot", **kw):
    d = {"id": c, "title": "RSI dip", "found": "2026-12-20", "source": {"kind": "x_post", "url": "https://x.com/someone/status/1", "author": "@someone"},
         "rules": "Buy when RSI(14) < 30, sell when > 60.", "assumptions": ["8% stop"], "why": "Mean reversion after selling.", "timeframe": "1h",
         "board": board, "expected_trades_30d": 25}
    d.update(kw); return d

def write(folder, c, extra="", short="False", cardkw=None, nocard=False, board="spot"):
    os.makedirs(os.path.join(folder, "cards"), exist_ok=True)
    open(os.path.join(folder, c + ".py"), "w").write(GOOD.format(c=c, extra=extra, short=short))
    if not nocard: json.dump(card(c, board=board, **(cardkw or {})), open(os.path.join(folder, "cards", c + ".json"), "w"))
    return os.path.join(folder, c + ".py")

with tempfile.TemporaryDirectory() as t:
    spot = os.path.join(t, "scouted"); fut = os.path.join(t, "scouted-futures")
    # ---- 1. scout_check ----
    f, w, n = sc.check_file(write(spot, "TASScoutRsiDip1h"), set(), False, t)
    check("a clean file with its card passes", f == [], f)
    check("rolling max and a row-wise max are not flagged", not any("max" in x for x in f + w))
    f, _, _ = sc.check_file(write(spot, "TASRsiDipTaken1h"), {"TASRsiDipTaken1h"}, False, t)
    check("a name the Lab already runs is refused", any("already in use" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiFuture1h", extra='        dataframe["x"] = dataframe["close"].shift(-1)\n'), set(), False, t)
    check("shift(-1) is refused", any("shift(-1)" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiNorm1h", extra='        dataframe["n"] = dataframe["close"] / dataframe["close"].max()\n'), set(), False, t)
    check("a whole-column max inside populate_* is refused", any(".max()" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiCenter1h", extra='        dataframe["s"] = dataframe["close"].rolling(5, center=True).mean()\n'), set(), False, t)
    check("a centered window is refused", any("centered" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiBfill1h", extra='        dataframe["b"] = dataframe["rsi"].bfill()\n'), set(), False, t)
    check("back-fill is refused", any("bfill" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiImport1h", extra="        import os\n"), set(), False, t)
    check("the Lab's code read runs first", any("code read" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiShort1h", short="True"), set(), False, t)
    check("shorting on the spot board is refused", any("can_short" in x for x in f), f)
    f, _, _ = sc.check_file(write(fut, "TASRsiShortFut1h", short="True", board="futures"), set(), False, t)
    check("shorting on the leverage board is fine", f == [], f)
    f, _, _ = sc.check_file(write(spot, "TASRsiNoCard1h", nocard=True), set(), False, t)
    check("a file without a card is refused", any("no card" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiNoUrl1h", cardkw={"source": {"kind": "x_post", "url": "", "author": "@a"}}), set(), False, t)
    check("a card without a source link is refused", any("source.url" in x for x in f), f)
    for kind in ("youtube", "reddit"):  # 2026-12-22: the scout's own instructions name these kinds; the check refused them
        f, _, _ = sc.check_file(write(spot, "TASRsi" + kind.title() + "1h", cardkw={"source": {"kind": kind, "url": "https://example.com/x", "author": "@a"}}), set(), False, t)
        check(f"source kind {kind} is accepted", f == [], f)
    # exits that can never fire (2026-12-22: three of our own bots ran for days without their exit)
    CE = "\n    use_exit_signal = {sw}\n\n    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):\n        return None\n"
    def variant(c, tail="", swap=()):
        p = write(spot, c); src = open(p).read()
        for a, b in swap: assert a in src, a; src = src.replace(a, b)
        open(p, "w").write(src + tail); return sc.check_file(p, set(), False, t)[0]
    ZERO = (('dataframe.loc[dataframe["rsi"] > 60, "exit_long"] = 1', 'dataframe["exit_long"] = 0'),)
    f = variant("TASDeadExit1h", CE.format(sw="False"), ZERO)
    check("custom_exit with use_exit_signal = False is refused", len(f) == 1 and "custom_exit never runs" in f[0], f)
    check("custom_exit with use_exit_signal = True passes", variant("TASLiveExit1h", CE.format(sw="True"), ZERO) == [])
    f = variant("TASDeadSignal1h", "\n    use_exit_signal = False\n")
    check("an exit signal with use_exit_signal = False is refused", len(f) == 1 and "ignores it" in f[0], f)
    check("... but an exit signal that is always 0 is fine", variant("TASNoSignal1h", "\n    use_exit_signal = False\n", ZERO) == [])
    f = variant("TASDeadStop1h", "\n    def custom_stoploss(self, *a, **k):\n        return None\n")
    check("custom_stoploss without its switch is refused", len(f) == 1 and "use_custom_stoploss" in f[0], f)
    check("... and passes with it", variant("TASLiveStop1h", "\n    use_custom_stoploss = True\n\n    def custom_stoploss(self, *a, **k):\n        return None\n") == [])
    f = variant("TASDeadDca1h", "\n    def adjust_trade_position(self, *a, **k):\n        return None\n")
    check("adjust_trade_position without its switch is refused", len(f) == 1 and "position_adjustment_enable" in f[0], f)
    f = variant("TASMixinExit1h", "\n    use_exit_signal = False\n", ZERO + (("class TASMixinExit1h(IStrategy)", "class _Exits:\n    def custom_exit(self, *a, **k):\n        return None\n\n\nclass TASMixinExit1h(_Exits, IStrategy)"),))
    check("a custom_exit inherited from a helper class in the file is seen", len(f) == 1 and "custom_exit never runs" in f[0], f)
    rep = """│ TOTAL │     17 │ -0.64 │
              EXIT REASON STATS
┃        Exit Reason ┃ Exits ┃ Avg Profit % ┃
│         force_exit │     4 │        21.59 │
│ trailing_stop_loss │     6 │        -5.13 │
│              TOTAL │    17 │        -0.64 │
└────────────────────┴───────┴──────────────┘
              MIXED TAG STATS
│   x │  force_exit │  4 │"""
    check("the report's trades and exits are read", sc.read_report(rep) == (17, [("force_exit", 4), ("trailing_stop_loss", 6)]), sc.read_report(rep))
    check("no trades reads as 0, an unknown report as None", sc.read_report("No trades made.")[0] == 0 and sc.read_report("???")[0] is None)
    f, _, _ = sc.check_file(write(spot, "TASRsiMail1h", cardkw={"why": "sent by bob@example.com"}), set(), False, t)
    check("a card with an email address is refused", any("email" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiWrongTf1h", cardkw={"timeframe": "4h"}), set(), False, t)
    check("the card's timeframe must match the file", any("timeframe" in x for x in f), f)
    f, _, _ = sc.check_file(write(spot, "TASRsiUsdt1h", extra='        btc = self.dp.get_pair_dataframe("BTC/USDT", self.timeframe)\n'), set(), False, t)
    check("a pair name with USDT written in is refused (a copy on Hyperliquid trades USDC)", any("quote currency" in x for x in f), f)
    p = write(spot, "badname1h"); f, _, _ = sc.check_file(p, set(), False, t)
    check("names must start with TAS", any("TAS followed by" in x for x in f), f)
    src = open(write(spot, "TASRsiNoDoc1h")).read().replace("Source:", "From:"); open(os.path.join(spot, "TASRsiNoDoc1h.py"), "w").write(src)
    f, _, _ = sc.check_file(os.path.join(spot, "TASRsiNoDoc1h.py"), set(), False, t)
    check('the docstring must name its source ("Source:")', any("Source:" in x for x in f), f)

    # ---- 2. the Lab: install_scouted ----
    lab.FUT = False; lab.BOARD = "spot"; lab.UD = os.path.join(t, "ud"); lab.PUB = os.path.join(t, "pub")
    sd = os.path.join(t, "lab-scouted"); lab.SCOUTED = sd; lab.SCOUT_PER_DAY = 2
    os.makedirs(os.path.join(lab.UD, "strategies"))
    for i, (c, found) in enumerate([("TASA1h", "2026-12-18"), ("TASB1h", "2026-12-20"), ("TASC1h", "2026-12-19"), ("TASD1h", "2026-12-20")]):
        write(sd, c, cardkw={"found": found})
    write(sd, "TASBad1h", extra="        import os\n")
    write(sd, "TASNoCard1h", nocard=True)
    write(sd, "TASFuture1h", extra='        dataframe["x"] = dataframe["close"].shift(-1)\n')  # skipped scout_check: the Lab's own read stops it
    open(os.path.join(lab.UD, "strategies", "Other.py"), "w").write(GOOD.format(c="TASD1hTwin", extra="", short="False").replace("TASD1hTwin", "TASD1h"))
    reg = {"files": {}}; today = dt.date(2026, 12, 21)
    lab.install_scouted(reg, today)
    st = json.load(open(os.path.join(lab.PUB, "scout", "status.json")))
    check("two a day start, oldest card first", reg["scout_started"] == {"2026-12-21": ["TASA1h.py", "TASC1h.py"]}, reg.get("scout_started"))
    check("each starts as an open bot with a link to its code", reg["files"].get("TASA1h.py") == "tas-workers:strategy-lab/lab-scouted/TASA1h.py", reg["files"])
    check("the rest wait for the next day", st["waiting"] == ["TASB1h.py"], st)
    check("a file the code read refuses never starts", "TASBad1h.py" in st["refused"] and not os.path.exists(os.path.join(lab.UD, "strategies", "TASBad1h.py")))
    check("the Lab runs scout_check's reads itself before a file starts", "shift(-1)" in st["refused"].get("TASFuture1h.py", ""), st["refused"])
    check("a file without a card never starts", "TASNoCard1h.py" in st["refused"])
    check("a class that already runs here is refused", "already runs" in st["refused"].get("TASD1h.py", ""), st["refused"])
    reg2 = json.loads(json.dumps(reg)); lab.install_scouted(reg2, today)
    check("a second run the same day starts nothing more", reg2["scout_started"] == reg["scout_started"])
    lab.install_scouted(reg2, today + dt.timedelta(days=1))
    check("the next day the waiting file starts", reg2["scout_started"].get("2026-12-22") == ["TASB1h.py"], reg2["scout_started"])
    open(os.path.join(sd, "TASA1h.py"), "a").write("\n# changed\n"); lab.install_scouted(reg2, today + dt.timedelta(days=2))
    check("a started file is never replaced", "# changed" not in open(os.path.join(lab.UD, "strategies", "TASA1h.py")).read())
    c = lab.scout_card("TASA1h.py")
    check("the card is found by file name", c.get("id") == "TASA1h" and c["source"]["author"] == "@someone")

# ---- 3. withdrawn: our own files that did not do what their page says ----
w = json.load(open(os.path.join(REPO, "strategy-lab", "withdrawn.json")))["files"]
ours = {"source": "tas-workers:strategy-lab/scouted-futures/TASKeltnerAdx4h.py"}
check("a named file of ours is withdrawn, with the reason and its replacement", "TASKeltnerAdxTp4h" in (lab.withdrawn_of("TASKeltnerAdx4h", ours) or ""))
check("a community file named there would be ignored", lab.withdrawn_of("TASKeltnerAdx4h", {"source": "a/b@c:x.py"}) is None)
check("a file that isn't named keeps running", lab.withdrawn_of("TASGrokBreakout5m", ours) is None)
have = sc.repo_classes()
check("every withdrawn file and its replacement are in the repo", all(k in have and v["replaced_by"] in have for k, v in w.items()), w)
import glob
for f in glob.glob(os.path.join(REPO, "strategy-lab", "scouted*", "*.py")):
    if os.path.splitext(os.path.basename(f))[0] in w: continue
    fails, _, _ = sc.check_file(f, set(), False, None)
    check("passes today's check: " + os.path.basename(f), fails == [], fails)

# ---- 4. wiring ----
src = open(os.path.join(REPO, "strategy-lab", "lab.py")).read()
run = src[src.index("def run_once():"):src.index("def code_sig(")]
check("the daily run starts scouted files after described ones", run.index('install_described(reg["files"])') < run.index("install_scouted(reg, today)") < run.index("install_sealed(reg)"))
check("results credit the scout's source", 'r["scout"] = {k: card[k] for k in SCOUT_CARD_PUBLIC' in run)
check("scout_check uses the Lab's own code read", "lab().admit(src)" in open(os.path.join(REPO, "strategy-lab", "scout_check.py")).read())
for d in ("scouted", "scouted-futures"):
    check(f"strategy-lab/{d}/cards exists", os.path.isdir(os.path.join(REPO, "strategy-lab", d, "cards")))

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
