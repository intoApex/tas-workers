"""TAS Hyperliquid recorder (2026-12-09): Hyperliquid's own candles and order books, kept from now on.

The Strategy Lab replays its bots on Binance. Copying a bot would happen on Hyperliquid, as perps with their own prices,
fees and funding, and Hyperliquid's builder markets (HIP-3) add stock, index and commodity perps (trade.xyz) that crypto
traders already trade. Hyperliquid's API only serves its most recent candles (about 5,000 per timeframe), so a record of
these markets has to be kept as it happens. This keeps it, so the lab can replay bots on Hyperliquid later:

  - Markets: the most-traded crypto perps (CRYPTO_TOP) and the most-traded markets of the stock dex (STOCK_DEX, STOCK_TOP),
    by 24-hour volume, chosen through CCXT, the library Freqtrade uses, so the names match what Freqtrade will read.
    A market once chosen stays on the list while it is listed, so its record has no holes.
  - Candles: Freqtrade's own download (ftdl.py: `freqtrade download-data` refuses Hyperliquid, so it runs the same code with
    one flag set), every DOWNLOAD_EVERY seconds, into this service's user_data in Freqtrade's format (futures candles,
    with mark prices and funding rates), 1m to 1d, asking only for the window Hyperliquid still serves.
  - Order books: every SAMPLE_EVERY seconds, the cost of crossing each market's book for orders of several sizes, in the
    same rows as the lab's Binance samples (strategy-lab/realism.py), for a cost model on Hyperliquid.

  - CME reopens (2026-12-17): the builder markets that track CME futures still closing each day (natural gas, WTI, Brent,
    copper; silver from 2026-12-23, for the weekend under-reaction idea: PINNED) are always kept, whatever their volume,
    and around each CME reopen (18:00 New York, Sunday to Thursday) their books are sampled every REOPEN_EVERY seconds
    into reopen-books-<day>.jsonl, so the lab can price a trade at the reopen from the real book.
    First strategy idea it serves: the weekend and daily reopen of natural gas.

No keys, public endpoints only. Raw data stays on the server; /public/hl-recorder/status.json says what is kept.
Tests, no network: python3 tests/test_hl_recorder.py
"""
import datetime as dt, json, os, subprocess, sys, time, urllib.request

sys.path.insert(0, os.environ.get("HL_LAB_CODE", "/labcode"))  # strategy-lab/, read-only: realism.book_row
import realism  # noqa: E402

UD = os.environ.get("HL_DATA_DIR", "/freqtrade/user_data")
PUB = os.environ.get("HL_PUBLIC_DIR", "/public/hl-recorder")
API = "https://api.hyperliquid.xyz/info"
CRYPTO_TOP = int(os.environ.get("HL_CRYPTO_TOP", "20"))
STOCK_DEX = os.environ.get("HL_STOCK_DEX", "xyz")         # trade.xyz: nearly all HIP-3 volume in 2026
STOCK_TOP = int(os.environ.get("HL_STOCK_TOP", "15"))
TFS = ["1m", "5m", "15m", "1h", "4h", "1d"]
DOWNLOAD_EVERY = 12 * 3600   # 1-minute candles reach back about 3.5 days on Hyperliquid: twice a day leaves no holes
SAMPLE_EVERY = 900
PINNED = [c for c in os.environ.get("HL_PINNED", "xyz:NATGAS,xyz:CL,xyz:BRENTOIL,xyz:COPPER,xyz:SILVER").split(",") if c]
REOPEN_EVERY = int(os.environ.get("HL_REOPEN_EVERY", "10"))   # seconds between book samples around a CME reopen
REOPEN_BEFORE, REOPEN_AFTER = 10 * 60, 10 * 60                # the window: 10 minutes either side of the reopen
UA = {"User-Agent": "tradingagentstack.com hl recorder (+https://tradingagentstack.com/methodology/)", "Content-Type": "application/json"}


