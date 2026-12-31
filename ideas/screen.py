"""TAS idea screener (2026-12-17): the cheap first test of a strategy idea, before it gets a bot in the Strategy Lab.

The Lab proves a strategy slowly: frozen code, a forward record, its stage rules. Most ideas don't deserve that, so each
idea first gets an idea card (ideas/cards/<id>.json: what it is, why it should exist and who loses, the trigger, the cost
of a round trip, what kills it) and this screen, on market data this server already keeps:

  - Clock-time ideas ("trigger.type": "clock"): at each trigger time, look at the move over the last `lookback_min`
    minutes; if it is at least `min_move_pct`, trade it ("follow") or against it ("fade") and close after `hold_min`.
    Trigger times: "cme_reopen" (18:00 New York, Sunday to Thursday), "ice_brent_reopen" (01:00 London, Monday to Friday),
    "nyse_close" (16:00 New York, Monday to Friday) or a list of "HH:MM" UTC times. Optional "days": the UTC weekdays to
    keep (0 = Monday ... 6 = Sunday), e.g. [4] for Fridays only or [6] for the Sunday reopen only. Optional
    "offset_min" (added 2026-12-30): minutes added to every trigger time before "days" is applied, so a named time can be
    shifted and still follow its exchange's clock, e.g. "nyse_close" with -30 for 15:30 New York in summer and winter.
  - The comparison that matters: the same rule at the same minute of every other hour of the same weekdays (the
    placebo), at least an hour away from a trigger time. An idea passes the screen only if it beats both the round-trip
    cost and the placebo; it then gets a TAS bot and a forward test like any other.
  - Every idea screened is counted (trials), passed or not, because the Lab's luck adjustment needs the number of tries,
    and the dead ones are published too.

Data: Hyperliquid candles from the recorder (hlrec), Binance candles from the Lab, read-only. Output: /public/ideas/screen.json.
Pure functions below are tested without network or data: python3 tests/test_ideas_screen.py
"""
import datetime as dt, glob, json, math, os, sys, time

CARDS = os.environ.get("IDEAS_CARDS", "/app/cards")
HL = os.environ.get("IDEAS_HL_DATA", "/hl/data/hyperliquid/futures")
BN_SPOT = os.environ.get("IDEAS_BN_SPOT", "/lab/data/binance")
BN_FUT = os.environ.get("IDEAS_BN_FUT", "/labfut/data/binance/futures")
PUB = os.environ.get("IDEAS_PUBLIC", "/public/ideas")
EVERY = 24 * 3600
MIN = 60_000


# ---------- trigger times (pure) ----------

def _nth_sunday(year, month, n):
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def ny_offset(day):
    return -4 if _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1) else -5


def london_offset(day):
    """+1 from the last Sunday of March to the last Sunday of October, else 0."""
    def last_sunday(y, m):
        d = dt.date(y, m + 1, 1) - dt.timedelta(days=1)
        return d - dt.timedelta(days=(d.weekday() + 1) % 7)
    return 1 if last_sunday(day.year, 3) <= day < last_sunday(day.year, 10) else 0


def trigger_times(spec, start_ms, end_ms, days=None, offset_min=0):
    """Trigger times (ms) between start and end for a card's trigger.times, shifted by offset_min minutes, on the UTC
    weekdays in `days` if given (the weekday of the shifted time). Pure."""
    out = []
    d = dt.datetime.fromtimestamp(start_ms / 1000, dt.timezone.utc).date() - dt.timedelta(days=1)
    last = dt.datetime.fromtimestamp(end_ms / 1000, dt.timezone.utc).date() + dt.timedelta(days=1)
    while d <= last:
        cands = []
        if spec == "cme_reopen" and d.weekday() in (6, 0, 1, 2, 3):
            cands.append(dt.datetime(d.year, d.month, d.day, 18 - ny_offset(d), tzinfo=dt.timezone.utc))
        elif spec == "ice_brent_reopen" and d.weekday() in (0, 1, 2, 3, 4):
            cands.append(dt.datetime(d.year, d.month, d.day, 1, tzinfo=dt.timezone.utc) - dt.timedelta(hours=london_offset(d)))
        elif spec == "nyse_close" and d.weekday() in (0, 1, 2, 3, 4):
            cands.append(dt.datetime(d.year, d.month, d.day, 16 - ny_offset(d), tzinfo=dt.timezone.utc))
        elif isinstance(spec, list):
            for hm in spec:
                h, m = (int(x) for x in hm.split(":"))
                cands.append(dt.datetime(d.year, d.month, d.day, h, m, tzinfo=dt.timezone.utc))
        for c in cands:
            c = c + dt.timedelta(minutes=offset_min)
            t = int(c.timestamp() * 1000)
            if start_ms <= t <= end_ms and (days is None or c.weekday() in days):
                out.append(t)
        d += dt.timedelta(days=1)
    return sorted(out)


