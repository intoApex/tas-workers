#!/usr/bin/env python3
"""What every open prediction market costs, once a day at 12:00 UTC (2027-01-02): Polymarket and Kalshi, bid and ask, and at Polymarket what $100 would really pay.

past/settled.py has the prices of markets that are over, but at Polymarket only one price, not what a buyer paid and a seller got. Nobody keeps that, so it has to
be written down while the markets are open. The results come later, from past/settled.py, by the same ids.

  /public/quotes/<day>.json.gz   {"at", "polymarket": {"cols", "rows", "new_cols", "new", "read", "no_quotes"}, "kalshi": {the same}}
      rows: one per open market that was made for eight days or more. Prices of Yes in tenths of a cent, 0 and 1000 where nobody bids or offers
      yes100, no100 (Polymarket): the average price in tenths of a cent at which $100 of Yes or No could be bought right then, null when the book isn't that deep
      yes_size, no_size (Kalshi): how many contracts are there at the best price for a buyer of Yes and of No
      new: the event, kind, question, dates and fee of every market seen for the first time
  /public/quotes/status.json     {"at", "day", "is"}
Public endpoints, no keys, it trades nothing. Standard library only. A day without a file gets one as soon as the recorder runs again after noon.
"""
import datetime as dt, gzip, json, os, sys, time, traceback, urllib.error, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); DATA, PUB = os.environ.get("QUOTES_DATA", "/data"), os.environ.get("QUOTES_PUBLIC", "/public/quotes")
UA = {"User-Agent": "TradingAgentStack-workers/1.0 (+https://tradingagentstack.com/about/; public data, once a day)", "Accept": "application/json", "Content-Type": "application/json"}
DAYS, NOON, AT_ONCE = 86400, 12 * 3600, 200
GAMMA, BOOKS, KALSHI = "https://gamma-api.polymarket.com/markets/keyset?", "https://clob.polymarket.com/books", "https://external-api.kalshi.com/trade-api/v2/"
q, tenth = urllib.parse.urlencode, lambda x: round(1000 * float(x))
num = lambda x: float(x) if x not in (None, "") else None


def ask(url, body=None, pause=.25, tries=5):
    """One polite request. None when there is nothing at the address."""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA, data=json.dumps(body).encode() if body is not None else None), timeout=60) as r: x = json.loads(r.read())
            time.sleep(pause); return x
        except urllib.error.HTTPError as e:
            if e.code in (400, 404): return None
            if i == tries - 1: raise
            time.sleep((30 if e.code in (403, 418, 429) else 5) * (i + 1))
        except Exception:
            if i == tries - 1: raise
            time.sleep(5 * (i + 1))


def when(x):
    """Seconds since 1970, or None."""
    if x in (None, ""): return None
    s = str(x).strip().replace(" ", "T").replace("Z", "+00:00"); s = s + ":00" if s[-3:-2] in "+-" else s
    try: d = dt.datetime.fromisoformat(s)
    except ValueError: return None
    return int((d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).timestamp())


def dollars(levels, side, money=100.0):
    """The average price of `money` dollars of Yes (from the asks) or of No (from the bids for Yes), in tenths of a cent; None when the book ends before."""
    L = sorted(((float(x["price"]) if side == "yes" else 1 - float(x["price"])), float(x["size"])) for x in levels or [] if float(x["size"]) > 0); left, got = money, 0.0
    for p, n in L:
        if p <= 0: continue
        k = min(n, left / p); got += k; left -= k * p
        if left < 1e-6: return round(1000 * money / got)
    return None