def log(*a):
    print(dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S"), *a, flush=True)


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def post(body, timeout=15):
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers=UA, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------- which markets ----------

def candidates(markets):
    """[(kind, dex, coin, symbol, quote, 24h volume)] for every listed perp, from CCXT's market list. Pure."""
    out = []
    for m in (markets or {}).values():
        info = m.get("info") or {}
        if not m.get("swap") or m.get("active") is False or info.get("isDelisted"):
            continue
        coin, dex = info.get("name"), info.get("dex")
        if not coin or not m.get("symbol"):
            continue
        try:
            vol = float(info.get("dayNtlVlm") or 0)
        except (TypeError, ValueError):
            vol = 0.0
        kind = "stock_dex" if info.get("hip3") else "crypto"
        out.append((kind, dex if info.get("hip3") else None, coin, m["symbol"], m.get("settle") or m.get("quote"), vol))
    return out


def pick(markets, prev, crypto_top=CRYPTO_TOP, dex=STOCK_DEX, dex_top=STOCK_TOP, pinned=None):
    """The markets to record: every one recorded before that is still listed, the pinned ones (PINNED), plus the most-traded
    crypto perps and the most-traded markets of `dex`, up to the two caps (pinned markets don't count toward them). Pure. Each: {"symbol", "coin", "kind", "dex", "quote"}."""
    rows = candidates(markets)
    listed = {r[3]: r for r in rows}
    keep = [p for p in (prev or []) if p.get("symbol") in listed]
    have = {p["symbol"] for p in keep}

    def add(sel, cap):
        n = sum(1 for p in keep if p["kind"] == sel[0][0] and not p.get("pinned")) if sel else 0
        for kind, d, coin, sym, quote, _ in sel:
            if n >= cap:
                break
            if sym in have:
                continue
            keep.append({"symbol": sym, "coin": coin, "kind": kind, "dex": d, "quote": quote}); have.add(sym); n += 1
    for kind, d, coin, sym, quote, _ in rows:  # pinned markets first, outside the caps
        if coin in (pinned or ()) and sym not in have:
            keep.append({"symbol": sym, "coin": coin, "kind": kind, "dex": d, "quote": quote, "pinned": True}); have.add(sym)
    add(sorted((r for r in rows if r[0] == "crypto"), key=lambda r: -r[5]), crypto_top)
    add(sorted((r for r in rows if r[0] == "stock_dex" and r[1] == dex), key=lambda r: -r[5]), dex_top)
    return keep


def config_for(pairs, quote, dexes):
    """A Freqtrade config that only names markets: futures on Hyperliquid, isolated margin (builder markets need it)."""
    return {"trading_mode": "futures", "margin_mode": "isolated", "stake_currency": quote, "stake_amount": "unlimited",
            "dry_run": True, "dry_run_wallet": 1000, "max_open_trades": 5, "dataformat_ohlcv": "feather",
            "entry_pricing": {"price_side": "same"}, "exit_pricing": {"price_side": "same"},
            "exchange": {"name": "hyperliquid", "key": "", "secret": "", "pair_whitelist": sorted(pairs),
                         **({"hip3_dexes": sorted(dexes)} if dexes else {})},
            "pairlists": [{"method": "StaticPairList"}], "bot_name": "tas-hl-recorder"}


def groups(chosen):
    """Chosen markets grouped by settlement currency (one Freqtrade config each): {quote: (pairs, dexes)}."""
    out = {}
    for p in chosen:
        pairs, dexes = out.setdefault(p.get("quote") or "USDC", ([], set()))
        pairs.append(p["symbol"])
        if p.get("dex"):
            dexes.add(p["dex"])
    return out


# ---------- candles and books ----------

def download(chosen, first=False):
    """Freqtrade's download for every group and timeframe, through ftdl.py: `freqtrade download-data` itself refuses
    Hyperliquid, whose API keeps only recent candles (found on the first run, 2026-12-09). Returns {quote: {timeframe:
    "ok" | the end of what went wrong}}."""
    out = {}
    here = os.path.dirname(os.path.abspath(__file__))
    for quote, (pairs, dexes) in groups(chosen).items():
        cfg = os.path.join(UD, f"recorder-{quote}.json")
        save_json(cfg, config_for(pairs, quote, dexes))
        res = out.setdefault(quote, {})
        for tf in TFS:
            try:
                p = subprocess.run([sys.executable, os.path.join(here, "ftdl.py"), cfg, UD, tf], capture_output=True, text=True, timeout=3600)
                last = ((p.stdout or "").strip().splitlines() or [""])[-1]
                try:
                    ans = json.loads(last)
                    res[tf] = "ok" if ans.get("ok") else str(ans.get("error"))[-300:]
                except ValueError:
                    res[tf] = ("exit %d: " % p.returncode) + ((p.stdout or "") + (p.stderr or "")).strip()[-300:]
            except subprocess.TimeoutExpired:
                res[tf] = "did not finish in an hour"
    return out


def book_of(raw, symbol, t):
    """One order-book sample row (realism.book_row) from Hyperliquid's l2Book answer, or None."""
    levels = (raw or {}).get("levels") or []
    if len(levels) != 2:
        return None
    side = lambda xs: [(float(x["px"]), float(x["sz"])) for x in xs if x.get("px") and x.get("sz")]
    return realism.book_row(symbol, side(levels[0]), side(levels[1]), t)


def _nth_sunday(year, month, n):
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def ny_offset(day):
    """New York's UTC offset in hours on a date: -4 from the second Sunday of March to the first Sunday of November, else -5.
    Pure (no time-zone database needed in the image)."""
    return -4 if _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1) else -5


def reopens(now):
    """CME's energy and metals reopen times (18:00 New York, Sunday to Thursday) from the day before to the day after `now`,
    as Unix seconds. Pure."""
    out = []
    d0 = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
    for k in (-1, 0, 1):
        d = d0 + dt.timedelta(days=k)
        if d.weekday() in (6, 0, 1, 2, 3):  # Sunday to Thursday evenings
            out.append(int(dt.datetime(d.year, d.month, d.day, 18 - ny_offset(d), tzinfo=dt.timezone.utc).timestamp()))
    return out


