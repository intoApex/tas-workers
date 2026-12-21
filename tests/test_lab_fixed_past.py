#!/usr/bin/env python3
"""Fixed past trades and frozen records (engine fix 1, 2026-12-20).

  python3 tests/test_lab_fixed_past.py            the rules, no Freqtrade, no network
  LAB_FT=/path/to/python python3 tests/test_lab_fixed_past.py
                                                  also the proof: a real Freqtrade replay from the cut, joined to the fixed
                                                  past, gives the same trades and the same wallet as a replay from the
                                                  first day (made-up candles, harness/ft_offline.py, no network)
"""
import datetime as dt, importlib.util, json, os, shutil, subprocess, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LABDIR = os.path.join(REPO, "strategy-lab")
spec = importlib.util.spec_from_file_location("lab", os.path.join(LABDIR, "lab.py")); lab = importlib.util.module_from_spec(spec); spec.loader.exec_module(lab)

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

H, D = 3600000, 86400000
def ms(y, m, d, h=0): return int(dt.datetime(y, m, d, h, tzinfo=dt.timezone.utc).timestamp() * 1000)
def tr(o, c, p, pair="BTC/USDT"): return {"pair": pair, "open_timestamp": o, "close_timestamp": c, "profit_abs": p, "orders": []}

# ---- 1. where a record can be cut ----
added, today = dt.date(2026, 12, 1), dt.date(2026, 12, 20)
s = {"timeframe": "1h", "backtest_end_ts": ms(2026, 12, 20), "trades": [
    tr(ms(2026, 12, 2, 3), ms(2026, 12, 2, 9), 5.0),
    tr(ms(2026, 12, 10, 22), ms(2026, 12, 11, 4), -3.0),   # open across Dec 11 00:00
    tr(ms(2026, 12, 15, 1), ms(2026, 12, 15, 5), 2.0),      # opens within two candles of Dec 15 00:00
    tr(ms(2026, 12, 17, 10), ms(2026, 12, 17, 23), 1.0),    # closes within 24 hours before Dec 18 00:00
    tr(ms(2026, 12, 19, 2), ms(2026, 12, 19, 6), 4.0)]}     # after the latest allowed cut (2 days before today)
m = lab.flat_point(s, added, today)
check("the latest midnight at least 2 days old, flat, quiet for 24 hours and with no entry in its first two candles",
      m == ms(2026, 12, 17), m)
check("never at or before a cut already used", lab.flat_point(s, added, today, after_ms=ms(2026, 12, 17)) is None)
s2 = dict(s, trades=s["trades"] + [tr(ms(2026, 12, 16, 12), ms(2026, 12, 18, 12), 1.0)])
check("a position held over a midnight moves the cut back (Dec 16 and 15 fail on the Dec 15 trade)", lab.flat_point(s2, added, today) == ms(2026, 12, 14))
check("never on the first day", lab.flat_point({"timeframe": "1h", "trades": []}, dt.date(2026, 12, 18), today) is None)

ck = lab.make_ck("Bot", dict(s, starting_balance=1000.0, backtest_start="2026-12-01 00:00:00", backtest_start_ts=ms(2026, 12, 1)),
                 ms(2026, 12, 17), {"added": "2026-12-01"}, "abc", "1m", "2026.10")
check("the fixed past holds the trades closed by the cut (not the one that opens later that day)", [t["profit_abs"] for t in ck["trades"]] == [5.0, -3.0, 2.0])
check("and the wallet after them", ck["balance"] == 1004.0 and ck["day"] == "2026-12-17")

meta = {"added": "2026-12-01", "recursive_ok": True}
check("a cut is used while nothing changed", lab.ck_valid(ck, meta, "abc", "1m", "2026.10") is None)
check("not after the code changed", lab.ck_valid(ck, meta, "xyz", "1m", "2026.10") == "code changed")
check("not after the replay method changed", lab.ck_valid(ck, meta, "abc", None, "2026.10") == "replay method changed")
check("not after Freqtrade changed", lab.ck_valid(ck, meta, "abc", "1m", "2026.11") == "Freqtrade version changed")
check("not for a bot that didn't pass the warm-up check", lab.ck_valid(ck, dict(meta, recursive_ok=False), "abc", "1m", "2026.10") == "warm-up check not passed")

