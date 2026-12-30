#!/usr/bin/env python3
"""The idea screener (ideas/screen.py). Run: python3 tests/test_ideas_screen.py   No network, no market data.

The rules this protects: trigger times follow the exchanges' own clocks (New York and London daylight saving), the placebo
never overlaps a trigger, a trade uses only prices known before the trigger for its signal, and an idea passes only if
it beats both the round-trip cost and the placebo."""
import datetime as dt, glob, importlib.util, json, os

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
spec = importlib.util.spec_from_file_location("scr", os.path.join(REPO, "ideas", "screen.py"))
scr = importlib.util.module_from_spec(spec); spec.loader.exec_module(scr)

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

U = lambda *a: int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp() * 1000)
ts = scr.trigger_times("cme_reopen", U(2026, 12, 18), U(2026, 12, 23))   # Fri Dec 18 to Wed Dec 23
check("CME reopens: Sunday to Thursday at 23:00 UTC in winter, none on Friday or Saturday",
      ts == [U(2026, 12, 20, 23), U(2026, 12, 21, 23), U(2026, 12, 22, 23)], [dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc) for t in ts])
check("in summer the CME reopen is at 22:00 UTC", U(2027, 7, 4, 22) in scr.trigger_times("cme_reopen", U(2027, 7, 4), U(2027, 7, 5)))
check("ICE Brent reopens at 01:00 London, Monday to Friday", scr.trigger_times("ice_brent_reopen", U(2026, 12, 21), U(2026, 12, 21, 12)) == [U(2026, 12, 21, 1)]
      and scr.trigger_times("ice_brent_reopen", U(2027, 7, 5), U(2027, 7, 5, 12)) == [U(2027, 7, 5, 0)])
check("a list of UTC times works too", scr.trigger_times(["08:00", "16:00"], U(2026, 12, 21), U(2026, 12, 21, 23, 59)) == [U(2026, 12, 21, 8), U(2026, 12, 21, 16)])
check("the NYSE close is 16:00 New York on weekdays: 21:00 UTC in winter, 20:00 in summer, none at weekends",
      scr.trigger_times("nyse_close", U(2026, 12, 18), U(2026, 12, 21, 23, 59)) == [U(2026, 12, 18, 21), U(2026, 12, 21, 21)]
      and scr.trigger_times("nyse_close", U(2027, 7, 6), U(2027, 7, 6, 23)) == [U(2027, 7, 6, 20)])
check("days keeps only those UTC weekdays: Fridays at 08:00, or only the Sunday CME reopen",
      scr.trigger_times(["08:00"], U(2026, 12, 14), U(2026, 12, 27), days=[4]) == [U(2026, 12, 18, 8), U(2026, 12, 25, 8)]
      and scr.trigger_times("cme_reopen", U(2026, 12, 18), U(2026, 12, 23), days=[6]) == [U(2026, 12, 20, 23)])
check("offset_min shifts a named time and keeps its clock: 15:30 New York is 20:30 UTC in winter, 19:30 in summer",
      scr.trigger_times("nyse_close", U(2026, 12, 21), U(2026, 12, 21, 23), offset_min=-30) == [U(2026, 12, 21, 20, 30)]
      and scr.trigger_times("nyse_close", U(2027, 7, 6), U(2027, 7, 6, 23), offset_min=-30) == [U(2027, 7, 6, 19, 30)])
check("days applies to the shifted time: 00:01 UTC on weekdays",
      scr.trigger_times(["00:01"], U(2026, 12, 25), U(2026, 12, 28, 12), days=[0, 1, 2, 3, 4]) == [U(2026, 12, 25, 0, 1), U(2026, 12, 28, 0, 1)])
pl = scr.placebo_times(ts, U(2026, 12, 20), U(2026, 12, 23))
check("the placebo is the same minute of other hours, on the triggers' weekdays, at least an hour from any trigger",
      pl and all(t % 3600_000 == ts[0] % 3600_000 for t in pl) and all(min(abs(t - x) for x in ts) >= 3600_000 for t in pl)
      and all(dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).weekday() in (6, 0, 1) for t in pl), len(pl))

# synthetic 1-minute candles: flat at 100, drifting up to 101 in the 30 minutes before T, snapping back to 100.2 after
T = U(2026, 12, 20, 23)
c = {}
for k in range(-60, 30):
    t = T + k * 60_000
    p = 100.0 if k < -30 else (100 + (k + 30) / 30 if k < 0 else 100.2)
    c[t] = (p, p, p, p)
