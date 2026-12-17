#!/usr/bin/env python3
"""The Hyperliquid recorder (hlrec/recorder.py). Run: python3 tests/test_hl_recorder.py   No network, no Freqtrade.

The rules this protects: markets are chosen by volume and never dropped while listed (so records have no holes), names are
CCXT's (what Freqtrade reads), builder-market (HIP-3) configs are futures with isolated margin, and a book sample is the
same row the lab's cost model reads."""
import importlib.util, json, os, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["HL_LAB_CODE"] = os.path.join(REPO, "strategy-lab")
spec = importlib.util.spec_from_file_location("rec", os.path.join(REPO, "hlrec", "recorder.py"))
rec = importlib.util.module_from_spec(spec); spec.loader.exec_module(rec)

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

def mkt(sym, name, vol, dex=None, active=True, settle="USDC", swap=True):
    info = {"name": name, "dayNtlVlm": str(vol)}
    if dex: info.update(hip3=True, dex=dex)
    return {"symbol": sym, "swap": swap, "active": active, "settle": settle, "quote": settle, "info": info}

markets = {m["symbol"]: m for m in [
    mkt("BTC/USDC:USDC", "BTC", 3e9), mkt("ETH/USDC:USDC", "ETH", 2e9), mkt("HYPE/USDC:USDC", "HYPE", 9e8),
    mkt("DOGE/USDC:USDC", "DOGE", 1e8), mkt("OLD/USDC:USDC", "OLD", 5e9, active=False),
    mkt("XYZ-NVDA/USDC:USDC", "xyz:NVDA", 4e8, dex="xyz"), mkt("XYZ-TSLA/USDC:USDC", "xyz:TSLA", 3e8, dex="xyz"),
    mkt("XYZ-GOLD/USDC:USDC", "xyz:GOLD", 1e8, dex="xyz"), mkt("FLX-CRCL/USDH:USDH", "flx:CRCL", 9e9, dex="flx", settle="USDH"),
    {"symbol": "PURR/USDC", "swap": False, "active": True, "info": {"name": "PURR/USDC", "dayNtlVlm": "1e12"}}]}

got = rec.pick(markets, [], crypto_top=2, dex="xyz", dex_top=2)
syms = [p["symbol"] for p in got]
check("the most-traded crypto perps and the stock dex's most-traded markets", syms == ["BTC/USDC:USDC", "ETH/USDC:USDC", "XYZ-NVDA/USDC:USDC", "XYZ-TSLA/USDC:USDC"], syms)
check("a delisted market, a spot pair and another builder dex are left out", not {"OLD/USDC:USDC", "PURR/USDC", "FLX-CRCL/USDH:USDH"} & set(syms))
check("each market keeps the coin name Hyperliquid's book endpoint wants", got[2]["coin"] == "xyz:NVDA" and got[2]["dex"] == "xyz" and got[0]["dex"] is None, got[2])
# a day later HYPE out-trades ETH and TSLA is delisted: ETH stays (no holes), TSLA goes (no longer listed), GOLD fills the slot
markets["HYPE/USDC:USDC"]["info"]["dayNtlVlm"] = "5e9"; markets["XYZ-TSLA/USDC:USDC"]["active"] = False
again = [p["symbol"] for p in rec.pick(markets, got, crypto_top=2, dex="xyz", dex_top=2)]
check("a market once recorded stays while it is listed, even when others out-trade it", "ETH/USDC:USDC" in again and "HYPE/USDC:USDC" not in again, again)
check("a delisted one is dropped and the next stock market takes its place", "XYZ-TSLA/USDC:USDC" not in again and "XYZ-GOLD/USDC:USDC" in again, again)

g = rec.groups(rec.pick(markets, [], crypto_top=2, dex="xyz", dex_top=2))
check("one Freqtrade config per settlement currency", list(g) == ["USDC"] and g["USDC"][1] == {"xyz"}, g)
c = rec.config_for(g["USDC"][0], "USDC", g["USDC"][1])
check("builder markets: futures, isolated margin, the dex named, no key", c["trading_mode"] == "futures" and c["margin_mode"] == "isolated"
      and c["exchange"]["hip3_dexes"] == ["xyz"] and c["exchange"]["key"] == "" and c["dry_run"] is True, c)
check("crypto only: no builder dex in the config", "hip3_dexes" not in rec.config_for(["BTC/USDC:USDC"], "USDC", set())["exchange"])

raw = {"coin": "xyz:NVDA", "time": 1, "levels": [[{"px": "99.9", "sz": "10", "n": 1}, {"px": "99.8", "sz": "100", "n": 2}],
                                                  [{"px": "100.1", "sz": "10", "n": 1}, {"px": "100.2", "sz": "100", "n": 3}]]}
row = rec.book_of(raw, "XYZ-NVDA/USDC:USDC", 1_796_000_000)
check("a book sample is the lab's cost row: half spread and cost per size", row["pair"] == "XYZ-NVDA/USDC:USDC" and abs(row["half_spread_bps"] - 10.0) < 1e-6
      and "100" in row["buy_bps"] and "1000" in row["buy_bps"], row)
check("a malformed answer gives no row", rec.book_of({"levels": []}, "X", 0) is None and rec.book_of(None, "X", 0) is None)
with tempfile.TemporaryDirectory() as t:
    rec.UD = t; rec.post = lambda body, timeout=15: raw; rec.time.sleep = lambda s: None
    n = rec.sample([{"coin": "xyz:NVDA", "symbol": "XYZ-NVDA/USDC:USDC"}], now=1_796_000_000)
    files = os.listdir(os.path.join(t, "costs"))
    check("samples go to the day's file the lab's cost model reads", n == 1 and files == ["books-2026-11-30.jsonl"], (n, files))