# ---- 2. joining the fixed past and the replay from the cut ----
seg = {"timeframe": "1h", "starting_balance": 1004.0, "final_balance": 1009.0, "profit_total_abs": 5.0, "backtest_start_ts": ms(2026, 12, 17),
       "backtest_end_ts": ms(2026, 12, 20), "trades": [tr(ms(2026, 12, 17, 10), ms(2026, 12, 17, 23), 1.0), tr(ms(2026, 12, 19, 2), ms(2026, 12, 19, 6), 4.0)]}
orig_mc = lab.market_change_of; lab.market_change_of = lambda *a, **k: 0.05
j = lab.stitch(ck, seg, ["BTC/USDT"])
check("the whole record: fixed trades then the replay's", [t["profit_abs"] for t in j["trades"]] == [5.0, -3.0, 2.0, 1.0, 4.0])
check("profit from the first $1,000", abs(j["profit_total"] - 0.009) < 1e-12 and j["profit_total_abs"] == 9.0 and j["starting_balance"] == 1000.0)
check("wins, losses and win rate over the whole record", (j["wins"], j["losses"], round(j["winrate"], 4)) == (4, 1, 0.8))
check("it starts on the first day and ends where the replay ends", j["backtest_start_ts"] == ms(2026, 12, 1) and j["backtest_end_ts"] == ms(2026, 12, 20))
check("drawdown on closed trades over the whole record", abs(j["max_drawdown_account"] - 3.0 / 1005.0) < 1e-12)
check("holding the coins over the whole record", j["market_change"] == 0.05)
lab.market_change_of = orig_mc

# ---- 3. frozen records ----
check("a spot bot more than 30% below its peak is frozen", "graveyard" in (lab.freeze_reason({"status": "ok", "live": {"max_drawdown_marked": 0.31}}) or ""))
check("one at 29% is not", lab.freeze_reason({"status": "ok", "live": {"max_drawdown_marked": 0.29}}) is None)
check("a lookahead-flagged bot is frozen", "lookahead" in (lab.freeze_reason({"status": "ok", "lookahead_bias": True, "live": {}}) or ""))
lab.FUT = True
check("the leverage board has no graveyard", lab.freeze_reason({"status": "ok", "live": {"max_drawdown_marked": 0.6}}) is None)
lab.FUT = False
with tempfile.TemporaryDirectory() as t:
    lab.PUB = t; os.makedirs(os.path.join(t, "curves"))
    eq = [1000 * (1 + 0.01 * ((i % 3) - 1)) for i in range(20)]
    json.dump({"daily": {"t": [str(dt.date(2026, 11, 20) + dt.timedelta(days=i)) for i in range(20)], "equity": eq}}, open(os.path.join(t, "curves", "Dead.json"), "w"))
    st, c = lab.frozen_stats("Dead", dt.date(2026, 12, 20))
    check("a frozen bot still counts in the luck adjustment, flat since it froze", st and st["days"] == 30 and st["r"][-11:] == [0.0] * 11, st and st["days"])

src = open(os.path.join(LABDIR, "lab.py")).read()
run = src[src.index("def run_once():"):src.index("def code_sig(")]
_fz = run.index("if fz and p.get(\"status\") == \"ok\"")
check("a frozen bot takes no worker and keeps its last record", _fz < run.index("bdir = slots.get()", _fz) and run.index("return out", _fz) < run.index("bdir = slots.get()", _fz))
check("the forward record starts from the fixed past when it can", "seg = run_bt(dt.date.fromisoformat(ck[\"day\"]), keep=True, wallet=ck[\"balance\"])" in run)
check("a new cut is saved only for bots that passed the warm-up check", 'meta.get("recursive_ok") is True and live.get("status") == "ok"' in run)

