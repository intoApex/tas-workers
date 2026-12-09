#!/usr/bin/env python3
"""Research batch 3: the ten bots restated from outside strategies (strategy-lab/baselines*/).
Run: python3 tests/test_lab_batch3.py   Needs pandas and numpy only: Freqtrade is replaced by a stand-in.

For every bot: its signals on a day never change when later candles are added (no look-ahead), and its own rule
behaves as its docstring says on hand-made candles."""
import importlib.util, os, sys, types
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
fs = types.ModuleType("freqtrade"); st = types.ModuleType("freqtrade.strategy")
class IStrategy:
    def __init__(self, config=None):
        self.config = config or {}
st.IStrategy = IStrategy; sys.modules["freqtrade"] = fs; sys.modules["freqtrade.strategy"] = st

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra); ok = ok and bool(cond)

def load(rel, cls):
    spec = importlib.util.spec_from_file_location(cls, os.path.join(REPO, "strategy-lab", rel))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return getattr(m, cls)

TF = {"15m": 0.25, "1h": 1, "4h": 4, "1d": 24}

def candles(tf, n, start="2026-06-01", seed=1, drift=0.0):
    rng = np.random.default_rng(seed)
    step = timedelta(hours=TF[tf])
    t0 = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.01 * max(1, TF[tf]) ** 0.5, n)))
    o = np.r_[c[0], c[:-1]]
    hi = np.maximum(o, c) * (1 + rng.uniform(0, 0.004, n)); lo = np.minimum(o, c) * (1 - rng.uniform(0, 0.004, n))
    return pd.DataFrame({"date": [t0 + i * step for i in range(n)], "open": o, "high": hi, "low": lo, "close": c,
                         "volume": 1.0})

class DP:
    """The data provider: hands out higher-timeframe candles, only those closed by the end of the base candles."""
    def __init__(self, frames, base_end):
        self.frames, self.base_end = frames, base_end
    def get_pair_dataframe(self, pair, tf):
        d = self.frames.get(tf)
        if d is None: return pd.DataFrame()
        return d[d["date"] + timedelta(hours=TF[tf]) <= self.base_end].reset_index(drop=True)

def run(cls, base, pair, frames=None, tf=None):
    s = cls(); end = base["date"].iloc[-1] + timedelta(hours=TF[tf or cls.timeframe])
    s.dp = DP(frames or {}, end)
    meta = {"pair": pair}
    df = s.populate_indicators(base.copy(), meta)
    df = s.populate_entry_trend(df, meta); df = s.populate_exit_trend(df, meta)
    return df

def no_lookahead(name, cls, base, pair, frames=None, cut=0.7):
    full = run(cls, base, pair, frames)
    k = int(len(base) * cut)
    part = run(cls, base.iloc[:k].reset_index(drop=True), pair, frames)
    cols = [c for c in ("enter_long", "exit_long", "enter_short", "exit_short") if c in full]
    same = all((full[c].iloc[:k].fillna(0).astype(int).to_numpy() == part[c].fillna(0).astype(int).to_numpy()).all() for c in cols)
    fired = sum(int(full[c].sum()) for c in cols)
    check(f"{name}: no look-ahead (signals before a cut don't change when later candles arrive)", same)
    return full, fired

# 1. ICT fair value gap (15m with 1h and 4h)
ICT = load("baselines/tas_ict_fvg.py", "TASIctFvg15m")
b = candles("15m", 4000, seed=3)
fr = {"1h": candles("1h", 1000, seed=3), "4h": candles("4h", 250, seed=3)}
for tf, d in fr.items():   # build the higher timeframes from the 15m candles so they agree
    g = b.set_index("date").resample({"1h": "1h", "4h": "4h"}[tf]).agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna().reset_index()
    fr[tf] = g
full, n = no_lookahead("ICT FVG", ICT, b, "BTC/USDT", fr)
check("ICT FVG: fires on random candles at least once", n > 0, n)
other = run(ICT, b, "DOGE/USDT", fr)
check("ICT FVG: only the five largest coins", other["enter_long"].sum() == 0)
e = full[full["enter_long"] == 1]
check("ICT FVG: every entry has the bias, a touch and an engulfing candle",
      len(e) and (e["bias"] == 1).all() and (e["touched"] == 1).all() and (e["engulf"] == 1).all())
check("ICT FVG: stop 0.5%, target 1.5%", ICT.stoploss == -0.005 and ICT.minimal_roi == {"0": 0.015})

