"""Strategy Lab realism layer (2026-12-03, from the Dec 1 audit of the testing engine).

A forward paper record from the backtester is too kind in four ways the audit measured. This works out, for each
strategy, what is left after each one is accounted for. Everything is computed from the trades a backtest already
produced and from candles and order-book samples on disk, so the daily run does not get longer.

1. Costs. Every 15 minutes the lab reads Binance's order book for its 20 coins and records what crossing the book
   costs, per side, for orders of several sizes. A market order (a stop, a liquidation, a strategy that uses market
   orders) pays that cost on top of the exchange fee. "Typical" uses the median of the last 7 days of samples,
   "stressed" charges every fill, market or limit, the 90th-percentile cost.
2. Limit fills. The backtester fills a limit order the moment a candle touches its price. A real limit order is only
   certain to fill when the price trades through it, at least one tick past. Using 1-minute candles, an entry that the
   price never traded through within its candle and the next is dropped, and an exit that was not traded through is
   moved to the close of that window.
3. Holding, matched to time in market. Holding the 20 coins is compared hour by hour with the share of the wallet the
   strategy actually had in the market, so a bot that sat in cash is not credited with dodging a falling market.
4. Luck. 1,000 random-entry twins per strategy trade the same coins, the same number of times, for the same lengths,
   entering at random; and the deflated Sharpe ratio (Bailey and Lopez de Prado, 2014) discounts each strategy's
   risk-adjusted return for how many strategies the lab has tried.

The stage each strategy has reached (testing, candidate, proven on paper) is worked out from these with the rules
published on the methodology page, together with the list of rules it does not meet yet.
"""
import datetime as dt, glob, gzip, hashlib, json, math, os, statistics, time, urllib.request

SIZES = (100, 250, 500, 1000, 2500, 5000, 10000)   # order sizes in USDT whose cost is recorded
SAMPLE_EVERY = 900                                  # seconds between order-book samples
PLAIN_DAYS = 30                                     # the newest days of samples stay unpacked; older ones are gzipped and kept
MODEL_DAYS = 7                                      # days of samples behind the cost model
MIN_SAMPLES = 24                                    # a coin needs this many samples before it gets a cost
MARKET_EXITS = {"stop_loss", "stoploss", "trailing_stop_loss", "stoploss_on_exchange", "liquidation",
                "emergency_exit", "force_exit", "partial_exit_market"}
TWINS = 1000
UA = {"User-Agent": "tradingagentstack.com strategy lab (+https://tradingagentstack.com/methodology/)"}


def _get(url, timeout=15):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.load(r)


def _sym(pair):
    return pair.split(":")[0].replace("/", "")


# ---- 1. order-book samples and the cost model -------------------------------------------------------------------------

def walk(levels, notional):
    """Average price of a market order of `notional` quote currency against `levels` [(price, qty)], best first.
    Returns (average price, True if the book shown was deep enough)."""
    left, qty = notional, 0.0
    for p, q in levels:
        take = min(left, p * q)
        qty += take / p; left -= take
        if left <= 1e-9:
            return notional / qty, True
    return (notional - left) / qty if qty else None, False


def book_row(pair, bids, asks, t):
    bids = [(float(p), float(q)) for p, q in bids]; asks = [(float(p), float(q)) for p, q in asks]
    if not bids or not asks:
        return None
    mid = (bids[0][0] + asks[0][0]) / 2
    row = {"t": int(t), "pair": pair, "mid": mid, "half_spread_bps": round((asks[0][0] - bids[0][0]) / 2 / mid * 1e4, 4),
           "buy_bps": {}, "sell_bps": {}}
    for n in SIZES:
        b, okb = walk(asks, n); s, oks = walk(bids, n)
        if b and okb: row["buy_bps"][str(n)] = round((b / mid - 1) * 1e4, 4)
        if s and oks: row["sell_bps"][str(n)] = round((1 - s / mid) * 1e4, 4)
    return row


def sample_books(pairs, fut, folder, now=None):
    """One sample of every coin's order book, appended to that day's file. Returns the number of coins read."""
    now = int(now or time.time())
    base = "https://fapi.binance.com/fapi/v1/depth?limit=100&symbol=" if fut else "https://api.binance.com/api/v3/depth?limit=100&symbol="
    os.makedirs(folder, exist_ok=True)
    rows = []
    for p in pairs:
        try:
            j = _get(base + _sym(p))
            r = book_row(p, j.get("bids") or [], j.get("asks") or [], now)
            if r: rows.append(r)
        except Exception:
            continue
    if rows:
        with open(os.path.join(folder, "books-" + dt.datetime.utcfromtimestamp(now).strftime("%Y-%m-%d") + ".jsonl"), "a") as f:
            for r in rows: f.write(json.dumps(r, separators=(",", ":")) + "\n")
    pack_books(folder)
    return len(rows)


def pack_books(folder, plain=PLAIN_DAYS):
    """Every day's order-book samples are kept for good (2026-12-22; until then a day was deleted after 30). Nobody can fetch
    a past order book again, so this is the one part of the cost model that can't be rebuilt. The newest `plain` days stay as
    they are, for cost_model(); older ones are gzipped to about a tenth. A day's plain file goes only once its packed copy has
    been read back and matches it, byte for byte. Returns the days packed now."""
    done = []
    for old in sorted(glob.glob(os.path.join(folder, "books-*.jsonl")))[:-plain]:
        gz, tmp = old + ".gz", old + ".gz.part"
        try:
            data = open(old, "rb").read()
            if os.path.exists(gz):  # packed on an earlier day, and more was written since: never lose either part
                have = gzip.open(gz, "rb").read()
                if not data.startswith(have): data = have + data
            with gzip.open(tmp, "wb") as f: f.write(data)
            if gzip.open(tmp, "rb").read() != data: raise OSError("the packed copy does not match")
            os.replace(tmp, gz); os.remove(old); done.append(os.path.basename(old))
        except (OSError, EOFError):
            try: os.remove(tmp)
            except OSError: pass
    return done