# ---- 4. the proof, with real Freqtrade (optional) ----
PY = os.environ.get("LAB_FT")
if PY:
    STRAT = '''from freqtrade.strategy import IStrategy
from pandas import DataFrame
class FixedPastProof(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    minimal_roi = {"0": 100}
    stoploss = -0.04
    startup_candle_count = 40
    def populate_indicators(self, df: DataFrame, metadata: dict) -> DataFrame:
        df["mid"] = df["close"].rolling(20).mean(); df["sd"] = df["close"].rolling(20).std()
        return df
    def populate_entry_trend(self, df: DataFrame, metadata: dict) -> DataFrame:
        df["enter_long"] = (df["close"] < df["mid"] - 2.6 * df["sd"]).astype(int); return df
    def populate_exit_trend(self, df: DataFrame, metadata: dict) -> DataFrame:
        df["exit_long"] = (df["close"] > df["mid"]).astype(int); return df
'''
    with tempfile.TemporaryDirectory() as t:
        bindir = os.path.join(t, "bin"); os.makedirs(bindir)
        open(os.path.join(bindir, "freqtrade"), "w").write(f'#!/bin/sh\nexec "{PY}" "{os.path.join(LABDIR, "harness", "ft_offline.py")}" "$@"\n')
        os.chmod(os.path.join(bindir, "freqtrade"), 0o755); os.environ["PATH"] = bindir + ":" + os.environ["PATH"]
        lab.UD = os.path.join(t, "ud"); lab.PUB = os.path.join(t, "pub"); lab.CFG = os.path.join(LABDIR, "config.json"); lab.FUT = False
        os.makedirs(os.path.join(lab.UD, "strategies")); open(os.path.join(lab.UD, "strategies", "FixedPastProof.py"), "w").write(STRAT)
        subprocess.run([PY, os.path.join(LABDIR, "harness", "gen_data.py"), os.path.join(lab.UD, "data", "binance"), "40"], check=True, capture_output=True)
        end = dt.datetime.now(dt.timezone.utc).date(); first = end - dt.timedelta(days=30)
        for det in (None, "1m"):
            full = lab.backtest("FixedPastProof", first, keep=True, detail=det, bdir=os.path.join(t, "bt-full"))
            fr = full.pop("_raw")
            m = lab.flat_point(fr, first, end)
            check(f"[{det or 'candles'}] the made-up record has a cut to test", m is not None and len(fr["trades"]) > 10, (m, len(fr["trades"])))
            if not m: continue
            ck = lab.make_ck("FixedPastProof", fr, m, {"added": str(first)}, "x", det, "2026.10")
            seg = lab.backtest("FixedPastProof", dt.date.fromisoformat(ck["day"]), keep=True, detail=det, bdir=os.path.join(t, "bt-seg"), wallet=ck["balance"])
            sr = seg.pop("_raw")
            j = lab.stitch(ck, sr, json.load(open(lab.CFG))["exchange"]["pair_whitelist"])
            key = lambda x: (x["pair"], x["open_timestamp"], x["close_timestamp"], round(float(x["profit_abs"]), 6))
            check(f"[{det or 'candles'}] the joined record has exactly the trades of a replay from the first day ({len(fr['trades'])} trades, cut {ck['day']})",
                  sorted(map(key, j["trades"])) == sorted(map(key, fr["trades"])), (len(j["trades"]), len(fr["trades"])))
            check(f"[{det or 'candles'}] and the same wallet", abs(j["final_balance"] - fr["final_balance"]) < 1e-6, (j["final_balance"], fr["final_balance"]))
            check(f"[{det or 'candles'}] and the same holding of the coins", abs(j["market_change"] - fr["market_change"]) < 1e-9, (j.get("market_change"), fr.get("market_change")))
            s1 = lab.summary_of(j); s0 = lab.summary_of(fr)
            check(f"[{det or 'candles'}] and the same published numbers", all(abs((s1[k] or 0) - (s0[k] or 0)) < 1e-6 for k in ("profit_total", "profit_abs", "max_drawdown", "max_drawdown_marked", "winrate")),
                  {k: (s1[k], s0[k]) for k in ("profit_total", "max_drawdown", "max_drawdown_marked", "winrate")})
else:
    print("(set LAB_FT to a Python with Freqtrade to run the replay proof)")

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