# 2. Ether sessions, spot and long-short
SE = load("baselines/tas_session_eth.py", "TASSessionEth1h")
SL = load("baselines-futures/tas_session_eth_ls.py", "TASSessionEthLS1h")
b = candles("1h", 24 * 40, seed=5)
full, n = no_lookahead("Session ETH", SE, b, "ETH/USDT")
h = full["date"].dt.hour
check("Session ETH: every night entry is the 16:00 candle", set(h[(full["enter_long"] == 1) & (h != 4)]) <= {16})
day_in = full[(h == 4) & (full["enter_long"] == 1)]
check("Session ETH: a day entry only after a falling day session", len(day_in) and (day_in["last_day_ret"] < 0).all())
out = full[full["exit_long"] == 1]
check("Session ETH: exits only at 05:00, after a day session that rose or was flat",
      set(out["date"].dt.hour) == {4} and (out["last_day_ret"].fillna(0) >= 0).all())
d = full.iloc[30:]; k = d[(d["date"].dt.hour == 16)].index[3]
want = full.loc[k, "close"] / full.loc[k - 11, "open"] - 1
check("Session ETH: the day session return runs from the 05:00 open to the 16:00 close", abs(full.loc[k, "last_day_ret"] - want) < 1e-12)
check("Session ETH: Ether only", run(SE, b, "BTC/USDT")["enter_long"].sum() == 0)
fl, n = no_lookahead("Session ETH LS", SL, b, "ETH/USDT:USDT")
sh = fl[fl["enter_short"] == 1]
check("Session ETH LS: shorts open at 05:00 after a rising day session", len(sh) and set(sh["date"].dt.hour) == {4} and (sh["last_day_ret"] > 0).all())
check("Session ETH LS: shorts always end at 17:00", set(fl.loc[fl["exit_short"] == 1, "date"].dt.hour) == {16})
check("Session ETH LS: 1x", SL().leverage("ETH/USDT:USDT", None, 1, 1, 10, None, "long") == 1.0)

# 3. Two-timeframe MACD
MM = load("baselines/tas_mtf_macd.py", "TASMtfMacd1h")
b = candles("1h", 24 * 120, seed=7, drift=0.0003)
g = b.set_index("date").resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna().reset_index()
full, n = no_lookahead("MTF MACD", MM, b, "BTC/USDT", {"1d": g})
check("MTF MACD: fires", n > 0)
check("MTF MACD: entries only on an hourly cross while the daily trend is up",
      (full.loc[full["enter_long"] == 1, ["h_cross_up", "d_up"]].all(axis=1)).all())
check("MTF MACD: exits on every red hour", ((full["close"] < full["open"]) == (full["exit_long"] == 1)).all())

# 4. Pre-holiday drift
PH = load("baselines/tas_pre_holiday.py", "TASPreHoliday1d")
b = candles("1d", 140, start="2026-10-01", seed=9, drift=0.004)
full, n = no_lookahead("Pre-holiday", PH, b, "BTC/USDT")
days = set(full.loc[full["enter_long"] == 1, "date"].dt.date)
allowed = {datetime.fromisoformat(x).date() for x in ("2026-11-25", "2026-11-26", "2026-11-27", "2026-12-24", "2026-12-25",
                                                      "2026-12-26", "2026-12-31", "2027-01-01", "2027-01-02",
                                                      "2027-01-17", "2027-01-18", "2027-01-19", "2027-02-14")}
check("Pre-holiday: entries only in the holiday windows", days and days <= allowed, sorted(days))
e = full[full["enter_long"] == 1]
check("Pre-holiday: and only on a close above the prior 5 closes",
      all(full.loc[i, "close"] > full.loc[i - 5:i - 1, "close"].max() for i in e.index))

# 5. ADX-filtered Donchian
AD = load("baselines/tas_adx_donchian.py", "TASAdxDonchian1d")
b = candles("1d", 400, seed=11, drift=0.002)
full, n = no_lookahead("ADX Donchian", AD, b, "BTC/USDT")
e = full[full["enter_long"] == 1]
check("ADX Donchian: fires", len(e) > 0)
check("ADX Donchian: every entry is a close above the prior 15-day high with ADX under 25",
      len(e) and (e["close"] > e["hi15"]).all() and (e["adx"] < 25).all())
bo = full[(full["close"] > full["hi15"]) & (full["adx"] >= 25)]
check("ADX Donchian: a breakout with ADX at 25 or more is skipped", len(bo) == 0 or (bo["enter_long"] == 0).all())

