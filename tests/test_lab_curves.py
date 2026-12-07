#!/usr/bin/env python3
"""The Strategy Lab's curve files (strategy-lab/lab.py curve_of() and save_curves(), 2026-12-06): each forward record as
daily and hourly curves for the site's charts and its Compare drawer.
Run: python3 tests/test_lab_curves.py   Needs numpy and pandas; no Freqtrade and no network."""
import importlib.util, json, os, sys, tempfile
import datetime as dt
import numpy as np, pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
spec = importlib.util.spec_from_file_location("lab", os.path.join(REPO, "strategy-lab", "lab.py"))
lab = importlib.util.module_from_spec(spec); spec.loader.exec_module(lab)
sys.path.insert(0, os.path.join(REPO, "strategy-lab"))
import realism

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

# hourly candles for two coins: BTC rises 1% a day, ETH is flat
tmp = tempfile.mkdtemp(); lab.UD = tmp; lab.PUB = os.path.join(tmp, "pub"); lab._PRICES.clear()
data = os.path.join(tmp, "data", "binance"); os.makedirs(data)
D0 = pd.Timestamp("2026-11-20", tz="UTC"); H = 24 * 12
dates = pd.date_range(D0 - pd.Timedelta(days=2), periods=H + 48, freq="1h")
for coin, f in (("BTC", lambda i: 100000 * (1.01 ** ((i - 47) / 24))), ("ETH", lambda i: 3500.0)):  # the close known at D0 is 100,000
    px = np.array([f(i) for i in range(len(dates))])
    pd.DataFrame({"date": dates.astype("datetime64[ms, UTC]"), "open": px, "high": px, "low": px, "close": px, "volume": 1.0}
                 ).to_feather(os.path.join(data, f"{coin}_USDT-1h.feather"))