# CME reopens (2026-12-17): pinned markets are kept outside the caps, and books are sampled densely around 18:00 New York
markets["XYZ-NATGAS/USDC:USDC"] = mkt("XYZ-NATGAS/USDC:USDC", "xyz:NATGAS", 1e6, dex="xyz")
pp = rec.pick(markets, [], crypto_top=2, dex="xyz", dex_top=2, pinned=["xyz:NATGAS"])
ps = [p["symbol"] for p in pp]
check("a pinned market is kept whatever its volume, without taking a capped slot", "XYZ-NATGAS/USDC:USDC" in ps
      and sum(1 for p in pp if p["kind"] == "stock_dex" and not p.get("pinned")) == 2, ps)
check("a pinned market that isn't listed is simply absent", "xyz:NOPE" not in [p["coin"] for p in rec.pick(markets, [], pinned=["xyz:NOPE"])])
import datetime as _dt
check("New York is UTC-5 in December and UTC-4 in July", rec.ny_offset(_dt.date(2026, 12, 20)) == -5 and rec.ny_offset(_dt.date(2026, 7, 5)) == -4)
check("daylight saving starts on the second Sunday of March and ends on the first Sunday of November",
      rec.ny_offset(_dt.date(2027, 3, 13)) == -5 and rec.ny_offset(_dt.date(2027, 3, 14)) == -4
      and rec.ny_offset(_dt.date(2026, 10, 31)) == -4 and rec.ny_offset(_dt.date(2026, 11, 1)) == -5)
sun = int(_dt.datetime(2026, 12, 20, 23, 0, tzinfo=_dt.timezone.utc).timestamp())   # Sunday Dec 20, 18:00 New York
check("the Sunday reopen is at 23:00 UTC in winter", sun in rec.reopens(sun), rec.reopens(sun))
check("sampling starts 10 minutes before a reopen and stops 10 minutes after", rec.in_reopen_window(sun - 600) == sun
      and rec.in_reopen_window(sun + 600) == sun and rec.in_reopen_window(sun - 601) is None and rec.in_reopen_window(sun + 601) is None)
fri = int(_dt.datetime(2026, 12, 18, 23, 0, tzinfo=_dt.timezone.utc).timestamp())   # Friday: CME stays shut until Sunday
sat = int(_dt.datetime(2026, 12, 19, 23, 0, tzinfo=_dt.timezone.utc).timestamp())
check("no reopen on Friday or Saturday evenings", rec.in_reopen_window(fri) is None and rec.in_reopen_window(sat) is None)
jul = int(_dt.datetime(2027, 7, 4, 22, 0, tzinfo=_dt.timezone.utc).timestamp())    # a summer Sunday: 18:00 New York is 22:00 UTC
check("in summer the reopen is at 22:00 UTC", rec.in_reopen_window(jul) == jul)
with tempfile.TemporaryDirectory() as t:
    rec.UD = t; rec.post = lambda body, timeout=15: raw; rec.time.sleep = lambda s: None
    rec.sample([{"coin": "xyz:NVDA", "symbol": "XYZ-NVDA/USDC:USDC"}], now=sun, prefix="reopen-books")
    check("reopen samples go to their own file, which the lab's cost model (books-*.jsonl) doesn't read",
          os.listdir(os.path.join(t, "costs")) == ["reopen-books-2026-12-20.jsonl"])
del markets["XYZ-NATGAS/USDC:USDC"]
# ftdl.py: Freqtrade's download with Hyperliquid's "no history" flag lifted, one timeframe at a time
spec2 = importlib.util.spec_from_file_location("ftdl", os.path.join(REPO, "hlrec", "ftdl.py"))
ftdl = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(ftdl)
check("each timeframe asks only for what Hyperliquid keeps (5,000 candles)", ftdl.KEEPS_DAYS["1m"] * 1440 <= 5000 and ftdl.KEEPS_DAYS["1h"] * 24 <= 5000
      and ftdl.KEEPS_DAYS["4h"] * 6 <= 5000 and ftdl.KEEPS_DAYS["15m"] * 96 <= 5000)
class FakeEx: _ft_has = {"ohlcv_has_history": False}
seen = {}
def fake_setup(args, mode): seen["args"] = args; return {"exchange": {"pair_whitelist": ["BTC/USDC:USDC", "XYZ-NVDA/USDC:USDC"]}, "timeframes": args["timeframes"]}
def fake_download(config, ex): seen["flag"] = ex._ft_has["ohlcv_has_history"]; seen["pairs"] = config["pairs"]
try:
    import freqtrade  # noqa: F401
    have_ft = True
except ImportError:
    have_ft = False
if have_ft:
    out = ftdl.run("c.json", "/ud", "1h", setup=fake_setup, load=lambda c: FakeEx(), download=fake_download)
    check("the download runs with the history flag set, for the config's pairs, in futures", seen["flag"] is True and seen["pairs"] == ["BTC/USDC:USDC", "XYZ-NVDA/USDC:USDC"]
          and seen["args"]["trading_mode"] == "futures" and seen["args"]["days"] == 208 and out["ok"], (seen, out))
else:
    print("skip ftdl with fakes: freqtrade not installed here (it runs in the freqtrade image)")

print("\nALL OK" if ok else "\nFAILED"); sys.exit(0 if ok else 1)