def in_reopen_window(now):
    """The reopen time if `now` is within REOPEN_BEFORE before or REOPEN_AFTER after one, else None. Pure."""
    for r in reopens(now):
        if r - REOPEN_BEFORE <= now <= r + REOPEN_AFTER:
            return r
    return None


def sample(chosen, now=None, prefix="books"):
    """One sample of every chosen market's book, appended to that day's file. Returns the number read."""
    now = int(now or time.time())
    day = dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%d")
    rows = []
    for p in chosen:
        try:
            row = book_of(post({"type": "l2Book", "coin": p["coin"]}), p["symbol"], now)
            if row:
                rows.append(row)
        except Exception as e:
            log("book", p["coin"], repr(e)[:120])
        time.sleep(0.2)
    if rows:
        os.makedirs(os.path.join(UD, "costs"), exist_ok=True)
        with open(os.path.join(UD, "costs", f"{prefix}-{day}.jsonl"), "a") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    return len(rows)


def last_candles(chosen):
    """{symbol: {timeframe: last candle date}} from the files on disk, for the status page."""
    import pandas as pd
    out = {}
    for p in chosen:
        name = p["symbol"].replace("/", "_").replace(":", "_")
        for tf in ("1m", "1h"):
            f = os.path.join(UD, "data", "hyperliquid", "futures", f"{name}-{tf}-futures.feather")
            try:
                d = pd.read_feather(f, columns=["date"])
                out.setdefault(p["symbol"], {})[tf] = {"first": str(d["date"].iloc[0])[:16], "last": str(d["date"].iloc[-1])[:16], "candles": len(d)}
            except Exception:
                pass
    return out


def code_mtime():
    """The newest change to this service's own code (the server pulls the repo every 10 minutes into a read-only mount)."""
    here = os.path.dirname(os.path.abspath(__file__))
    return max(os.path.getmtime(os.path.join(here, f)) for f in ("recorder.py", "ftdl.py") if os.path.exists(os.path.join(here, f)))


def main():
    import ccxt
    started_code = code_mtime()
    state = load_json(os.path.join(UD, "recorder-state.json"), {}) or {}
    last_dl, last_sample, last_pick = 0.0, 0.0, 0.0
    chosen = state.get("markets") or []
    while True:
        t = time.time()
        try:
            if t - last_pick >= 6 * 3600 or not chosen:
                ex = ccxt.hyperliquid({"enableRateLimit": True})
                chosen = pick(ex.load_markets(), chosen, pinned=PINNED)
                state["markets"] = chosen; state["picked_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
                save_json(os.path.join(UD, "recorder-state.json"), state); last_pick = t
                log("markets:", len(chosen), "|", ", ".join(p["symbol"] for p in chosen)[:300])
        except Exception as e:
            log("market list failed:", repr(e)[:200]); last_pick = t - 6 * 3600 + 900
        r = in_reopen_window(t)
        if r and chosen:  # around a CME reopen: the pinned markets' books every REOPEN_EVERY seconds, then back to normal
            pins = [p for p in chosen if p.get("coin") in PINNED]
            n = 0
            while pins and time.time() <= r + REOPEN_AFTER:
                n += sample(pins, prefix="reopen-books"); time.sleep(max(1, REOPEN_EVERY - 1))
            state["last_reopen"] = {"reopen": dt.datetime.fromtimestamp(r, dt.timezone.utc).isoformat(), "books": n,
                                    "markets": [p["coin"] for p in pins]}
            log("reopen", state["last_reopen"]); t = time.time()
        if chosen and t - last_sample >= SAMPLE_EVERY:
            last_sample = t
            state["last_sample"] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "books": sample(chosen)}
        if chosen and t - last_dl >= DOWNLOAD_EVERY:
            last_dl = t
            res = download(chosen)
            state["last_download"] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "result": res}
            log("download:", res)
        save_json(os.path.join(UD, "recorder-state.json"), state)
        try:
            save_json(os.path.join(PUB, "status.json"), {
                "as_of": dt.datetime.now(dt.timezone.utc).isoformat(),
                "about": ("Hyperliquid candles and order books kept from now on, for replaying Strategy Lab bots on Hyperliquid "
                          "later: the most-traded crypto perps and the stock dex's most-traded markets. Raw data stays on the server."),
                "stock_dex": STOCK_DEX, "markets": chosen, "picked_at": state.get("picked_at"),
                "last_sample": state.get("last_sample"), "last_download": state.get("last_download"),
                "pinned": PINNED, "last_reopen": state.get("last_reopen"),
                "candles": last_candles(chosen)})
        except Exception as e:
            log("status not written:", repr(e)[:160])
        if code_mtime() > started_code:  # deploy.sh does not restart a service whose code changed: it restarts itself
            log("new code on disk: restarting"); raise SystemExit(0)
        time.sleep(60)


if __name__ == "__main__":
    main()