candles = realism.Candles(data, False); pairs = ["BTC/USDT", "ETH/USDT"]
ms = lambda ts: int(ts.value // 10**6)
T = lambda d, h=0: ms(D0 + pd.Timedelta(days=d, hours=h))
def order(entry, side, price, ts, amount):
    return {"ft_is_entry": entry, "ft_order_side": side, "safe_price": price, "order_filled_timestamp": ts, "amount": amount}
# one BTC trade: $500 bought on day 1 at that hour's price, sold on day 4 (+3.03%)
GAIN = 500 * (1.01 ** 3 - 1)
raw = {"starting_balance": 1000.0, "backtest_start_ts": T(0), "backtest_end_ts": T(10, 6), "timeframe": "1h", "trades": [
    {"pair": "BTC/USDT", "open_timestamp": T(1), "close_timestamp": T(4), "stake_amount": 500.0, "max_stake_amount": 500.0,
     "profit_abs": GAIN, "leverage": 1.0,
     "orders": [order(True, "buy", 100000 * 1.01, T(1), 500 / (100000 * 1.01)), order(False, "sell", 100000 * 1.01 ** 4, T(4), 500 / (100000 * 1.01))]}]}
adj = [(T(4), -2.5)]  # costs took $2.50 off that trade
c = lab.curve_of("Bot", raw, adj, candles, pairs, "abc123", dt.date(2026, 11, 30))

check("daily points are the wallet at 00:00 UTC, one per date from the start", c["daily"]["t"][0] == "2026-11-20" and c["daily"]["t"][-1] == "2026-11-30"
      and len(c["daily"]["t"]) == 11, c["daily"]["t"])
check("every daily series has one value per date", all(len(c["daily"][k]) == 11 for k in ("equity", "after_costs", "holding_matched", "btc", "drawdown")),
      {k: len(v) for k, v in c["daily"].items()})
check("the wallet starts at $1,000 and ends up by the trade's profit", c["daily"]["equity"][0] == 1000.0 and c["last"]["equity"] == round(1000 + GAIN, 2), (c["daily"]["equity"][:3], c["last"]))
check("while the trade is open it is valued at that hour's price", c["daily"]["equity"][1] == 1000.0 and 1004.0 < c["daily"]["equity"][2] < 1006.0
      and 1009.0 < c["daily"]["equity"][3] < 1011.0, c["daily"]["equity"][:5])
check("after costs: the same wallet less the $2.50, from the day the trade closed", c["daily"]["after_costs"][3] == c["daily"]["equity"][3]
      and c["last"]["after_costs"] == round(1000 + GAIN - 2.5, 2), (c["daily"]["after_costs"], c["last"]))
check("BTC held from the start: up 1% a day", abs(c["daily"]["btc"][1] / 1000 - 1.01) < 1e-4 and abs(c["daily"]["btc"][10] / 1000 - 1.01 ** 10) < 1e-3, c["daily"]["btc"][:3])
mh = realism.matched_holding(raw, candles, pairs)
check("holding with the same exposure ends where matched_holding() says", abs(c["last"]["holding_matched"] / 1000 - 1 - mh["holding_matched"]) < 1e-4,
      (c["last"]["holding_matched"], mh))
check("holding with the same exposure only moves while the trade is open", c["daily"]["holding_matched"][1] == 1000.0
      and c["daily"]["holding_matched"][5] == c["daily"]["holding_matched"][9] > 1000.0, c["daily"]["holding_matched"])
check("no drop while the wallet only rose", max(c["daily"]["drawdown"]) == 0.0, c["daily"]["drawdown"])
h = c["hourly_30d"]
check("hourly: the whole record when it is under 30 days, in Unix seconds", h["t0"] == T(0) // 1000 and h["step"] == 3600 and len(h["equity"]) == 10 * 24 + 7, (h["t0"], len(h["equity"])))
check("the file names its code and start", c["code_sha256"] == "abc123" and c["start"] == "2026-11-20" and c["start_balance"] == 1000.0)
check("without cost adjustments there is no after-costs curve", "after_costs" not in lab.curve_of("Bot", raw, None, candles, pairs, None, dt.date(2026, 11, 30))["daily"])

# a losing wallet: a flat ETH trade that pays $40 in costs and slippage
raw2 = dict(raw, trades=[{"pair": "ETH/USDT", "open_timestamp": T(1), "close_timestamp": T(4), "stake_amount": 500.0, "profit_abs": -40.0,
                          "orders": [order(True, "buy", 3500.0, T(1), 500 / 3500), order(False, "sell", 3500.0, T(4), 500 / 3500)]}])
c2 = lab.curve_of("Loser", raw2, None, candles, pairs, None, dt.date(2026, 11, 30))
check("a $40 loss is a 4% drop from the peak", c2["last"]["drawdown"] == 0.04 and c2["last"]["equity"] == 960.0, c2["last"])

# the files
lab.save_curves([c, c2], dt.date(2026, 11, 30))
idx = json.load(open(os.path.join(lab.PUB, "curves", "index.json")))
check("index.json lists every curve with its file and last values", [x["strategy"] for x in idx["strategies"]] == ["Bot", "Loser"]
      and idx["strategies"][0]["file"] == "Bot.json" and idx["strategies"][1]["equity"] == 960.0 and idx["schema"] == 1, idx["strategies"])
check("each curve is its own file", json.load(open(os.path.join(lab.PUB, "curves", "Bot.json")))["last"]["equity"] == round(1000 + GAIN, 2))
check("the index explains the fields", all(w in idx["about"] for w in ("00:00 UTC", "after_costs", "holding_matched", "drawdown", "Paper")))

# a long record: hourly keeps only the last 30 days
raw3 = dict(raw, backtest_start_ts=T(-1), backtest_end_ts=T(10, 6), trades=[])
lab.CURVE_HOURS = 48
c3 = lab.curve_of("Flat", raw3, None, candles, pairs, None, dt.date(2026, 11, 30))
check("hourly keeps only the last CURVE_HOURS", len(c3["hourly_30d"]["equity"]) == 48 and c3["hourly_30d"]["t0"] == T(10, 6) // 1000 - 47 * 3600, c3["hourly_30d"]["t0"])

# after_costs() hands back the per-trade changes only when asked
s = {"starting_balance": 1000, "timeframe": "1h", "trades": []}
check("after_costs() keeps its published shape", "_adj" not in (realism.after_costs(s, {"X": {}}, {}, candles) or {}))
check("and gives the per-trade changes when asked", (realism.after_costs(s, {"X": {}}, {}, candles, per_trade=True) or {}).get("_adj") == [])

print("FAILURES:", 0 if ok else "see above"); sys.exit(0 if ok else 1)