def polymarket():
    """(rows, new, read, no_quotes): every open market with an order book."""
    rows, more, read, dead, cur = [], [], 0, 0, ""
    while True:
        r = ask(GAMMA + q({"closed": "false", "limit": 100, "include_tag": "true", **({"after_cursor": cur} if cur else {})})) or {}; ms = r.get("markets") or []; read += len(ms)
        for m in ms:
            o, e = when(m.get("startDate")) or when(m.get("createdAt")), when(m.get("endDate"))
            if not o or (e and e - o < 8 * DAYS) or not m.get("enableOrderBook") or m.get("acceptingOrders") is False: continue
            b, a = num(m.get("bestBid")) or 0, num(m.get("bestAsk")); a = 1 if a in (None, 0) else a
            if b <= 0 and a >= 1: dead += 1; continue
            try: tok = json.loads(m.get("clobTokenIds") or "[]"); names = json.loads(m.get("outcomes") or "[]")
            except ValueError: continue
            if not tok: continue
            ev = (m.get("events") or [{}])[0]; tags = [t.get("slug") or t.get("label") or "" for t in (m.get("tags") or ev.get("tags") or [])]; f = m.get("feeSchedule") or {}
            rows.append([str(m["id"]), tenth(b), tenth(a), tenth(m.get("lastTradePrice") or 0), round(num(m.get("volumeNum")) or 0), round(num(m.get("liquidityNum")) or 0), None, None, str(tok[0])])
            more.append([str(m["id"]), str(ev.get("slug") or ev.get("id") or ""), ",".join(tags[:6]), (str(m.get("question") or "") + (f" | {names[0]}" if names and names[0] != "Yes" else ""))[:160], o, e, [f.get("rate"), f.get("exponent")] if m.get("feesEnabled") else None])
        cur = r.get("next_cursor") or ""
        if not cur or not ms: break
    at = {r[8]: r for r in rows}; todo = [[r[8] for r in rows[i:i + AT_ONCE]] for i in range(0, len(rows), AT_ONCE)]
    tries = 2 * len(todo) + 60
    while todo and tries > 0:
        t = todo.pop(); tries -= 1
        try: B = ask(BOOKS, [{"token_id": x} for x in t], tries=3)
        except Exception as e: print("books:", repr(e)[:120], flush=True); B = None
        if B is None:                                                                    # too many at once, or one of them is unknown: halves
            if len(t) > 1: todo += [t[:len(t) // 2], t[len(t) // 2:]]
            continue
        for b in B:
            r = at.get(str(b.get("asset_id")))
            if r: r[6], r[7] = dollars(b.get("asks"), "yes"), dollars(b.get("bids"), "no")
    return [r[:8] for r in rows], more, read, dead


def kalshi():
    s = ask(KALSHI + "series") or {}; kinds = {x.get("ticker"): x.get("category") or "" for x in s.get("series") or []}; rows, more, read, dead, cur = [], [], 0, 0, ""
    while True:
        r = ask(KALSHI + "markets?" + q({"status": "open", "limit": 1000, "mve_filter": "exclude", **({"cursor": cur} if cur else {})})) or {}; ms = r.get("markets") or []; read += len(ms)
        for m in ms:
            o, e = when(m.get("open_time")), when(m.get("expected_expiration_time")) or when(m.get("latest_expiration_time"))
            if not o or not e or e - o < 8 * DAYS: continue
            b, a = num(m.get("yes_bid_dollars")) or 0, num(m.get("yes_ask_dollars")); a = 1 if a in (None, 0) else a
            if b <= 0 and a >= 1: dead += 1; continue
            g = str(m.get("event_ticker") or ""); text = " | ".join(x for x in (m.get("title"), m.get("yes_sub_title")) if x)
            rows.append([m["ticker"], tenth(b), tenth(a), tenth(m.get("last_price_dollars") or 0), round(num(m.get("volume_fp")) or 0), round(num(m.get("open_interest_fp")) or 0), round(num(m.get("yes_ask_size_fp")) or 0), round(num(m.get("yes_bid_size_fp")) or 0)])
            more.append([m["ticker"], g, kinds.get(g.split("-")[0], ""), text[:160], o, e, None])
        cur = r.get("cursor") or ""
        if not cur or not ms: break
    return rows, more, read, dead


VENUES = {"polymarket": (polymarket, ["id", "bid", "ask", "last", "volume", "liquidity", "yes100", "no100"]), "kalshi": (kalshi, ["id", "bid", "ask", "last", "volume", "open_interest", "yes_size", "no_size"])}


def write(path, blob):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f: f.write(blob)
    os.replace(path + ".tmp", path)


def status(day, line): print(day, line, flush=True); write(os.path.join(PUB, "status.json"), json.dumps({"at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "day": day, "is": line}).encode())


def snapshot(day):
    """Both venues into one file. One that fails leaves the other standing; if both fail there is no file and it is tried again."""
    out, line = {"at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, []
    for v, (read, cols) in VENUES.items():
        try: rows, more, n, dead = read()
        except Exception as e: traceback.print_exc(); line.append(f"{v} not read: {e!r}"[:160]); continue
        p = os.path.join(DATA, f"known-{v}.json"); known = set(json.load(open(p))) if os.path.exists(p) else set()
        new = [m for m in more if m[0] not in known]; out[v] = {"cols": cols, "rows": rows, "new_cols": ["id", "group", "category", "text", "opened", "planned_end", "fee"], "new": new, "read": n, "no_quotes": dead}
        line.append(f"{v} {len(rows):,} markets, {len(new):,} new, {dead:,} without a bid or an offer")
        out.setdefault("_known", {})[p] = known | {m[0] for m in more}
    keep = out.pop("_known", {})
    if keep:
        write(os.path.join(PUB, f"{day}.json.gz"), gzip.compress(json.dumps(out, separators=(",", ":")).encode()))
        for p, k in keep.items(): write(p, json.dumps(sorted(k)).encode())
    status(day, "; ".join(line)); return bool(keep)


if __name__ == "__main__":
    start = os.path.getmtime(os.path.abspath(__file__))
    while os.path.getmtime(os.path.abspath(__file__)) == start:
        t = time.time(); day = time.strftime("%Y-%m-%d", time.gmtime(t)); wait = 20
        if t % DAYS >= NOON and not os.path.exists(os.path.join(PUB, f"{day}.json.gz")) and not snapshot(day): wait = 900
        time.sleep(wait)
    print("new code on disk: restarting", flush=True)
