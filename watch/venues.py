"""How each exchange is read: one request (two at Binance and OKX) gives the best bid and ask, the funding rate and the day's trading of every
future in dollars. Public, documented endpoints only, no keys. Every reader returns {coin: [bid, ask, funding a day, dollars traded a day]},
prices per single coin, so that 1000PEPE at Binance, kPEPE at Hyperliquid and PEPE at OKX can be compared. Stocks, metals and energy are in there
too: at Binance and the others as futures like any coin, at Hyperliquid on trade.xyz, the market where they trade there."""
import json, re, urllib.request

UA = {"User-Agent": "TradingAgentStack-workers/1.0 (+https://tradingagentstack.com/about/; public data)", "Accept": "application/json"}
FAPI, SPOT, BYBIT, OKX = "https://fapi.binance.com/fapi/v1/", "https://data-api.binance.vision/api/v3/", "https://api.bybit.com/v5/", "https://www.okx.com/api/v5/"
HL, BITGET, GATE = "https://api.hyperliquid.xyz/info", "https://api.bitget.com/api/v2/mix/market/", "https://api.gateio.ws/api/v4/futures/usdt/"
MULT = re.compile(r"^(1000000|100000|10000|1000|1M)(?=[A-Z])")
NEVER = 4133404800000        # the end date Binance gives a perpetual that has none


def get(url, body=None, timeout=20, text=False):
    h = {**UA, **({"Content-Type": "application/json"} if body is not None else {})}
    with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=h), timeout=timeout) as r:
        raw = r.read()
    return raw.decode("utf-8", "replace") if text else json.loads(raw)


def coin_of(base, kilo=False):
    """('PEPE', 1000.0) for 1000PEPE, 1MBABYDOGE is a million, and at Hyperliquid (kilo) kPEPE is a thousand."""
    if kilo and re.match(r"^k[A-Z]", base): return base[1:], 1000.0
    m = MULT.match(base)
    return (base[m.end():], 1e6 if m.group(1) == "1M" else float(m.group(1))) if m else (base, 1.0)


def num(x):
    try: v = float(x)
    except (TypeError, ValueError): return None
    return v if v == v else None


def row(out, base, bid, ask, fund_day, vol, kilo=False):
    bid, ask = num(bid), num(ask)
    if not bid or not ask or bid <= 0 or ask < bid * 0.999: return         # nobody on one side, or a broken line
    c, m = coin_of(base, kilo)
    if m == 1: out[c] = [bid, ask, fund_day, vol]
    else: out.setdefault("\0", {})[base] = (c, [bid / m, ask / m, fund_day, vol])


def table(out):
    """1000CAT is a cat coin and CAT is Caterpillar: where an exchange has both, the thousand keeps its own name."""
    for base, (c, r) in out.pop("\0", {}).items(): out[base if c in out else c] = r
    return out


def binance(slow):
    """slow: what is asked for once an hour (which futures there are, how often they pay funding, a day's trading)."""
    rate = {r["symbol"]: num(r.get("lastFundingRate")) for r in get(FAPI + "premiumIndex")}; out = {}
    for r in get(FAPI + "ticker/bookTicker"):
        s = r["symbol"]
        if s in slow["live"]:
            f = rate.get(s); row(out, s[:-4], r["bidPrice"], r["askPrice"], None if f is None else f * 24 / slow["hours"].get(s, 8), slow["vol"].get(s))
    return table(out)


def binance_slow():
    info = get(FAPI + "exchangeInfo")["symbols"]; perp = [s for s in info if s.get("contractType") in ("PERPETUAL", "TRADIFI_PERPETUAL") and s.get("quoteAsset") == "USDT" and s["symbol"].isascii()]    # the second kind: stocks, funds, metals, energy
    return {"live": {s["symbol"] for s in perp if s.get("status") == "TRADING"}, "hours": {r["symbol"]: num(r.get("fundingIntervalHours")) or 8 for r in get(FAPI + "fundingInfo")},
            "vol": {r["symbol"]: num(r.get("quoteVolume")) for r in get(FAPI + "ticker/24hr")},
            "ends": {coin_of(s["symbol"][:-4])[0]: int(s["deliveryDate"]) for s in perp if 0 < int(s.get("deliveryDate") or 0) < NEVER},
            "since": {coin_of(s["symbol"][:-4])[0]: int(s.get("onboardDate") or 0) for s in perp}}


def bybit(slow):
    out = {}
    for r in get(BYBIT + "market/tickers?category=linear")["result"]["list"]:
        s = r["symbol"]
        if s.endswith("USDT") and "-" not in s:
            f = num(r.get("fundingRate")); row(out, s[:-4], r.get("bid1Price"), r.get("ask1Price"), None if f is None else f * 24 / (num(r.get("fundingIntervalHour")) or slow["hours"].get(s, 8)), num(r.get("turnover24h")))
    return table(out)


