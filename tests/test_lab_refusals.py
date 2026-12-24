#!/usr/bin/env python3
"""The Strategy Lab's handling of a strategy Freqtrade will not run, and of new lab code (strategy-lab/lab.py).
Run: python3 tests/test_lab_refusals.py   No Freqtrade and no network: the command runner and the result reader are stand-ins.

Why this exists: Freqtrade 2026.10 logs "Configuration error: ..." and exits with code 0. The lab took code 0 to mean a
backtest ran, so 18 strategies sat on the site as running with every number empty from 2026-11-10 to 2026-11-12."""
import importlib.util, json, os, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
spec = importlib.util.spec_from_file_location("lab", os.path.join(REPO, "strategy-lab", "lab.py"))
lab = importlib.util.module_from_spec(spec); spec.loader.exec_module(lab)
import datetime as dt

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

MARKET = ('2026-11-12 17:26:53,982 - freqtrade - ERROR - Configuration error: Market entry orders require entry_pricing.price_side = "other".\n'
          "Please make sure to review the documentation at https://www.freqtrade.io/en/stable.\n")
ZERO = ("2026-11-12 17:26:56,307 - freqtrade - ERROR - Configuration error: The config stoploss needs to be different from 0 to avoid problems with sell orders.\n"
        "Please make sure to review the documentation at https://www.freqtrade.io/en/stable.\n")
GOOD = {"timeframe": "1h", "total_trades": 7, "profit_total": 0.012, "profit_total_abs": 12.0, "max_drawdown_account": 0.03, "winrate": 0.57,
        "wins": 4, "losses": 3, "market_change": -0.01, "backtest_start": "2026-10-01 00:00:00", "backtest_end": "2026-11-12 00:00:00", "trades": []}
START = dt.date(2026, 10, 1)

def run(outputs, results, **kw):
    """backtest() with Freqtrade replaced: `outputs` are the (exit code, text) of each call in turn."""
    calls, reads = [], []
    def sh(args, timeout=0):
        calls.append(args); return outputs[len(calls) - 1]
    def parse(bdir=None):
        reads.append(1); return {"strategy": results}
    lab.sh, lab.parse_last_backtest, lab.marked_drawdown = sh, parse, (lambda s: None)
    return lab.backtest("Bot", START, **kw), calls, reads

check("the refusal is read from Freqtrade's own log line", lab.refusal(MARKET) == 'Market entry orders require entry_pricing.price_side = "other".', lab.refusal(MARKET))
check("clean output is not a refusal", lab.refusal("Dataload complete. Calculating indicators\n") is None and lab.refusal("") is None and lab.refusal(None) is None)
check("only the market-orders refusal asks for the market config", lab.wants_market(lab.refusal(MARKET)) and not lab.wants_market(lab.refusal(ZERO)) and not lab.wants_market(None))

r, calls, reads = run([(0, "ran fine")], {"Bot": GOOD})
check("a normal run: ok, numbers read, no note, no extra config", r["status"] == "ok" and r["trades"] == 7 and "orders_note" not in r and lab.MARKET_CFG not in calls[0], r)

r, calls, reads = run([(0, MARKET), (0, "ran fine")], {"Bot": GOOD})
check("market orders: run a second time with the market-orders config", len(calls) == 2 and lab.MARKET_CFG not in calls[0] and lab.MARKET_CFG in calls[1], calls)
check("market orders: the extra config comes after the lab's own, so it wins", calls[1].index(lab.MARKET_CFG) > calls[1].index(lab.CFG))
check("market orders: ok, with the note the site needs", r["status"] == "ok" and r.get("orders_note") == lab.MARKET_NOTE and r["profit_total"] == 0.012, r)

r, calls, reads = run([(0, "ran fine")], {"Bot": GOOD}, market=True)
check("a strategy already known to need it starts with the market config and keeps the note", len(calls) == 1 and lab.MARKET_CFG in calls[0] and r.get("orders_note") == lab.MARKET_NOTE)

r, calls, reads = run([(0, ZERO)], {"Other": GOOD})
check("any other refusal is an error that says why, in one call", r["status"] == "error" and "stoploss needs to be different from 0" in r["error"] and len(calls) == 1, r)
check("a refused run never reads the result file (it would be another strategy's)", reads == [])

r, calls, reads = run([(0, MARKET), (0, MARKET)], {"Bot": GOOD})
check("still refused with the market config: an error, not a loop", r["status"] == "error" and len(calls) == 2, (r, len(calls)))