def fetch_ticks(pairs, fut, folder):
    """Each coin's price step (tick size) from Binance's exchange info, kept for a day."""
    path = os.path.join(folder, "ticks.json")
    try:
        old = json.load(open(path))
        if time.time() - old.get("at", 0) < 86400: return old["ticks"]
    except Exception:
        old = None
    try:
        j = _get("https://fapi.binance.com/fapi/v1/exchangeInfo" if fut else "https://api.binance.com/api/v3/exchangeInfo?permissions=SPOT", 30)
        want = {_sym(p): p for p in pairs}; ticks = {}
        for s in j.get("symbols") or []:
            if s.get("symbol") in want:
                for flt in s.get("filters") or []:
                    if flt.get("filterType") == "PRICE_FILTER": ticks[want[s["symbol"]]] = float(flt["tickSize"])
        if ticks:
            os.makedirs(folder, exist_ok=True)
            json.dump({"at": time.time(), "ticks": ticks}, open(path, "w"))
            return ticks
    except Exception:
        pass
    return (old or {}).get("ticks") or {}


def _pct(xs, q):
    xs = sorted(xs)
    if not xs: return None
    k = (len(xs) - 1) * q; f = math.floor(k); c = math.ceil(k)
    return xs[f] if f == c else xs[f] + (xs[c] - xs[f]) * (k - f)


def cost_model(folder, now=None, days=MODEL_DAYS):
    """{pair: {"samples": n, "half_spread_bps": median, "buy": {size: {"typical": bps, "stressed": bps}}, "sell": ...}}
    from the last `days` of samples. A coin with fewer than MIN_SAMPLES samples is left out."""
    now = now or time.time(); cut = now - days * 86400
    by = {}
    for path in sorted(glob.glob(os.path.join(folder, "books-*.jsonl")))[-(days + 1):]:
        for line in open(path):
            try: r = json.loads(line)
            except ValueError: continue
            if r.get("t", 0) >= cut: by.setdefault(r["pair"], []).append(r)
    out = {}
    for pair, rows in by.items():
        if len(rows) < MIN_SAMPLES: continue
        m = {"samples": len(rows), "half_spread_bps": round(statistics.median(r["half_spread_bps"] for r in rows), 3)}
        for side in ("buy", "sell"):
            m[side] = {}
            for n in SIZES:
                xs = [r[side + "_bps"][str(n)] for r in rows if str(n) in r.get(side + "_bps", {})]
                if len(xs) >= MIN_SAMPLES // 2:
                    m[side][str(n)] = {"typical": round(statistics.median(xs), 3), "stressed": round(_pct(xs, 0.9), 3)}
        out[pair] = m
    return out


def side_cost(model, pair, side, notional, level):
    """Cost in basis points of crossing the book for one fill, or None if the coin has no cost yet. Sizes above the
    largest sampled one are charged the largest size's cost, scaled up by the square root of the size ratio."""
    m = (model.get(pair) or {}).get(side) or {}
    if not m: return None
    sizes = sorted(int(k) for k in m)
    for n in sizes:
        if notional <= n: return m[str(n)][level]
    top = sizes[-1]
    return m[str(top)][level] * math.sqrt(notional / top)


# ---- candles --------------------------------------------------------------------------------------------------------