c[T - 30 * 60_000] = (100.0, 100.0, 100.0, 100.0)
c[T - 60_000] = (101.0, 101.0, 101.0, 101.0)
fade = scr.event(c, T, 30, 5, 0.1, "fade")
check("fade: the signal is the move into the trigger, the trade is against it, closed hold_min later", fade is not None and abs(fade - (1 - 100.2 / 101) * 100) < 1e-9, fade)
check("follow is the opposite trade", abs(scr.event(c, T, 30, 5, 0.1, "follow") + fade) < 1e-12)
check("no trade when the move is below the threshold", scr.event(c, T, 30, 5, 2.0, "fade") is None)
check("no trade when a candle is missing", scr.event({}, T, 30, 5, 0.1, "fade") is None)
c2 = dict(c); c2[T] = (500.0, 500.0, 500.0, 500.0)   # a price at or after T must not change the signal
check("the signal uses only prices from before the trigger", scr.event(c2, T, 30, 1, 0.1, "fade") == scr.event(c2, T, 30, 1, 0.1, "fade")
      and abs((scr.event(c2, T, 30, 1, 0.1, "fade")) - (-(500 / 101 - 1) * 100)) < 1e-9)

s = scr.summary([0.3, 0.2, -0.1, 0.25], 0.1)
check("summary: wins, mean before and after the round-trip cost", s["n"] == 4 and s["wins"] == 3 and abs(s["mean_gross_pct"] - 0.1625) < 1e-9 and abs(s["mean_net_pct"] - 0.0625) < 1e-9, s)
check("the sign test is the exact binomial tail", scr.sign_test_p(11, 13) == round(92 / 8192, 4) and scr.sign_test_p(0, 5) == 1.0)
good, plc = {"n": 30, "mean_gross_pct": 0.25, "mean_net_pct": 0.15}, {"n": 300, "mean_gross_pct": 0.02}
check("passes only with enough events, net of costs, and clear of the placebo",
      scr.verdict(good, plc, 0.1) == "passes" and scr.verdict(dict(good, n=13), plc, 0.1) == "too_few_events"
      and scr.verdict(dict(good, mean_net_pct=-0.01), plc, 0.1) == "fails_cost"
      and scr.verdict(good, dict(plc, mean_gross_pct=0.22), 0.1) == "fails_placebo")
r = scr.screen({"trigger": {"type": "clock", "times": "cme_reopen", "lookback_min": 30, "hold_min": 5, "min_move_pct": 0.1, "side": "fade"},
                "cost_pct_round_trip": 0.1}, c, min(c), max(c))
check("screen() runs end to end on one reopen", r["test"]["n"] == 1 and r["test"]["wins"] == 1 and r["verdict"] == "too_few_events", r)

import tempfile
try:
    import pandas as pd
    with tempfile.TemporaryDirectory() as t:
        idx = pd.date_range("2026-12-20 22:00", periods=3, freq="1min", tz="UTC")
        pd.DataFrame({"date": idx, "open": [1.0, 2, 3], "high": [1.0, 2, 3], "low": [1.0, 2, 3], "close": [1.0, 2, 3], "volume": [1.0, 1, 1]}).to_feather(
            os.path.join(t, "XYZ-NATGAS_USDC_USDC-1m-futures.feather"))
        scr.HL = t
        got, path = scr.load_candles({"venue": "hyperliquid", "market": "xyz:NATGAS"})
        check("recorder files are found by the CCXT name and read as millisecond open times", sorted(got) == [U(2026, 12, 20, 22, m) for m in range(3)]
              and got[U(2026, 12, 20, 22, 2)][3] == 3.0, (path, sorted(got)[:1]))
except ImportError:
    print("skip feather read: pandas not installed here")
need = {"id", "title", "added", "status", "source", "mechanism", "who_loses", "venue", "market", "trigger", "cost_pct_round_trip", "kill"}
for f in sorted(glob.glob(os.path.join(REPO, "ideas", "cards", "*.json"))):
    card = json.load(open(f))
    check("card " + os.path.basename(f) + ": has every field, a mechanism and a kill rule, and its id matches the file",
          need <= set(card) and len(card["mechanism"]) > 60 and card["kill"] and card["id"] + ".json" == os.path.basename(f), sorted(need - set(card)))
print("\nALL OK" if ok else "\nSOME CHECKS FAILED")
raise SystemExit(0 if ok else 1)
