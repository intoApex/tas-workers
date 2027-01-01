#!/usr/bin/env python3
"""Every position OKX's lead traders closed (2027-01-02), as far back as OKX shows it (about three months), and everything after that, once a week.

Copiers follow these people. What the ones who lose and the ones who win hold, for how long and with how much leverage, says what their copiers do a moment later.
OKX only shows traders who still lead, so one who stopped is missing unless he was read before.

  /data/leads/<code>.json               one trader's closed positions, kept
  /public/past/leads/okx.json.gz        {"traders": [...], "cols", "rows"}: traders are numbers here, never names or codes
OKX's public copy-trading endpoints, about two requests a second, no keys, standard library only.
"""
import gzip, json, os, time, urllib.parse
from funding import DATA, PUB, ask, load, write
U = "https://www.okx.com/api/v5/copytrading/"; COLS = ["trader", "market", "side", "leverage", "opened", "closed", "open_price", "close_price", "margin", "result"]
q = urllib.parse.urlencode
num = lambda x: float(x) if x not in (None, "") else None


def leaders():
    """{code: what OKX says about him today}."""
    out, page = {}, 1
    while page <= 60:
        r = ask(U + "public-lead-traders?" + q({"instType": "SWAP", "limit": 20, "page": page}), pause=.5) or {}; L = ((r.get("data") or [{}])[0]).get("ranks") or []
        for x in L: out[x["uniqueCode"]] = {"lead_days": num(x.get("leadDays")), "copiers": num(x.get("copyTraderNum")), "pnl_ratio_90d": num(x.get("pnlRatio")), "aum": num(x.get("aum"))}
        if len(L) < 20: break
        page += 1
    return out


def closed(code, have):
    """His closed positions that aren't in `have` yet, newest first."""
    out, after = {}, None
    while True:
        r = ask(U + "public-subpositions-history?" + q({"instType": "SWAP", "uniqueCode": code, "limit": 100, **({"after": after} if after else {})}), pause=.5) or {}; L = r.get("data") or []; new = [x for x in L if x["subPosId"] not in have and x["subPosId"] not in out]
        for x in new: out[x["subPosId"]] = [x["instId"], (x.get("posSide") or "net") if (x.get("posSide") or "net") != "net" else ("short" if (num(x.get("subPos")) or 0) < 0 else "long"), num(x.get("lever")), int(x["openTime"]), int(x["closeTime"] or 0), num(x.get("openAvgPx")), num(x.get("closeAvgPx")), num(x.get("margin")), num(x.get("pnlRatio"))]
        if len(L) < 100 or len(new) < len(L): return out
        after = L[-1]["subPosId"]


def run(status, stop=lambda: False, max_age=6.5 * 86400):
    folder = os.path.join(DATA, "leads"); os.makedirs(folder, exist_ok=True); sf = os.path.join(folder, "state.json"); st = load(sf) or {"numbers": {}}
    if time.time() - st.get("done_at", 0) < max_age: return 0
    who = leaders(); new = bad = 0
    for n, (c, x) in enumerate(who.items()):
        if stop(): return 1
        st["numbers"].setdefault(c, len(st["numbers"]) + 1); p = os.path.join(folder, c + ".json"); old = load(p) or {"positions": {}}
        try: got = closed(c, old["positions"])
        except Exception as e: bad += 1; print("not read:", c, repr(e)[:120], flush=True); continue
        new += len(got); write(p, json.dumps({"last": x, "seen": int(time.time()), "positions": {**old["positions"], **got}}, separators=(",", ":")).encode())
        if n % 20 == 0: status(f"leads: {n + 1} of {len(who)} traders, {new} positions, {bad} not read"); write(sf, json.dumps(st).encode())
    T, rows = [], []
    for c, k in st["numbers"].items():
        o = load(os.path.join(folder, c + ".json"))
        if o: T.append({"trader": k, "seen": o["seen"], **o["last"]}); rows += [[k, *r] for r in o["positions"].values()]
    st["done_at"] = int(time.time()); write(sf, json.dumps(st).encode()); write(os.path.join(PUB, "leads", "okx.json.gz"), gzip.compress(json.dumps({"traders": T, "cols": COLS, "rows": sorted(rows, key=lambda r: (r[4], r[0]))}, separators=(",", ":")).encode(), 9))
    status(f"leads: {len(T)} traders, {len(rows):,} closed positions, {new} new, {bad} not read"); return 0