# 6. Bitcoin regime, weekly
RG = load("baselines/tas_btc_regime.py", "TASBtcRegime1d")
b = candles("1d", 300, seed=13)
full, n = no_lookahead("BTC regime", RG, b, "BTC/USDT")
sig = full[(full["enter_long"] == 1) | (full["exit_long"] == 1)]
check("BTC regime: signals only on the Sunday candle (Monday 00:00)", len(sig) and set(sig["date"].dt.dayofweek) == {6})
i = full.index[(full["date"].dt.dayofweek == 6)][20]
want = full.loc[i, "close"] > full.loc[i - 49:i, "close"].mean() and full.loc[i, "close"] > full.loc[i - 20, "close"]
check("BTC regime: 50-day average and 20-day change", bool(full.loc[i, "risk_on"]) == bool(want))

# 7. @pedma7's two
R2 = load("baselines/tas_pedma.py", "TASRsi2Pedma1d")
FB = load("baselines/tas_pedma.py", "TASFiveBarHigh1d")
b = candles("1d", 300, seed=15)
full, n = no_lookahead("RSI2 pedma", R2, b, "LTC/USDT")
check("RSI2 pedma: entries are RSI(2) under 10", n > 0 and (full.loc[full["enter_long"] == 1, "rsi2"] < 10).all())
check("RSI2 pedma: exits are closes above the previous high",
      ((full["close"] > full["high"].shift(1)) == (full["exit_long"] == 1)).all())
check("RSI2 pedma: the series' five coins only", run(R2, b, "SOL/USDT")["enter_long"].sum() == 0)
full, n = no_lookahead("Five-bar high", FB, b, "BCH/USDT")
e = full[full["enter_long"] == 1]
check("Five-bar high: entries are closes above the prior 4 closes",
      len(e) and all(full.loc[i, "close"] > full.loc[i - 4:i - 1, "close"].max() for i in e.index))
tr = types.SimpleNamespace(open_date_utc=datetime(2026, 12, 1, tzinfo=timezone.utc))
fb = FB()
check("Five-bar high: out after 20 days, not before",
      fb.custom_exit("BTC/USDT", tr, datetime(2026, 12, 21, tzinfo=timezone.utc), 1, 0) == "20 days held"
      and fb.custom_exit("BTC/USDT", tr, datetime(2026, 12, 20, 23, tzinfo=timezone.utc), 1, 0) is None)

# 8. Weinstein stage 2
WS = load("baselines/tas_weinstein.py", "TASWeinsteinStage1d")
b = candles("1d", 600, seed=17, drift=0.001)
full, n = no_lookahead("Weinstein", WS, b, "ETH/USDT")
sig = full[(full["enter_long"] == 1) | (full["exit_long"] == 1)]
check("Weinstein: fires, only at week ends", len(sig) and set(sig["date"].dt.dayofweek) == {6})
wk = full[full["date"].dt.dayofweek == 6].reset_index(drop=True)
j = 40
check("Weinstein: the 30-week average of weekly closes", abs(wk.loc[j, "wk_ma"] - wk.loc[j - 29:j, "close"].mean()) < 1e-9)
e = full[full["enter_long"] == 1]
check("Weinstein: entries above a rising average", (e["wk_close"] > e["wk_ma"]).all() and (e["wk_rising"] == True).all())  # noqa: E712

# Freqtrade hands strategies candles in milliseconds (datetime64[ms, UTC]); pandas 3 turns ms + timedelta into microseconds,
# and merge_asof refuses mixed units. The FVG bot failed this way on real data (found 2026-12-09, before its first run).
ms = lambda d: d.assign(date=d["date"].astype("datetime64[ms, UTC]"))
FvgMs = load("baselines/tas_ict_fvg.py", "TASIctFvg15m")
try:
    out = run(FvgMs, ms(candles("15m", 400, seed=9)), "BTC/USDT",
              {"1h": ms(candles("1h", 120, seed=10)), "4h": ms(candles("4h", 40, seed=11))})
    check("FVG runs on millisecond candles, as Freqtrade loads them", "fvg_top" in out and len(out) == 400)
except Exception as e:
    check("FVG runs on millisecond candles, as Freqtrade loads them", False, repr(e)[:200])

print("\nALL OK" if ok else "\nFAILED"); sys.exit(0 if ok else 1)
