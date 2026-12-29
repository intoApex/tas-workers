#!/usr/bin/env python3
"""The 20 most traded USDT pairs on Binance in the December before each year, delisted ones included (2026-12-29): coins-by-year.json.
Reads Binance's public daily candle files (data.binance.vision), which keep the pairs that no longer trade."""
import concurrent.futures as cf, csv, io, json, re, sys, zipfile, urllib.request
sys.path.insert(0, "since"); from since import get
B = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix=data/spot/monthly/klines/"
STABLE = set("USDC BUSD TUSD USDP PAX DAI FDUSD USDS USDSB SUSD UST USTC EUR GBP AUD TRY BRL RUB UAH NGN IDRT BIDR BVND BKRW VAI PAXG AEUR EURI USD1 XUSD BFUSD USDE U RLUSD WBTC WBETH BNSOL BETH WETH XAUT".split())
syms = []; marker = ""
while True:
    x = get(B + (f"&marker={marker}" if marker else "")).decode(); p = re.findall(r"<Prefix>data/spot/monthly/klines/([^/<]+)/</Prefix>", x); syms += p
    if "<IsTruncated>true" not in x: break
    marker = re.search(r"<NextMarker>([^<]+)", x).group(1)
usdt = sorted({s[:-4] for s in syms if s.endswith("USDT") and s.isascii()}); print(len(syms), "pairs,", len(usdt), "against USDT")
lev = {b for b in usdt if re.search(r"(UP|DOWN|BULL|BEAR)$", b) and re.sub(r"(UP|DOWN|BULL|BEAR)$", "", b) in set(usdt) | {""}} - {"JUP", "SYRUP"}
def dec(j):
    c, y = j; raw = get(f"https://data.binance.vision/data/spot/monthly/klines/{c}USDT/1d/{c}USDT-1d-{y}-12.zip")
    if raw is None: return j, None
    z = zipfile.ZipFile(io.BytesIO(raw)); r = [k for k in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))) if k[0].isdigit()]
    return j, (len(r), sum(float(k[7]) for k in r))
out = {"left_out": sorted((STABLE & set(usdt)) | lev), "years": {}}
with cf.ThreadPoolExecutor(32) as pool: got = dict(pool.map(dec, [(c, y) for c in usdt if c not in STABLE | lev for y in range(2021, 2026)]))
info = {s["symbol"]: s["status"] for s in json.loads(get("https://data-api.binance.vision/api/v3/exchangeInfo"))["symbols"]}
for y in range(2021, 2026):
    top = sorted(((v[1], c, v[0]) for (c, yy), v in got.items() if yy == y and v), reverse=True)[:35]
    out["years"][y + 1] = [{"coin": c, "volume_m": round(v / 1e6), "days": n, "status": info.get(c + "USDT")} for v, c, n in top]
    print(y + 1, [(c, info.get(c + "USDT")) for _, c, _ in top[:22]])
json.dump({y: [x["coin"] for x in r[:20]] for y, r in out["years"].items()}, open("since/coins-by-year.json", "w"), indent=1)