class Candles:
    """1-minute and hourly candles from Freqtrade's data folder, loaded once per pair."""

    def __init__(self, datadir, fut):
        self.datadir, self.fut, self._m1, self._h1 = datadir, fut, {}, {}

    def _path(self, pair, tf):
        name = pair.replace("/", "_").replace(":", "_")
        if self.fut: return os.path.join(self.datadir, "futures", f"{name}-{tf}-futures.feather")
        return os.path.join(self.datadir, f"{name}-{tf}.feather")

    def _load(self, pair, tf, cols):
        import numpy as np, pandas as pd
        d = pd.read_feather(self._path(pair, tf), columns=["date"] + cols)
        ms = ((d["date"] - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy("int64")
        return (ms,) + tuple(d[c].to_numpy("float64") for c in cols)

    def m1(self, pair):
        if pair not in self._m1:
            try: self._m1[pair] = self._load(pair, "1m", ["high", "low", "close"])
            except Exception: self._m1[pair] = None
        return self._m1[pair]

    def h1(self, pair):
        if pair not in self._h1:
            try: self._h1[pair] = self._load(pair, "1h", ["close"])
            except Exception: self._h1[pair] = None
        return self._h1[pair]


def tf_ms(tf):
    n, u = int(tf[:-1]), tf[-1]
    return n * {"m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}[u]


def traded_through(c, pair, side, price, ts, window_ms, tick):
    """True if, within [ts, ts + window), the price went at least one tick past `price` against a resting order
    (below it for a buy, above it for a sell); False if not; None if there are no 1-minute candles for it."""
    import numpy as np
    m = c.m1(pair)
    if m is None: return None
    ms, hi, lo, _ = m
    i0 = int(np.searchsorted(ms, ts, "left")); i1 = int(np.searchsorted(ms, ts + window_ms, "left"))
    if i1 <= i0: return None
    step = tick or 0.0
    return bool(lo[i0:i1].min() <= price - step - 1e-12) if side == "buy" else bool(hi[i0:i1].max() >= price + step + 1e-12)


def window_close(c, pair, ts, window_ms):
    import numpy as np
    m = c.m1(pair)
    if m is None: return None
    ms, _, _, cl = m
    i = int(np.searchsorted(ms, ts + window_ms, "left")) - 1
    return float(cl[i]) if i >= 0 else None


# ---- 2. after costs and the trade-through rule ---------------------------------------------------------------------

def check_fills(s, ticks, candles, market_orders=False):
    """The trade-through rule, applied once to every fill of a record (2026-12-09: split out of after_costs so the costs can
    be worked out again at other wallet sizes without checking the candles again). Returns (counts, rows): one row per trade,
    {"t": the trade, "drop": its first entry never traded through, "shift": what moving untouched exits to the window's
    close changed it by, "fills": [(side, notional, limit order?)]}."""
    trades = s.get("trades") or []
    win = 2 * tf_ms(s.get("timeframe") or "5m")
    counts = {"dropped_entries": 0, "moved_exits": 0, "unchecked_fills": 0}
    rows = []
    for t in trades:
        pair = t["pair"]
        fills = sorted((o for o in t.get("orders") or [] if o.get("order_filled_timestamp")), key=lambda o: o["order_filled_timestamp"])
        drop, shift, kinds = False, 0.0, []
        for i, o in enumerate(fills):
            tag = o.get("ft_order_tag") or ("" if o.get("ft_is_entry") else t.get("exit_reason") or "")
            limit = not market_orders and (o.get("ft_is_entry") or tag not in MARKET_EXITS)
            kinds.append(limit)
            if not limit or tag == "force_exit": continue
            ok = traded_through(candles, pair, o["ft_order_side"], float(o["safe_price"]), int(o["order_filled_timestamp"]), win, ticks.get(pair))
            if ok is None:
                counts["unchecked_fills"] += 1; continue
            if ok: continue
            if o.get("ft_is_entry"):
                if i == 0: drop = True; break
                continue  # a later buy of a DCA trade: kept, counted below as unchecked
            px = window_close(candles, pair, int(o["order_filled_timestamp"]), win)
            if px is None: counts["unchecked_fills"] += 1; continue
            amt = float(o["amount"]); p = float(o["safe_price"])
            shift += amt * (px - p) if o["ft_order_side"] == "sell" else amt * (p - px)
            counts["moved_exits"] += 1
        if drop: counts["dropped_entries"] += 1
        rows.append({"t": t, "drop": drop, "shift": shift,
                     "fills": [(o["ft_order_side"], float(o["amount"]) * float(o["safe_price"]), limit) for o, limit in zip(fills, kinds)]})
    return counts, rows


def _priced(rows, model, pair_of, level, scale=1.0, counts=None, adj=None):
    """Total result in quote currency of checked trades at `scale` times their size, with `level` costs."""
    total = 0.0
    for row in rows:
        t = row["t"]
        if row["drop"]:
            if adj is not None and t.get("close_timestamp"): adj.append((int(t["close_timestamp"]), -float(t.get("profit_abs") or 0.0)))
            continue
        cost = 0.0
        for side, notional, limit in row["fills"]:
            if level == "typical" and limit: continue  # a limit order that traded through pays no spread
            bps = side_cost(model, pair_of(t), side, notional * scale, level)
            if bps is None:
                if counts is not None: counts["uncosted_fills"] += 1
                continue
            cost += notional * scale * bps / 1e4
        total += (float(t.get("profit_abs") or 0.0) + row["shift"]) * scale - cost
        if adj is not None and t.get("close_timestamp"): adj.append((int(t["close_timestamp"]), row["shift"] - cost))
    return total


def after_costs(s, model, ticks, candles, market_orders=False, per_trade=False, checked=None):
    """The forward record again, with costs and the trade-through rule. Returns None when no coin has a cost yet.
    per_trade: also "_adj", [(close time in ms, what costs and the rule changed that trade's result by, typical costs)],
    for the after-costs equity curve (2026-12-06; not published as such). checked: check_fills()'s answer, if already known."""
    trades = s.get("trades") or []
    start = float(s.get("starting_balance") or 1000.0)
    if not model:
        return None
    counts, rows = checked if checked is not None else check_fills(s, ticks, candles, market_orders)
    out = dict(counts, uncosted_fills=0)
    pair_of = lambda t: t["pair"]
    adj = [] if per_trade else None
    typical = _priced(rows, model, pair_of, "typical", counts=out, adj=adj)
    stressed = _priced(rows, model, pair_of, "stressed")
    out["profit_total"] = round(typical / start, 6)
    out["profit_total_stressed"] = round(stressed / start, 6)
    out["trades"] = len(trades) - out["dropped_entries"]
    if per_trade: out["_adj"] = adj
    return out


# ---- 2b. size limit (2026-12-09) ------------------------------------------------------------------------------------

WALLETS = (1000, 2500, 5000, 10000, 25000, 50000, 100000)  # paper wallets the record is priced at, in USDT


def size_limit(s, model, checked, wallets=WALLETS):
    """How large a wallet the record still makes money at, once crossing the order book costs what it would at that size.
    Every trade is scaled with the wallet, and every fill pays the stressed (90th-percentile) cost of an order its new size.
    Orders above the largest sampled size are charged by side_cost()'s square-root rule, and are flagged as estimated.
    The trade-through rule and dropped entries are kept as at $1,000: a larger limit order could also fill only in part,
    which is not modelled, so the real limit is if anything lower. None if the record is not up after stressed costs at the
    lab's own $1,000, or no coin has a cost yet."""
    if not model:
        return None
    start = float(s.get("starting_balance") or 1000.0)
    counts, rows = checked
    pair_of = lambda t: t["pair"]
    top = 0
    for m in model.values():
        for side in ("buy", "sell"):
            for k in (m.get(side) or {}):
                top = max(top, int(k))
    by, limit, still_up = {}, None, True
    for w in sorted(wallets):
        pct = _priced(rows, model, pair_of, "stressed", scale=w / start) / w
        by[str(w)] = round(pct, 6)
        if still_up and pct > 0: limit = w
        else: still_up = False
    if limit is None:
        return {"limit_usd": None, "by_wallet": by, "level": "stressed", "why": "not up after stressed costs at the lab's own wallet"}
    k = limit / start
    biggest = max([n * k for row in rows if not row["drop"] for _, n, _ in row["fills"]] or [0.0])
    return {"limit_usd": limit, "by_wallet": by, "level": "stressed", "largest_order_usd": round(biggest, 2),
            "sampled_up_to_usd": top, "estimated": bool(top and biggest > top), "beyond_largest_tried": limit == max(wallets)}


# ---- 2c. the live paper copy against the replay (2026-12-09) --------------------------------------------------------

def _ms(v):
    """Milliseconds since 1970 from a Freqtrade webhook date ("2026-12-09 10:00:00+00:00", ISO, or epoch), or None."""
    if v is None or v == "": return None
    if isinstance(v, (int, float)): return int(v if v > 1e11 else v * 1000)
    try:
        d = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None: d = d.replace(tzinfo=dt.timezone.utc)
    return int(d.timestamp() * 1000)


def live_trades(events, end_ms):
    """Trades of a live paper copy from its fill events (runner/hub.py's events.jsonl), as they stood at end_ms:
    [{"pair", "open_ms", "close_ms" or None, "amount", "open_rate", "stake", "profit_abs" (closed only)}]."""
    by = {}
    for ev in events:
        tid = str(ev.get("trade_id"))
        if ev.get("event") == "entry_fill":
            t0 = _ms(ev.get("open_date")) or _ms(ev.get("received"))
            if t0 is None or t0 > end_ms or tid in by: continue
            by[tid] = {"pair": ev.get("pair"), "open_ms": t0, "close_ms": None, "amount": float(ev.get("amount") or 0.0),
                       "open_rate": float(ev.get("open_rate") or 0.0), "stake": float(ev.get("stake_amount") or 0.0)}
        elif ev.get("event") == "exit_fill" and tid in by:
            t1 = _ms(ev.get("close_date")) or _ms(ev.get("received"))
            if t1 is None or t1 > end_ms: continue
            tr = by[tid]
            stake = float(ev.get("stake_amount") or tr["stake"] or 0.0)
            tr.update(close_ms=t1, profit_abs=float(ev.get("profit_ratio") or 0.0) * stake)
    return sorted(by.values(), key=lambda x: x["open_ms"])


def compare_live(replay, events, start_ms, mark, wallet=1000.0):
    """A live paper copy against the lab's replay of the same bot over the same window. Both start empty at start_ms (a UTC
    midnight: the runner starts a copy only then). replay: Freqtrade's result for a backtest from that day; events: the
    copy's fills; mark(pair, ms): a price for valuing positions still open at the replay's end. Trades are paired when they
    are on the same coin and open within one candle of each other.
    The gap is live minus replay, in percentage points of the $1,000 paper wallet."""
    end_ms = int(replay["backtest_end_ts"])
    tf = tf_ms(replay.get("timeframe") or "5m")
    rep = [t for t in replay.get("trades") or [] if int(t["open_timestamp"]) >= start_ms]
    rep_profit = sum(float(t.get("profit_abs") or 0.0) for t in rep)
    live = live_trades(events, end_ms)
    live_profit = 0.0; still_open = 0
    for t in live:
        if t["close_ms"] is not None:
            live_profit += t["profit_abs"]
        else:
            px = mark(t["pair"], end_ms)
            if px is not None and t["amount"]:
                live_profit += t["amount"] * (px - t["open_rate"]); still_open += 1
    used, pairs = set(), []
    for r in sorted(rep, key=lambda t: int(t["open_timestamp"])):
        best = None
        for i, l in enumerate(live):
            if i in used or l["pair"] != r["pair"]: continue
            d = abs(l["open_ms"] - int(r["open_timestamp"]))
            if d <= tf and (best is None or d < best[0]): best = (d, i)
        if best is not None:
            used.add(best[1]); pairs.append((r, live[best[1]]))
    closed = [(r, l) for r, l in pairs if l["close_ms"] is not None]
    per_trade = (sum(l["profit_abs"] - float(r.get("profit_abs") or 0.0) for r, l in closed) / len(closed) / wallet * 100) if closed else None
    utc = lambda ms: dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
    return {"since": utc(start_ms).strftime("%Y-%m-%d"), "until": utc(end_ms).strftime("%Y-%m-%dT%H:%MZ"),
            "days": round((end_ms - start_ms) / 86_400_000, 2),
            "replay_profit_pct": round(rep_profit / wallet * 100, 3), "live_profit_pct": round(live_profit / wallet * 100, 3),
            "gap_points": round((live_profit - rep_profit) / wallet * 100, 3),
            "replay_trades": len(rep), "live_trades": len(live), "matched": len(pairs),
            "missed_by_live": len(rep) - len(pairs), "extra_in_live": len(live) - len(pairs), "live_open_valued": still_open,
            "per_matched_trade_gap_points": None if per_trade is None else round(per_trade, 4)}


# ---- copying (2026-12-20, engine fix 2) ----------------------------------------------------------------------------
# A bot may be offered for copying (Pro) only when the Lab's record and a live paper copy on the venue users copy on
# (Hyperliquid first) have agreed for a while: a replay can be right and still not be what a user would get there.
COPY_DAYS, COPY_GAP, COPY_MATCH = 14, 2.0, 0.8
# Four more rules (2026-12-22, owner: Pro needs more work before anyone pays to copy). On Dec 21 the only Candidate, ClucMay72018,
# had made 88% of its profit on one day (Dec 5) and had not traded since Dec 10; most other bots that were up had the same shape.
# Thirty trades in one crash are closer to one bet than to thirty. And beating 95% of random twins lets about 1 in 20 bots with
# no edge through, so a Candidate has to do it again, on days nobody had seen when it became one:
COPY_TRADE_DAYS = 10     # it opened trades on at least this many separate days
COPY_BEST_DAY = 0.40     # no single day made more than this share of its profit
COPY_ACTIVE_DAYS = 14    # it opened a trade in the last this many days
COPY_CONFIRM_DAYS = 30   # days since it became a Candidate, over which it is up again after stressed costs


def record_shape(trades, end_ms):
    """What a record is made of: on how many days it opened trades, how much of its profit came from its best day (by the day a
    trade closed, UTC), and when it last opened one. best_day_share is None when the record is not up. Trades still open at the
    end count at their value then. best_day_usd and best_week_usd (2026-12-23, asked for by a reader on Reddit): what the best day
    and the best 7 days in a row made, so anyone can see the record without them, up or down."""
    day = lambda ms: dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc).date()
    if not trades: return {"trade_days": 0, "best_day": None, "best_day_share": None, "last_trade": None, "trades_14d": 0}
    by = {}; week = dt.timedelta(days=7)
    for t in trades: by[day(t["close_timestamp"])] = by.get(day(t["close_timestamp"]), 0.0) + float(t.get("profit_abs") or 0.0)
    total = sum(by.values()); best = max(by, key=by.get)
    opens = [int(t["open_timestamp"]) for t in trades]
    return {"trade_days": len({day(x) for x in opens}), "best_day": str(best),
            "best_day_share": round(by[best] / total, 4) if total > 0 else None, "best_day_usd": round(by[best], 2),
            "best_week_usd": round(max(sum(v for d, v in by.items() if a <= d < a + week) for a in by), 2), "last_trade": str(day(max(opens))),
            "trades_14d": sum(x >= int(end_ms) - COPY_ACTIVE_DAYS * 86_400_000 for x in opens)}


def median_day(curve):
    """The middle day of a record in dollars, open positions at their price each midnight (UTC), or None under 5 whole days."""
    eq = [float(x) for x in ((curve or {}).get("daily") or {}).get("equity") or []]
    return round(statistics.median(b - a for a, b in zip(eq[:-1], eq[1:])), 2) if len(eq) >= 6 else None


def candidate_since(prev, r, today):
    """{"on", "stressed"} from the day a bot reached a stage and what it was worth then after stressed costs; the same entry
    while it keeps a stage, None once it loses it (so the 30 days start again if it comes back)."""
    if r.get("stage") not in ("candidate", "proven_paper"): return None
    if prev: return prev
    st = ((r.get("realism") or {}).get("after_costs") or {}).get("profit_total_stressed")
    return {"on": str(today), "stressed": st}


def copy_ready(r, today=None):
    """{"ok", "needs"} for a spot bot at a stage or with a Hyperliquid copy, else None. needs: what is missing, in plain words."""
    if r.get("status") != "ok":
        return None
    st, lc = r.get("stage"), r.get("live_copy_hl")
    staged = st in ("candidate", "proven_paper")
    if not staged and not lc:
        return None
    needs = []
    if not staged:
        needs.append("reach Candidate: 30 days and 30 trades, up after stressed costs and ahead of 95% of its random twins")
    if r.get("lookahead_bias") is not False:
        needs.append("a clean lookahead check")
    if r.get("recursive_ok") is not True:
        needs.append("a clean warm-up check")
    if r.get("frozen"):
        needs.append("a record that is still running (this one is frozen)")
    if not r.get("detail") and (r.get("live") or {}).get("timeframe") != "1m":
        needs.append("a minute-by-minute replay (this record is replayed candle by candle)")
    sh = (r.get("live") or {}).get("shape") or {}
    td, bd = int(sh.get("trade_days") or 0), sh.get("best_day_share")
    if td < COPY_TRADE_DAYS:
        needs.append(f"trades opened on {COPY_TRADE_DAYS} separate days ({td} so far)")
    if bd is None:
        needs.append("a record that is up, spread over more than one day")
    elif bd > COPY_BEST_DAY:
        needs.append(f"no single day above {COPY_BEST_DAY:.0%} of its profit (its best day, {sh.get('best_day')}, made {bd:.0%})")
    if not sh.get("trades_14d"):
        needs.append(f"a trade in the last {COPY_ACTIVE_DAYS} days (its last was {sh.get('last_trade') or 'never'})")
    cs = r.get("candidate_since") or {}
    if staged:
        nd = (today or dt.datetime.now(dt.timezone.utc).date()) - dt.date.fromisoformat(cs["on"]) if cs.get("on") else dt.timedelta(0)
        now = ((r.get("realism") or {}).get("after_costs") or {}).get("profit_total_stressed")
        if nd.days < COPY_CONFIRM_DAYS:
            needs.append(f"{COPY_CONFIRM_DAYS} more days after becoming a Candidate ({nd.days} so far)")
        elif now is None or cs.get("stressed") is None or (1 + now) <= (1 + cs["stressed"]):
            needs.append(f"to be up again after stressed costs since it became a Candidate on {cs['on']}")
    if not lc or lc.get("days") is None:
        needs.append("a live paper copy on Hyperliquid")
    else:
        d = float(lc.get("days") or 0)
        if d < COPY_DAYS:
            needs.append(f"{COPY_DAYS} days of its live copy on Hyperliquid ({d:.0f} so far)")
        g = lc.get("gap_points")
        if g is None or abs(float(g)) > COPY_GAP:
            needs.append(f"its Hyperliquid copy within {COPY_GAP:g} points of the replay over the same days ("
                         + ("not measured yet" if g is None else f"{float(g):+.2f} now") + ")")
        rt, m = int(lc.get("replay_trades") or 0), int(lc.get("matched") or 0)
        if rt and m / rt < COPY_MATCH:
            needs.append(f"its Hyperliquid copy making at least {COPY_MATCH:.0%} of the replay's trades ({m} of {rt} so far)")
    return {"ok": not needs, "needs": needs}


# ---- 3. holding, matched to time in market -------------------------------------------------------------------------

def basket_hourly(candles, pairs, hours):
    """Equal-weight return of the coins for each hour in `hours` (ms, hour starts), from hourly closes."""
    import numpy as np
    rets = []
    for p in pairs:
        h = candles.h1(p)
        if h is None: continue
        ms, cl = h
        i = np.searchsorted(ms, hours, "right") - 1
        ok = i >= 1
        r = np.where(ok, cl[np.clip(i, 0, None)] / cl[np.clip(i - 1, 0, None)] - 1, np.nan)
        rets.append(r)
    if not rets: return None
    return np.nanmean(np.vstack(rets), axis=0)


def holding_series(s, candles, pairs):
    """(hour ends in ms, what $1 held in the coins with the strategy's own exposure was worth at each). None if it cannot
    be worked out. The curve behind matched_holding()."""
    import numpy as np
    h0 = -(-int(s["backtest_start_ts"]) // 3600000) * 3600000
    n = (int(s["backtest_end_ts"]) - h0) // 3600000
    if n < 2: return None
    hours = h0 + 3600000 * np.arange(1, n + 1, dtype="int64")
    f = np.zeros(n); start = float(s.get("starting_balance") or 1000.0)
    for t in s.get("trades") or []:
        k0 = max(0, (int(t["open_timestamp"]) - h0) // 3600000); k1 = min(n, -(-(int(t["close_timestamp"]) - h0) // 3600000))
        if k1 <= k0: continue
        f[k0:k1] += float(t.get("max_stake_amount") or t.get("stake_amount") or 0.0) * float(t.get("leverage") or 1.0) / start
    r = basket_hourly(candles, pairs, hours)
    if r is None: return None
    return hours, np.cumprod(1 + np.clip(f * np.nan_to_num(r), -1, None))


def matched_holding(s, candles, pairs):
    """What holding the coins earned with the strategy's own exposure: each hour, the basket's return times the share of
    the starting wallet the strategy had in open positions (at cost, leverage included)."""
    try:
        import numpy as np
        h0 = -(-int(s["backtest_start_ts"]) // 3600000) * 3600000
        n = (int(s["backtest_end_ts"]) - h0) // 3600000
        if n < 2: return None
        hours = h0 + 3600000 * np.arange(1, n + 1, dtype="int64")  # hour ends
        f = np.zeros(n); start = float(s.get("starting_balance") or 1000.0)
        for t in s.get("trades") or []:
            k0 = max(0, (int(t["open_timestamp"]) - h0) // 3600000); k1 = min(n, -(-(int(t["close_timestamp"]) - h0) // 3600000))
            if k1 <= k0: continue
            f[k0:k1] += float(t.get("max_stake_amount") or t.get("stake_amount") or 0.0) * float(t.get("leverage") or 1.0) / start
        r = basket_hourly(candles, pairs, hours)
        if r is None: return None
        r = np.nan_to_num(r)
        full = float(np.prod(1 + r) - 1)
        matched = float(np.prod(1 + np.clip(f * r, -1, None)) - 1)
        return {"holding_matched": round(matched, 6), "holding_full": round(full, 6), "avg_exposure": round(float(f.mean()), 4)}
    except Exception:
        return None


# ---- 4a. random-entry twins -----------------------------------------------------------------------------------------

def twins(name, s, candles, n=TWINS, day=None):
    """Share of `n` random-entry twins the strategy's result beats. Each twin makes the same trades (coin, length,
    stake, leverage, direction, fees) but enters each one at a random minute of the record."""
    import numpy as np
    trades = [t for t in s.get("trades") or [] if t.get("close_timestamp") and t.get("open_timestamp")]
    if len(trades) < 5: return None
    start, end = int(s["backtest_start_ts"]), int(s["backtest_end_ts"])
    seed = int(hashlib.sha256(f"{name}|{day or ''}".encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    total = np.zeros(n); used = 0
    for t in trades:
        m = candles.m1(t["pair"])
        if m is None: continue
        ms, _, _, cl = m
        dur = max(60_000, int(t["close_timestamp"]) - int(t["open_timestamp"]))
        lo, hi = max(start, int(ms[0])), min(end, int(ms[-1])) - dur
        if hi <= lo: continue
        t0 = rng.integers(lo, hi, size=n)
        i0 = np.clip(np.searchsorted(ms, t0, "right") - 1, 0, len(ms) - 1)
        i1 = np.clip(np.searchsorted(ms, t0 + dur, "right") - 1, 0, len(ms) - 1)
        ret = cl[i1] / cl[i0] - 1
        if t.get("is_short"): ret = -ret
        lev = float(t.get("leverage") or 1.0)
        fee = (float(t.get("fee_open") or 0) + float(t.get("fee_close") or 0)) * lev
        stake = float(t.get("max_stake_amount") or t.get("stake_amount") or 0.0)
        total += stake * np.maximum(ret * lev - fee, -1.0)
        used += 1
    if used < 5: return None
    actual = sum(float(t.get("profit_abs") or 0) for t in trades)
    start_bal = float(s.get("starting_balance") or 1000.0)
    out = {"twins": n, "beat_share": round(float((actual > total).mean()), 4),
           "twin_median": round(float(np.median(total)) / start_bal, 6), "twin_p95": round(float(np.percentile(total, 95)) / start_bal, 6),
           "trades_used": used}
    try: sh = shifted_twins(name, s, candles, n, day)
    except Exception: sh = None
    if sh: out["shifted"] = sh
    return out


SHIFT_MIN_DAYS = 14   # a shorter record has too few really different places to slide the trades to


def shifted_twins(name, s, candles, n=TWINS, day=None):
    """The harder luck test (2026-12-27, suggested by readers of our Reddit post). The twins above enter at random minutes
    spread over the whole record, while a real bot's entries bunch together, often in one crash, so they are too easy to
    beat. Here each twin keeps the strategy's whole list of trades, with the gaps between them, and slides all of it by one
    random amount of time. What would run past the end of the record carries on from its start. Only the timing against the
    market changes. For information: no stage depends on it."""
    import numpy as np
    trades = [t for t in s.get("trades") or [] if t.get("close_timestamp") and t.get("open_timestamp")]
    legs = [(t, candles.m1(t["pair"])) for t in trades]
    legs = [(t, m) for t, m in legs if m is not None]
    if len(legs) < 5: return None
    lo = max([int(s["backtest_start_ts"])] + [int(m[0][0]) for _, m in legs])
    hi = min([int(s["backtest_end_ts"])] + [int(m[0][-1]) for _, m in legs])
    span, dayms = hi - lo, 86_400_000
    if span < SHIFT_MIN_DAYS * dayms: return None
    legs = [(t, m) for t, m in legs if int(t["open_timestamp"]) >= lo]
    if len(legs) < 5: return None
    seed = int(hashlib.sha256(f"shift|{name}|{day or ''}".encode()).hexdigest()[:8], 16)
    off = np.random.default_rng(seed).integers(dayms, span - dayms, size=n)  # at least a day away from the real timing
    total = np.zeros(n)
    for t, (ms, _, _, cl) in legs:
        dur = min(max(60_000, int(t["close_timestamp"]) - int(t["open_timestamp"])), span - 60_000)
        at = lambda x: cl[np.clip(np.searchsorted(ms, x, "right") - 1, 0, len(ms) - 1)]
        t0 = lo + (int(t["open_timestamp"]) - lo + off) % span
        t1 = t0 + dur
        grow = np.where(t1 <= hi, at(np.minimum(t1, hi)) / at(t0), at(np.full(n, hi)) / at(t0) * at(np.maximum(lo, t1 - span)) / at(np.full(n, lo)))
        ret = grow - 1
        if t.get("is_short"): ret = -ret
        lev = float(t.get("leverage") or 1.0)
        fee = (float(t.get("fee_open") or 0) + float(t.get("fee_close") or 0)) * lev
        total += float(t.get("max_stake_amount") or t.get("stake_amount") or 0.0) * np.maximum(ret * lev - fee, -1.0)
    actual = sum(float(t.get("profit_abs") or 0) for t, _ in legs)
    start_bal = float(s.get("starting_balance") or 1000.0)
    return {"twins": n, "beat_share": round(float((actual > total).mean()), 4), "twin_median": round(float(np.median(total)) / start_bal, 6),
            "twin_p95": round(float(np.percentile(total, 95)) / start_bal, 6), "trades_used": len(legs)}


# ---- 4b. luck adjustment -------------------------------------------------------------------------------------------

def daily_stats(hours, eq):
    """Sharpe ratio of daily returns (not annualised), skewness, kurtosis (normal = 3), the number of days and the daily
    returns themselves (for the luck bar's common window and its duplicate check; not published)."""
    import numpy as np
    d = eq[::24]
    if len(d) < 11: return None
    r = d[1:] / d[:-1] - 1
    sd = float(r.std(ddof=1))
    if not sd > 0: return None
    mu = float(r.mean()); z = (r - mu) / r.std(ddof=0)
    return {"sr": mu / sd, "skew": float((z ** 3).mean()), "kurt": float((z ** 4).mean()), "days": int(len(r)), "r": [float(x) for x in r]}


# The luck bar (2026-12-06). Bailey and Lopez de Prado's deflated Sharpe ratio asks how likely a strategy's Sharpe ratio is
# above the best one luck alone would give among all the strategies tried. That best-by-luck bar is the spread of the
# tried strategies' Sharpe ratios times the expected maximum of that many draws. Until Dec 6 the spread was the plain
# variance over every strategy, and the bar came out at 1.77 then 1.21 a day, above every strategy on the board (best 0.46),
# because steady losers such as fee-burning scalpers (UziChan2 at -4.63) widened it, and clones of one strategy counted
# as separate tries. Now:
#  - the spread is measured on the same last days for every strategy (the shortest record of at least LUCK_MIN_DAYS);
#  - it is the spread of the upper half (75th percentile minus the median, / 0.6745): luck is about the best results, and
#    a tail of steady losers below the median cannot widen it;
#  - it is never below the noise a Sharpe ratio measured on that many days has anyway (1 / sqrt(days - 1));
#  - strategies whose daily returns move together (correlation of at least LUCK_SAME) count as one try.
# Each record against the luck of its own length (2026-12-29). The spread above is measured on the shortest record's days, and
# with new bots joining every day that window stays near 20 to 27 days for good. Every bot was held to that bar, however long its
# own record: about 0.53 a day, a yearly Sharpe ratio of 10. In a simulation (160 bots, one with a true yearly Sharpe ratio of 4 and
# 1,400 days of record) that one passed 0 times in 60, so nothing could ever become Proven. The noise in a Sharpe ratio shrinks
# with the days behind it, so the bar now does too (luck_bar_at): the part of the spread that is noise is taken at the record's
# own length, any real spread between the strategies stays as measured. A shorter record faces a higher bar than before.
LUCK_MIN_DAYS = 20   # a shorter record is counted as tried, but is too noisy to measure the spread with
LUCK_SAME = 0.98     # daily-return correlation at which two strategies are the same try (a clone, a leverage variant)


def _expected_max(n):
    from statistics import NormalDist
    nd = NormalDist(); g = 0.5772156649
    return (1 - g) * nd.inv_cdf(1 - 1 / n) + g * nd.inv_cdf(1 - 1 / (n * math.e))


def luck_bar(stats):
    """(the best daily Sharpe ratio expected by luck among the strategies tried, how it was worked out). None if fewer
    than two strategies have records long enough."""
    import numpy as np
    long = {k: v for k, v in stats.items() if v.get("days", 0) >= LUCK_MIN_DAYS and v.get("r")}
    if len(long) < 2: return None, {"strategies_tried": len(stats)}
    W = min(len(v["r"]) for v in long.values())
    names = sorted(long); R = np.array([long[k]["r"][-W:] for k in names])
    sd = R.std(axis=1, ddof=1); keep = sd > 0
    names = [n for n, k in zip(names, keep) if k]; R = R[keep]; sr = R.mean(axis=1) / R.std(axis=1, ddof=1)
    # one try per group of strategies whose returns move together: greedy, longest-known names first
    C = np.corrcoef(R) if len(R) > 1 else np.ones((1, 1)); C = np.nan_to_num(C)
    rep = []
    for i in range(len(names)):
        if not any(C[i, j] >= LUCK_SAME for j in rep): rep.append(i)
    q2, q3 = np.percentile(sr[rep], [50, 75]); upper = float((q3 - q2) / 0.6745)
    noise = 1 / math.sqrt(W - 1); spread = max(upper, noise)
    distinct = len(rep) + (len(stats) - len(long)) + int((~keep).sum())  # short records count as tries of their own
    bar = spread * _expected_max(max(distinct, 2))
    return bar, {"strategies_tried": len(stats), "distinct_tries": distinct, "window_days": W, "spread": round(spread, 5),
                 "spread_from": "upper half" if upper >= noise else "noise floor", "upper_half_spread": round(upper, 5),
                 "noise_floor": round(noise, 5)}


def luck_bar_at(info, days):
    """The luck bar for a record of `days` days: luck_bar's spread with its noise taken at that length instead of the window's."""
    real = max(info["spread"] ** 2 - info["noise_floor"] ** 2, 0.0)
    return math.sqrt(real + 1 / max(days - 1, 1)) * _expected_max(max(info["distinct_tries"], 2))


def deflated_sharpe(stats):
    """({name: probability that its Sharpe ratio is above the best one expected by luck among all tried}, that best
    Sharpe ratio expected by luck, the number of strategies tried, how the bar was worked out)."""
    from statistics import NormalDist
    nd = NormalDist(); N = len(stats)
    if N < 2: return {}, None, N, {}
    sr0, info = luck_bar(stats)
    if sr0 is None: return {}, None, N, info
    out = {}
    for k, v in stats.items():
        sr, T = v["sr"], v["days"]
        den = 1 - v["skew"] * sr + (v["kurt"] - 1) / 4 * sr * sr
        if den <= 0 or T < 2: continue
        out[k] = round(nd.cdf((sr - luck_bar_at(info, T)) * math.sqrt(T - 1) / math.sqrt(den)), 4)
    return out, round(sr0, 5), N, info


# ---- 5. stages -----------------------------------------------------------------------------------------------------

CANDIDATE_DAYS, CANDIDATE_TRADES, CANDIDATE_TRADES_DAILY, TWIN_BAR = 30, 30, 15, 0.95
PROVEN_DAYS, PROVEN_TRADES, PROVEN_TRADES_DAILY, PROVEN_DD, LUCK_BAR = 90, 100, 40, 0.25, 0.95
# What a long record can stand in for (2026-12-29). Proven asked for "a positive result in its author's own setup", a second run that
# was never built, so nothing could reach it; and 90 days are too short to pass the luck adjustment among hundreds of tries. The
# years since the author last changed the file (long-records.json) are the better second test: new prices, two years at least.
#   - instead of the author's setup: a good long record, or a full year of forward record. Good here means up on today's coins and on
#     the 20 that were the most traded when each year began, dead ones included ("then" in the record);
#   - the luck test can be passed on the long record: a chance of at most LONG_CHANCE, on both coin lists, that the best of all of
#     them looks this good;
#   - the trades of a good long record count towards the 100.
# 90 forward days, a rising and a falling month, the worst drop and every Candidate rule stay as they are.
PROVEN_YEAR, LONG_CHANCE = 365, 0.05


def stage(r, phases=None):
    """("testing" | "candidate" | "proven_paper", [the rules not met yet, in plain words]) for one result row.
    `phases`: (rising months, falling months) the record spans. "Proven with money" is never set here."""
    lv = r.get("live") or {}; real = r.get("realism") or {}
    daily = (lv.get("timeframe") or (r.get("backtest") or {}).get("timeframe")) == "1d"
    days, trades = r.get("days_live") or 0, lv.get("trades") or 0
    ac = real.get("after_costs") or {}; mh = real.get("holding") or {}; tw = real.get("twins") or {}
    need = []
    if days < CANDIDATE_DAYS: need.append(f"{CANDIDATE_DAYS} days of forward record ({days} so far)")
    want = CANDIDATE_TRADES_DAILY if daily else CANDIDATE_TRADES
    lr = r.get("long_record") or {}; then = lr.get("then") or {}
    long_good = lr.get("verdict") == "good" and bool(then.get("minute_by_minute")) and (then.get("result") or 0) > 0
    counted = trades + (int(lr.get("trades") or 0) if long_good else 0)  # 2026-12-30: the good bots trade seldom. Only 8% of them make 30 trades in 30 days, against 70% of the losers
    if counted < want: need.append(f"{want} trades ({trades} so far)")
    if r.get("lookahead_bias") is not False: need.append("a clean lookahead check" if r.get("lookahead_bias") is None else "no lookahead bias (it failed the check)")
    if r.get("recursive_ok") is not True: need.append("a clean warm-up check" if r.get("recursive_ok") is None else "indicators that do not change with more warm-up history (it failed the check)")
    elif not r.get("warmup") and (r.get("recursive_detail") or {}).get("declared_startup") == 0 and (lv.get("timeframe") or (r.get("backtest") or {}).get("timeframe")) in ("1h", "4h", "1d"):
        # 2026-12-06: a file that declares no warm-up candles is checked as if it asked for 199. On 1m to 30m that is a day
        # or two of a record; on 1h and slower it is 8 days or more, during which its forward record ran without them.
        need.append("warm-up candles in its own file (it declares none, so on 1h and slower the start of its record ran before its indicators had settled)")
    if ac.get("profit_total_stressed") is None: need.append("a result after stressed costs (the cost model is still collecting samples)")
    elif ac["profit_total_stressed"] <= 0: need.append("to be up after stressed costs")
    if mh.get("holding_matched") is None or ac.get("profit_total_stressed") is None: need.append("a comparison with holding for the same time in market")
    elif ac["profit_total_stressed"] <= mh["holding_matched"]: need.append("to beat holding the coins for the same time in market")
    if tw.get("beat_share") is None: need.append("random-entry twins (too few trades so far)")
    elif tw["beat_share"] < TWIN_BAR: need.append(f"to beat 95% of its random-entry twins (it beats {tw['beat_share'] * 100:.0f}%)")
    if need: return "testing", need
    p_need = []
    if days < PROVEN_DAYS: p_need.append(f"{PROVEN_DAYS} days of forward record ({days} so far)")
    rising, falling = phases or (0, 0)
    if not (rising and falling): p_need.append("a record that spans at least one rising and one falling month")
    want = PROVEN_TRADES_DAILY if daily else PROVEN_TRADES
    if counted < want: p_need.append(f"{want} trades ({trades} so far)")
    dd = lv.get("max_drawdown_marked") if lv.get("max_drawdown_marked") is not None else lv.get("max_drawdown")
    if dd is None or dd >= PROVEN_DD: p_need.append("a worst drop under 25%")
    lucky = (real.get("luck") or {}).get("deflated_sharpe") is None or real["luck"]["deflated_sharpe"] < LUCK_BAR
    if lucky and not (long_good and None not in (lr.get("chance"), then.get("chance")) and max(lr["chance"], then["chance"]) <= LONG_CHANCE):
        p_need.append("to pass the luck test (a deflated Sharpe ratio of 95% or more, or at most a 5% chance in its long record)")
    if not long_good and days < PROVEN_YEAR: p_need.append("two or more years up since its author last changed the file, on today's coins and on the ones that were big at the time, or a full year of forward record")
    if p_need: return "candidate", p_need
    return "proven_paper", []


def month_phases(candles, pairs, start_ms, end_ms):
    """(rising, falling): calendar months inside the record in which the equal-weight basket rose / fell."""
    import numpy as np
    s = dt.datetime.utcfromtimestamp(start_ms / 1000); e = dt.datetime.utcfromtimestamp(end_ms / 1000)
    rising = falling = 0; m = dt.datetime(s.year, s.month, 1)
    while True:
        nxt = dt.datetime(m.year + (m.month == 12), m.month % 12 + 1, 1)
        if m >= s and nxt <= e:
            hours = np.arange(int(m.timestamp() * 1000) + 3600000, int(nxt.timestamp() * 1000) + 1, 3600000, dtype="int64")
            r = basket_hourly(candles, pairs, hours)
            if r is not None:
                tot = float(np.prod(1 + np.nan_to_num(r)) - 1)
                if tot > 0: rising += 1
                elif tot < 0: falling += 1
        if nxt > e: break
        m = nxt
    return rising, falling