def bybit_slow():
    rows, cur = [], ""
    for _ in range(6):
        d = get(BYBIT + "market/instruments-info?category=linear&limit=1000" + (f"&cursor={cur}" if cur else ""))["result"]; rows += d["list"]; cur = d.get("nextPageCursor") or ""
        if not cur: break
    perp = [r for r in rows if r.get("contractType") == "LinearPerpetual" and r["symbol"].endswith("USDT")]
    return {"hours": {r["symbol"]: (num(r.get("fundingInterval")) or 480) / 60 for r in perp}, "ends": {coin_of(r["symbol"][:-4])[0]: int(r["deliveryTime"]) for r in perp if int(r.get("deliveryTime") or 0) > 0},
            "since": {coin_of(r["symbol"][:-4])[0]: int(r.get("launchTime") or 0) for r in perp}}


def okx(slow):
    rate = {}
    for r in get(OKX + "public/funding-rate?instId=ANY")["data"]:
        f, a, b = num(r.get("fundingRate")), num(r.get("fundingTime")), num(r.get("nextFundingTime"))
        if f is not None: h = (b - a) / 3.6e6 if a and b and b > a else 8; rate[r["instId"]] = f * 24 / (h if 0.5 <= h <= 24 else 8)
    out = {}
    for r in get(OKX + "market/tickers?instType=SWAP")["data"]:
        s = r["instId"]
        if s.endswith("-USDT-SWAP"): v, p = num(r.get("volCcy24h")), num(r.get("last")); row(out, s[:-10], r.get("bidPx"), r.get("askPx"), rate.get(s), v * p if v and p else None)
    return table(out)


XYZ_NAMES = {"GOLD": "XAU", "SILVER": "XAG", "PLATINUM": "XPT", "PALLADIUM": "XPD", "BRENTOIL": "BZ"}      # what the other exchanges call them


def hyperliquid(slow, dex=None):
    meta, ctx = get(HL, {"type": "metaAndAssetCtxs", **({"dex": dex} if dex else {})}); out = {}
    for u, c in zip(meta["universe"], ctx):
        p = c.get("impactPxs")                       # what a $6,000 order gets ($20,000 for Bitcoin and Ether), better than the first line of the book
        if u.get("isDelisted") or not p: continue
        n = u["name"].split(":")[-1]; f = num(c.get("funding")); row(out, XYZ_NAMES.get(n, n) if dex else n, p[0], p[1], None if f is None else f * 24, num(c.get("dayNtlVlm")), kilo=not dex)
    return table(out)


def tradexyz(slow): return hyperliquid(slow, "xyz")


def bitget(slow):
    out = {}
    for r in get(BITGET + "tickers?productType=USDT-FUTURES")["data"]:
        s = r["symbol"]
        if s.endswith("USDT"): f = num(r.get("fundingRate")); row(out, s[:-4], r.get("bidPr"), r.get("askPr"), None if f is None else f * 24 / slow["hours"].get(s, 8), num(r.get("quoteVolume")) or num(r.get("usdtVolume")))
    return table(out)


def bitget_slow():
    rows = [r for r in get(BITGET + "contracts?productType=USDT-FUTURES")["data"] if r["symbol"].endswith("USDT")]
    return {"hours": {r["symbol"]: num(r.get("fundInterval")) or 8 for r in rows}, "ends": {coin_of(r["symbol"][:-4])[0]: int(r["offTime"]) for r in rows if str(r.get("offTime") or "-1").isdigit() and int(r["offTime"]) > 0},
            "since": {coin_of(r["symbol"][:-4])[0]: int(r["launchTime"]) for r in rows if str(r.get("launchTime") or "").isdigit()}}


def gate(slow):
    out = {}
    for r in get(GATE + "tickers"):
        s = r["contract"]
        if s.endswith("_USDT"): f = num(r.get("funding_rate")); row(out, s[:-5], r.get("highest_bid"), r.get("lowest_ask"), None if f is None else f * 24 / slow["hours"].get(s, 8), num(r.get("volume_24h_quote")) or num(r.get("volume_24h_settle")))
    return table(out)


def gate_slow():
    rows = [r for r in get(GATE + "contracts") if r["name"].endswith("_USDT")]
    return {"hours": {r["name"]: (num(r.get("funding_interval")) or 28800) / 3600 for r in rows}, "ends": {coin_of(r["name"][:-5])[0]: 1 for r in rows if r.get("in_delisting")},
            "since": {coin_of(r["name"][:-5])[0]: int((num(r.get("launch_time")) or num(r.get("create_time")) or 0) * 1000) for r in rows}}


def binance_spot(slow):
    out = {}
    for r in get(SPOT + "ticker/bookTicker"):
        if r["symbol"].endswith("USDT"): row(out, r["symbol"][:-4], r["bidPrice"], r["askPrice"], None, None)
    return table(out)


FUTURES = {"binance": (binance, binance_slow), "bybit": (bybit, bybit_slow), "okx": (okx, None), "hyperliquid": (hyperliquid, None), "trade.xyz": (tradexyz, None), "bitget": (bitget, bitget_slow), "gate": (gate, gate_slow)}
SPOTS = {"binance-spot": (binance_spot, None)}
EMPTY = {"live": set(), "hours": {}, "vol": {}, "ends": {}, "since": {}}