r, calls, reads = run([(0, "ran fine")], {"Other": GOOD})
check("code 0 but no entry for this strategy: an error, not empty numbers", r["status"] == "error" and "without a result" in r["error"], r)
r, calls, reads = run([(0, "ran fine")], {"Bot": {}})
check("code 0 and an empty entry: an error too", r["status"] == "error", r)

r, calls, reads = run([(2, "Timeframe needs to be set in either configuration or as cli argument"), (0, MARKET), (0, "ran fine")], {"Bot": GOOD})
check("timeframe retry and market retry work together", r["status"] == "ok" and r.get("timeframe_note") and r.get("orders_note") and "--timeframe" in calls[2] and lab.MARKET_CFG in calls[2], (r, calls))

# 2026-11-19: a strategy that crashes publishes one line, not the last 600 characters of a Python traceback with the runner's paths
TB = ("2026-11-19 03:10:22,123 - freqtrade - ERROR - Fatal exception!\nTraceback (most recent call last):\n"
      '  File "/freqtrade/user_data/strategies/collection__Bot.py", line 48, in SSLChannels\n'
      "    np.where(df['close'] < df['smaLow'], -1, np.NAN))\n                                             ^^^^^^\n"
      '  File "/home/ftuser/.local/lib/python3.14/site-packages/numpy/__init__.py", line 795, in __getattr__\n'
      '    raise AttributeError(f"module {__name__!r} has no attribute {attr!r}")\n'
      "AttributeError: module 'numpy' has no attribute 'NAN'. Did you mean: 'nan'?\n")
lab.log = lambda *a: None
r, calls, reads = run([(2, TB)], {"Bot": GOOD})
check("a crash publishes the exception in one line", r["status"] == "error" and r["error"].endswith("AttributeError: module 'numpy' has no attribute 'NAN'. Did you mean: 'nan'?"), r)
check("no traceback, no paths and no source lines in it", "\n" not in r["error"] and "File \"" not in r["error"] and "/home/" not in r["error"] and "np.where" not in r["error"], r["error"])
check("Freqtrade's own ERROR line is used when there is no exception line",
      lab.short_error("x - freqtrade - ERROR - Impossible to load Strategy 'Bot'. This class does not exist or contains Python code errors.\n")
      == "Impossible to load Strategy 'Bot'. This class does not exist or contains Python code errors.")
check("a path inside the message keeps only the file name", lab.short_error("OSError: cannot open /freqtrade/user_data/data/x.feather") == "OSError: cannot open x.feather")
check("nothing readable: says so instead of pasting output", lab.short_error("") is None and lab.short_error("just some log text") is None)
r, calls, reads = run([(0, TB)], {"Other": GOOD})
check("no result after a crash: one line too", r["status"] == "error" and "without a result" in r["error"] and "\n" not in r["error"] and "AttributeError" in r["error"], r)

r, calls, reads = run([(124, "")], {"Bot": GOOD})
check("a timeout is still a timeout", r["status"] == "timeout")

cfg = json.load(open(os.path.join(REPO, "strategy-lab", "market-orders.json")))
check("market-orders.json sets both price sides to \"other\" and nothing else", cfg == {"entry_pricing": {"price_side": "other"}, "exit_pricing": {"price_side": "other"}}, cfg)
check("the market config sits next to lab.py, where both labs mount it", os.path.dirname(lab.MARKET_CFG) == os.path.join(REPO, "strategy-lab") and os.path.exists(lab.MARKET_CFG))
for name in ("config.json", "config-futures.json"):
    c = json.load(open(os.path.join(REPO, "strategy-lab", name)))
    check(f"{name} is still priced for limit orders (the reason the extra file exists)", c["entry_pricing"]["price_side"] == "same" and c["exit_pricing"]["price_side"] == "same")

d = tempfile.mkdtemp(); f = os.path.join(d, "lab.py")
open(f, "w").write("x = 1\n"); sig = lab.code_sig(f)
check("same code on disk: no restart", lab.code_changed(f, sig) is False)
open(f, "w").write("x = 2\n")
check("new code on disk: restart", lab.code_changed(f, sig) is True)
open(f, "w").write("def half_written(:\n")
check("a half-written file is left alone until it is whole", lab.code_changed(f, sig) is False)
check("a missing file or an unknown starting point: no restart", lab.code_changed(os.path.join(d, "gone.py"), sig) is False and lab.code_changed(f, None) is False)