def placebo_times(triggers, start_ms, end_ms, step_ms=3600_000, gap_ms=3600_000):
    """The same minute of every other hour on the triggers' weekdays, at least gap_ms away from any trigger. Pure."""
    if not triggers:
        return []
    days = {dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).weekday() for t in triggers}
    off = triggers[0] % step_ms
    out, t = [], start_ms - start_ms % step_ms + off
    while t <= end_ms:
        if t >= start_ms and dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).weekday() in days \
                and all(abs(t - x) >= gap_ms for x in triggers):
            out.append(t)
        t += step_ms
    return out


# ---------- one event, and the summary (pure) ----------

def event(candles, t, lookback_min, hold_min, min_move_pct, side):
    """One trade at time t from 1-minute candles {open_ms: (o, h, l, c)}: the signal is the move from the open of the
    candle lookback_min before t to the close just before t; entry at that close, exit at the close hold_min after t.
    Returns the trade's gross % or None (no data or no signal). Pure."""
    a, b, x = candles.get(t - lookback_min * MIN), candles.get(t - MIN), candles.get(t + (hold_min - 1) * MIN)
    if not a or not b or not x or a[0] <= 0 or b[3] <= 0:
        return None
    move = (b[3] / a[0] - 1) * 100
    if abs(move) < min_move_pct or move == 0:
        return None
    sign = math.copysign(1, move) * (-1 if side == "fade" else 1)
    return sign * (x[3] / b[3] - 1) * 100


def summary(trades, cost_pct):
    n = len(trades)
    if not n:
        return {"n": 0}
    wins = sum(1 for v in trades if v > 0)
    gross = sum(trades) / n
    sd = (sum((v - gross) ** 2 for v in trades) / (n - 1)) ** 0.5 if n > 1 else 0.0
    return {"n": n, "wins": wins, "win_rate": round(wins / n, 3), "mean_gross_pct": round(gross, 4),
            "mean_net_pct": round(gross - cost_pct, 4), "t_stat": round(gross / (sd / n ** 0.5), 2) if sd > 0 else None}


def sign_test_p(wins, n, p0=0.5):
    """One-sided chance of at least `wins` successes in n tries at rate p0 (exact binomial). Pure."""
    if n <= 0:
        return None
    return round(sum(math.comb(n, k) * p0 ** k * (1 - p0) ** (n - k) for k in range(wins, n + 1)), 4)


def verdict(test, placebo, cost_pct, min_n=20):
    """screened: too few events yet; fails: doesn't beat the cost or the placebo; passes: beats both (then a Lab bot)."""
    if test.get("n", 0) < min_n:
        return "too_few_events"
    if test["mean_net_pct"] <= 0:
        return "fails_cost"
    if placebo.get("n") and test["mean_gross_pct"] <= placebo["mean_gross_pct"] + cost_pct / 2:
        return "fails_placebo"
    return "passes"


def screen(card, candles, start_ms, end_ms):
    """The whole screen for one clock card over the data. Pure given candles."""
    tr = card["trigger"]
    look, hold, thr, side = tr["lookback_min"], tr["hold_min"], tr.get("min_move_pct", 0.0), tr["side"]
    cost = float(card.get("cost_pct_round_trip", 0.1))
    ts = trigger_times(tr["times"], start_ms + look * MIN, end_ms - hold * MIN, tr.get("days"), tr.get("offset_min", 0))
    ps = placebo_times(ts, start_ms + look * MIN, end_ms - hold * MIN)
    test = [v for v in (event(candles, t, look, hold, thr, side) for t in ts) if v is not None]
    plc = [v for v in (event(candles, t, look, hold, thr, side) for t in ps) if v is not None]
    s, p = summary(test, cost), summary(plc, cost)
    pr = (p.get("wins", 0) / p["n"]) if p.get("n") else 0.5
    if s.get("n"):
        s["p_vs_placebo_win_rate"] = sign_test_p(s["wins"], s["n"], pr)
    return {"test": s, "placebo": p, "verdict": verdict(s, p, cost), "triggers_in_window": len(ts)}


