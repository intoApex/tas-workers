#!/usr/bin/env python3
"""What settled prediction markets cost while they were open, every Monday, and how they ended (2027-01-02): Kalshi and Polymarket, as far back as both give it.

With this, a rule like "sell everything that costs under ten cents and ends within a month" can be tried on years, without knowing on the Monday how it ended.
Only markets that were open for eight days or more and had real trading (Kalshi 1,000 contracts, Polymarket $10,000). Kalshi is read series by series: most of its
markets live for minutes or hours, and a series in whose newest thousand none was open for eight days is left at that.

  /data/settled/<venue>/todo.jsonl, done.jsonl, state.json     where it is; a restart goes on from there
  /public/past/settled/<venue>-<year>.json.gz                  {"complete", "cols", "rows"}: one row per market, by the year it closed in
      prices: one entry for each Monday at 12:00 UTC from `first_monday` on, in tenths of a cent: [bid, ask] at Kalshi, [price] at Polymarket, null before its first price
      result: what one Yes paid, 0 to 1. planned_end: the end that was announced while it was open, where the venue gives one
Kalshi: GET /historical/markets and /markets, daily candles with the closing bid and ask. Polymarket: Gamma's market list, and the Data API's price history in
twelve-hour steps, which it keeps for good. Public endpoints, no keys, standard library only.
"""
import datetime as dt, gzip, json, os, re, time, urllib.parse
from funding import DATA, PUB, ask, load, write
DAYS, WEEK, NOON = 86400, 7 * 86400, 12 * 3600
COLS = ["id", "group", "category", "text", "opened", "planned_end", "closed", "result", "volume", "first_monday", "prices"]
q = urllib.parse.urlencode
num = lambda x: float(x) if x not in (None, "") else None


def when(x):
    """Seconds since 1970 from any of the ways the two write a time, or None."""
    if x in (None, ""): return None
    s = str(x).strip().replace("Z", "+00:00").replace(" ", "T"); s = re.sub(r"([+-]\d\d)$", r"\1:00", s); s = re.sub(r"\.\d+", "", s)
    try: d = dt.datetime.fromisoformat(s)
    except ValueError: return None
    return int((d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).timestamp())