# ---- minute by minute (2026-12-09) ----
OK = {"Bot": {"trades": [], "total_trades": 0, "timeframe": "5m"}}
r, calls, _ = run([(0, "done")], OK, detail="1m", bdir=os.path.join(tempfile.mkdtemp(), "w0"), timeout=300)
check("a minute-by-minute run asks Freqtrade for 1-minute detail and its own result folder",
      "--timeframe-detail" in calls[0] and calls[0][calls[0].index("--timeframe-detail") + 1] == "1m" and "--backtest-directory" in calls[0], calls[0])
check("the result says it was replayed minute by minute", r.get("detail") == "1m", r)
r, calls, _ = run([(2, "OperationalException: Detail timeframe must be smaller than strategy timeframe."), (0, "done")], OK, detail="1m")
check("a 1-minute strategy is run again without detail, and says why", len(calls) == 2 and "--timeframe-detail" not in calls[1]
      and r.get("detail") is None and r.get("detail_note") == "it runs on 1-minute candles already", r)
r, calls, _ = run([(0, "done")], OK)
check("no detail asked: none given (the AI league keeps its method)", "--timeframe-detail" not in calls[0] and r.get("detail") is None)
d2 = tempfile.mkdtemp(); lab.UD = d2; os.makedirs(os.path.join(d2, "strategies"))
open(os.path.join(d2, "strategies", "plain.py"), "w").write("class A:\n    stoploss = -0.1\n")
open(os.path.join(d2, "strategies", "dca.py"), "w").write("class B:\n    position_adjustment_enable = True\n")
lab.DETAIL_TF, lab.BT_TIMEOUT = "1m", 900
det, why, budget = lab.detail_plan({"file": "plain.py"}, {"seconds": 100, "live": {"timeframe": "1h"}})
check("an hourly strategy is replayed minute by minute, given 6 times its last run", det == "1m" and why is None and budget == 600, (det, why, budget))
check("a new strategy (no last run) gets the lab's whole time limit", lab.detail_plan({"file": "plain.py"}, {})[2] == 900)
check("a quick one gets at least the minimum", lab.detail_plan({"file": "plain.py"}, {"seconds": 5})[2] == lab.DETAIL_MIN_BUDGET)
check("a slow one is capped at the lab's time limit", lab.detail_plan({"file": "plain.py"}, {"seconds": 500})[2] == 900)
check("a DCA or grid bot whose last run took over a minute is replayed candle by candle, and says why",
      lab.detail_plan({"file": "dca.py"}, {"seconds": 75})[0] is None and "adds to its positions" in lab.detail_plan({"file": "dca.py"}, {"seconds": 75})[1])
check("one whose last run was short is replayed minute by minute, with 16 times its run as the limit (at least 240 s)",
      lab.detail_plan({"file": "dca.py"}, {"seconds": 30}) == ("1m", None, min(lab.BT_TIMEOUT, 480)), lab.detail_plan({"file": "dca.py"}, {"seconds": 30}))
check("a new DCA bot gets the lab's whole limit to try", lab.detail_plan({"file": "dca.py"}, {}) == ("1m", None, lab.BT_TIMEOUT))
# The method doesn't flip from day to day (2026-12-24): Cluc5mDCA took 25 s candle by candle, 113 s minute by minute, 15 s ...
def dca_run(secs, detail, status="ok", key="live"): return {"seconds": secs, key: {"status": status, "timeframe": "5m", "detail": detail}}
check("a DCA bot whose minute-by-minute run finished stays on it, however long it took (still under the lab's limit)",
      lab.detail_plan({"file": "dca.py"}, dca_run(113, "1m")) == ("1m", None, lab.BT_TIMEOUT), lab.detail_plan({"file": "dca.py"}, dca_run(113, "1m")))
check("the same time candle by candle is still too slow", lab.detail_plan({"file": "dca.py"}, dca_run(113, None))[0] is None)
check("a minute-by-minute run that did not finish does not hold it there", lab.detail_plan({"file": "dca.py"}, dca_run(113, "1m", "timeout"))[0] is None)
check("before its first record, the 45-day backtest's method counts", lab.detail_plan({"file": "dca.py"}, dca_run(113, "1m", key="backtest"))[0] == "1m")
check("once it has a record, an older backtest's method does not",
      lab.detail_plan({"file": "dca.py"}, dict(dca_run(113, None), backtest={"status": "ok", "detail": "1m"}))[0] is None)