# ---------- data (server) ----------

def load_candles(card):
    """{open_ms: (o, h, l, c)} of 1-minute candles for the card's market, from the recorder or the Lab's data."""
    import pandas as pd
    venue, mk = card["venue"], card["market"]
    if venue == "hyperliquid":
        name = (mk.split(":")[0].upper() + "-" + mk.split(":")[1] if ":" in mk else mk) + "_USDC_USDC-1m-futures.feather"
        path = os.path.join(HL, name)
    elif venue == "binance_spot":
        path = os.path.join(BN_SPOT, mk.replace("/", "_") + "-1m.feather")
    elif venue == "binance_futures":
        path = os.path.join(BN_FUT, mk.replace("/", "_").replace(":", "_") + "-1m-futures.feather")
    else:
        raise ValueError("unknown venue " + venue)
    d = pd.read_feather(path)
    ms = ((d["date"] - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)).astype("int64").tolist()
    return {t: (o, h, l, c) for t, o, h, l, c in zip(ms, d["open"], d["high"], d["low"], d["close"])}, path


def run_once():
    cards = sorted(glob.glob(os.path.join(CARDS, "*.json")))
    out = {"as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "about": "First screen of each strategy idea before it gets a Strategy Lab bot: the trigger on recorded market data, "
                    "after a round-trip cost, against the same rule at other hours (the placebo). Every idea counts as a try, "
                    "passed or not.", "trials": len(cards), "ideas": []}
    for f in cards:
        card = json.load(open(f))
        row = {k: card.get(k) for k in ("id", "title", "status", "venue", "market", "added", "source")}
        try:
            if card.get("trigger", {}).get("type") != "clock":
                row["screen"] = {"verdict": "manual", "why": "not a clock-time idea; screened by hand"}
            else:
                c, path = load_candles(card)
                if not c:
                    raise ValueError("no candles in " + path)
                row["screen"] = screen(card, c, min(c), max(c))
                row["data"] = {"from": dt.datetime.fromtimestamp(min(c) / 1000, dt.timezone.utc).isoformat()[:16],
                               "to": dt.datetime.fromtimestamp(max(c) / 1000, dt.timezone.utc).isoformat()[:16]}
        except Exception as e:
            row["screen"] = {"verdict": "error", "why": repr(e)[:200]}
        out["ideas"].append(row)
    os.makedirs(PUB, exist_ok=True)
    tmp = os.path.join(PUB, "screen.json.tmp")
    json.dump(out, open(tmp, "w"), indent=1)
    os.replace(tmp, os.path.join(PUB, "screen.json"))
    print(dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S"), "screened", len(cards), "ideas", flush=True)


def _mtimes():
    """The newest change to this code or to any card: a new or edited card is screened within a minute, not next day."""
    here = os.path.dirname(os.path.abspath(__file__))
    fs = [os.path.join(here, "screen.py")] + glob.glob(os.path.join(CARDS, "*.json"))
    return max((os.path.getmtime(f) for f in fs if os.path.exists(f)), default=0), len(fs)


if __name__ == "__main__":
    if "--once" in sys.argv:
        run_once(); raise SystemExit(0)
    code0 = os.path.getmtime(os.path.abspath(__file__))
    while True:
        seen = _mtimes()
        try:
            run_once()
        except Exception as e:
            print("screen failed:", repr(e)[:300], flush=True)
        t0 = time.time()
        while time.time() - t0 < EVERY and _mtimes() == seen:
            time.sleep(60)
        if os.path.getmtime(os.path.abspath(__file__)) > code0:  # new code: restart (the container restarts itself)
            print("new code on disk: restarting", flush=True); raise SystemExit(0)