def mondays(a, b):
    """Every Monday at 12:00 UTC after a and before b."""
    t = (a // DAYS) * DAYS + NOON; t += ((4 - (t // DAYS)) % 7) * DAYS; out = []          # day 4 of 1970 was a Monday
    while t <= a: t += WEEK
    while t < b: out.append(t); t += WEEK
    return out


def at(points, times):
    """points: [(known since, value)] in order. The last value known at each time."""
    out, i, v = [], 0, None
    for t in times:
        while i < len(points) and points[i][0] <= t: v = points[i][1]; i += 1
        out.append(v)
    return out


class Kalshi:
    U = "https://external-api.kalshi.com/trade-api/v2/"; LEAST = 1000
    def lists(s, state):
        """Each series: its archive once, then only what has settled since the last look."""
        since = state.get("read_to")
        for t in sorted(s.kinds):
            yield f"historical/markets {t}", {"limit": 1000, "series_ticker": t}
            yield f"markets {t}", {"limit": 1000, "series_ticker": t, "status": "settled", **({"min_settled_ts": since - 2 * DAYS} if since else {})}
    def page(s, path, p, cur): r = ask(s.U + path.split(" ")[0] + "?" + q({**p, **({"cursor": cur} if cur else {})})) or {}; return r.get("markets") or [], r.get("cursor") or ""
    def enough(s, ms): return len(ms) >= 200 and not any((when(m.get("close_time")) or 0) - (when(m.get("open_time")) or 0) >= 8 * DAYS for m in ms)
    def start(s):
        r = ask(s.U + "series") or {}; s.kinds = {x.get("ticker"): (x.get("category") or "", x.get("title") or "") for x in r.get("series") or []}
    def pick(s, m, path):
        o, c, v = when(m.get("open_time")), when(m.get("close_time")), num(m.get("volume_fp", m.get("volume"))) or 0; r = {"yes": 1.0, "no": 0.0}.get(m.get("result")); r = num(m.get("settlement_value_dollars")) if r is None else r
        if not o or not c or c - o < 8 * DAYS or v < s.LEAST or r is None: return None
        g = str(m.get("event_ticker") or "").split("-")[0]; k = s.kinds.get(g, ("", "")); text = " | ".join(x for x in (m.get("title") or k[1], m.get("yes_sub_title")) if x)
        return {"id": m["ticker"], "group": m.get("event_ticker") or "", "category": k[0], "text": text[:160], "opened": o, "planned_end": when(m.get("expected_expiration_time")) or when(m.get("latest_expiration_time")), "closed": c, "result": r, "volume": round(v), "way": path, "series": g}
    def prices(s, m, times):
        p = {"start_ts": m["opened"] - DAYS, "end_ts": m["closed"] + DAYS, "period_interval": 1440}; old = s.U + f"historical/markets/{urllib.parse.quote(m['id'])}/candlesticks?" + q(p); new = s.U + f"series/{urllib.parse.quote(m['series'])}/markets/{urllib.parse.quote(m['id'])}/candlesticks?" + q(p)
        r = ask(old if m["way"].startswith("hist") else new) or ask(new if m["way"].startswith("hist") else old) or {}; f = lambda x: num((x or {}).get("close_dollars", (x or {}).get("close")))
        return at([(c["end_period_ts"], [round(1000 * (f(c.get("yes_bid")) or 0)), round(1000 * (f(c.get("yes_ask")) or 1))]) for c in r.get("candlesticks") or []], times)


class Polymarket:
    L, H, LEAST = "https://gamma-api.polymarket.com/markets/keyset?", "https://data-api.polymarket.com/v2/prices-history?", 10_000
    def lists(s, state):
        since = state.get("read_to"); yield "closed", {"closed": "true", "limit": 100, "volume_num_min": s.LEAST, "include_tag": "true", **({"end_date_min": dt.datetime.fromtimestamp(since - 40 * DAYS, dt.timezone.utc).strftime("%Y-%m-%dT00:00:00Z")} if since else {})}
    def page(s, path, p, cur): r = ask(s.L + q({**p, **({"after_cursor": cur} if cur else {})})) or {}; return r.get("markets") or [], r.get("next_cursor") or ""
    def start(s): pass
    def enough(s, ms): return False
    def pick(s, m, path):
        o, c = when(m.get("startDate")) or when(m.get("createdAt")), when(m.get("closedTime")) or when(m.get("endDate")); v = num(m.get("volumeNum", m.get("volume"))) or 0
        try: pays, tok, names = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")], json.loads(m.get("clobTokenIds") or "[]"), json.loads(m.get("outcomes") or "[]")
        except ValueError: return None
        if not o or not c or c - o < 8 * DAYS or v < s.LEAST or not pays or not tok or abs(sum(pays) - 1) > .02: return None
        ev = (m.get("events") or [{}])[0]; tags = [t.get("slug") or t.get("label") or "" for t in (m.get("tags") or ev.get("tags") or [])]
        return {"id": str(m.get("id")), "group": str(ev.get("slug") or ev.get("id") or ""), "category": ",".join(tags[:6]), "text": (str(m.get("question") or "") + (f" | {names[0]}" if names and names[0] != "Yes" else ""))[:160], "opened": o, "planned_end": when(m.get("endDate")), "closed": c, "result": pays[0], "volume": round(v), "token": tok[0]}
    def prices(s, m, times):
        pts, cur = [], None
        while True:
            r = ask(s.H + q({"token_id": m["token"], "interval": "max", "bucket_seconds": 43200, "limit": 10000, **({"cursor": cur} if cur else {})}), pause=.35) or {}; pts += [(x["timestamp"] + (x.get("resolution_seconds") or 0), [round(1000 * x["price"])]) for x in r.get("data") or [] if x.get("resolution_seconds")]; cur = (r.get("pagination") or {}).get("next_cursor")
            if not cur: return at(sorted(pts), times)


VENUES = {"kalshi": Kalshi, "polymarket": Polymarket}


def lines(p):
    if not os.path.exists(p): return
    with open(p) as f:
        for l in f:
            try: yield json.loads(l)
            except ValueError: continue                                             # a line cut off by a restart


def publish(name, folder, complete=False):
    """One file for each year in which markets closed. complete: every market on the list had its turn, so a copy can wait for the next month."""
    years = {}
    for r in lines(os.path.join(folder, "done.jsonl")): years.setdefault(time.gmtime(r[6]).tm_year, {})[r[0]] = r
    for y, rows in years.items(): write(os.path.join(PUB, "settled", f"{name}-{y}.json.gz"), gzip.compress(json.dumps({"venue": name, "complete": complete, "made_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "cols": COLS, "rows": sorted(rows.values(), key=lambda r: (r[6], r[0]))}, separators=(",", ":")).encode(), 9))
    return {y: len(r) for y, r in sorted(years.items())}


def run(name, status, stop=lambda: False, max_age=6.5 * DAYS):
    v, folder = VENUES[name](), os.path.join(DATA, "settled", name); os.makedirs(folder, exist_ok=True); sf = os.path.join(folder, "state.json"); st = load(sf) or {}; keep = lambda: write(sf, json.dumps(st).encode())
    if name == "kalshi" and st.get("by") != "series": st = {"by": "series"}            # the first version read one endless list (January 2, 2027) and had kept nothing
    if time.time() - st.get("done_at", 0) < max_age:
        if not st.get("marked"): st["marked"] = True; status(f"settled {name}: done, {publish(name, folder, True)} markets by year"); keep()   # finished before the files said so (January 2, 2027)
        return 0
    todo, done = os.path.join(folder, "todo.jsonl"), os.path.join(folder, "done.jsonl"); v.start(); st.setdefault("began", int(time.time())); known = {m["id"] for m in lines(todo)}; said = 0
    read, listed = st.setdefault("read", 0), set(st.get("listed", []))
    for path, p in v.lists(st):
        if path in listed or path in st.get("this_time", []): continue
        while not stop():
            ms, cur = v.page(path, p, st.get("cursor", "")); st["read"] += len(ms); new = [x for x in (v.pick(m, path) for m in ms) if x and x["id"] not in known]; known |= {x["id"] for x in new}
            with open(todo, "a") as f: f.writelines(json.dumps(x, separators=(",", ":")) + "\n" for x in new)
            st["cursor"] = cur; keep()
            if time.time() - said > 60: said = time.time(); status(f"settled {name}: {path}, {st['read']:,} read, {len(known):,} kept")
            if not cur or not ms or v.enough(ms): break
        if stop(): return 1
        st["cursor"] = ""
        if path.startswith("hist"): st.setdefault("listed", []).append(path)          # the archive doesn't change: read once
        else: st.setdefault("this_time", []).append(path)
        keep()
    have = {r[0] for r in lines(done)}; n = bad = 0; total = len(known)
    for m in lines(todo):
        if stop(): return 1
        if m["id"] in have: continue
        try: times = mondays(m["opened"], m["closed"]); ps = v.prices(m, times)
        except Exception as e: bad += 1; print("not read:", name, m["id"], repr(e)[:120], flush=True); continue
        have.add(m["id"]); n += 1
        with open(done, "a") as f: f.write(json.dumps([m[c] for c in COLS[:9]] + [times[0] if times else None, ps], separators=(",", ":")) + "\n")
        if n % 200 == 0: status(f"settled {name}: prices of {len(have):,} of {total:,} markets, {bad} not read")
        if n % 5000 == 0: publish(name, folder)
    st["read_to"], st["done_at"] = st.pop("began"), int(time.time()); st.pop("this_time", None); st["read"] = 0; st["marked"] = True; keep(); status(f"settled {name}: done, {publish(name, folder, True)} markets by year, {bad} not read"); return 0