days, pv = [], dca_run(25, None)
for _ in range(6):
    m = lab.detail_plan({"file": "dca.py"}, pv)[0]; days.append(m); pv = dca_run(113 if m else 15, m)
check("six days in a row: one change of method, not one a day", days == ["1m"] * 6, days)
check("a 1-minute strategy: candle by candle", lab.detail_plan({"file": "plain.py"}, {"live": {"timeframe": "1m"}})[:2] == (None, "it runs on 1-minute candles already"))
check("one found too slow before stays candle by candle", lab.detail_plan({"file": "plain.py", "detail_off": "too slow"}, {})[:2] == (None, "too slow"))
check("one that did not finish last time gets no slower run on top", lab.detail_plan({"file": "plain.py", "strikes": 1}, {})[0] is None)
lab.DETAIL_TF = ""
check("switched off: nothing minute by minute, and no reason to show", lab.detail_plan({"file": "plain.py"}, {}) == (None, None, None))

# admit(): reading and writing files or URLs through pandas, numpy or Freqtrade's helpers is refused (2026-12-12)
HEAD = "from freqtrade.strategy import IStrategy\nimport pandas as pd\nimport numpy as np\nclass S(IStrategy):\n    def populate_indicators(self, df, md):\n"
check("a URL read through pandas is refused", lab.admit(HEAD + "        x = pd.read_csv('https://example.com/x.csv')\n        return df\n")[0] == "uses read_csv")
check("a FreqAI strategy is refused at intake", lab.admit(HEAD + "        df = self.freqai.start(df, md, self)\n        return df\n")[0] == "needs FreqAI (a trained model the Lab doesn't run)")
check("FreqAI's feature hooks are refused too", lab.admit(HEAD + "        return df\n    def feature_engineering_expand_all(self, df, period, md, **kw):\n        return df\n")[0].startswith("needs FreqAI"))
check("a plain strategy still gets in", lab.admit(HEAD + "        df['freqai_like'] = df['close']\n        return df\n") == (None, ["S"]))
check("unpickling through pandas is refused", lab.admit(HEAD + "        x = pd.read_pickle('x.pkl')\n        return df\n")[0] == "uses read_pickle")
check("writing a file through a DataFrame is refused", lab.admit(HEAD + "        df.to_csv('/public/strategy-lab/results.json')\n        return df\n")[0] == "uses to_csv")
check("writing a file through numpy is refused", lab.admit(HEAD + "        np.save('x', df.values)\n        return df\n")[0] == "uses save")
check("Freqtrade's own file helper is refused, called by name or through its module",
      lab.admit("from freqtrade.misc import file_dump_json\n" + HEAD + "        file_dump_json('x.json', {})\n        return df\n")[0] == "imports file_dump_json"
      and lab.admit("import freqtrade.misc as m\n" + HEAD + "        m.file_dump_json('x.json', {})\n        return df\n")[0] == "uses file_dump_json")
check("a reader imported under another name is refused", lab.admit("from pandas import read_csv as rc\n" + HEAD + "        x = rc('https://e.com/x')\n        return df\n")[0] == "imports read_csv")
check("ordinary names imported from Freqtrade still get in", lab.admit("from freqtrade.strategy import IStrategy, IntParameter\nfrom freqtrade.exchange import timeframe_to_minutes\nimport pandas as pd\nclass S(IStrategy):\n    def populate_indicators(self, df, md):\n        return df\n")[0] is None)
plain = lab.admit(HEAD + "        df['m'] = df['close'].rolling(20).mean()\n        df['r'] = np.where(df['m'] > 0, 1, 0)\n        return df\n")
check("an ordinary strategy still gets in", plain[0] is None, plain[0])

src = open(os.path.join(REPO, "strategy-lab", "lab.py")).read()
check("the lab checks for new code between runs, before deciding whether a run is due", src.index("if any(code_changed(p, sig) for p, sig in LOADED.items())") < src.index("if due(last, rev, dt.datetime.utcnow())"))
check("the reader of what is inside each bot is watched too, so a change to it is loaded", '"inside.py")' in src[src.index("LOADED = {"):src.index("LOADED = {") + 200])
print("\nALL OK" if ok else "\nFAILED"); sys.exit(0 if ok else 1)
