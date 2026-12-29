#!/usr/bin/env python3
"""Public Binance candles for research (2026-12-30): 5-minute candles of the coins of since/ in the years they are used, daily candles
of every USDT pair (delisted ones too) since 2020, and the funding rates of every USDT perpetual since 2020. From data.binance.vision."""
import concurrent.futures as cf, io, json, os, re, sys, time, urllib.request, urllib.error, zipfile
import numpy as np, pandas as pd
S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?"; V = "https://data.binance.vision/"
def get(u):
    for i in range(5):
        try: return urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "tas-workers"}), timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            time.sleep(2 + 3 * i)
        except Exception: time.sleep(2 + 3 * i)
    raise SystemExit("no answer: " + u)
def ls(prefix, delim="/"):
    out, marker = [], ""
    while True:
        x = get(f"{S3}delimiter={delim}&prefix={prefix}" + (f"&marker={marker}" if marker else "")).decode()
        out += re.findall(r"<Prefix>([^<]+)</Prefix>", x)[1:] if delim else re.findall(r"<Key>([^<]+\.zip)</Key>", x)
        if "<IsTruncated>true" not in x: return out
        m = re.search(r"<NextMarker>([^<]+)", x); marker = m.group(1) if m else re.findall(r"<Key>([^<]+)</Key>", x)[-1]
def table(raw, cols):
    z = zipfile.ZipFile(io.BytesIO(raw)); d = pd.read_csv(z.open(z.namelist()[0]), header=None, low_memory=False)
    if not str(d.iloc[0, 0]).isdigit(): d = d.iloc[1:]
    d = d.iloc[:, cols].astype("float64"); t = d.iloc[:, 0].to_numpy(); t = np.where(t > 1e14, t // 1000, t).astype("int64")  # microseconds since 2025
    return t, d.iloc[:, 1:].to_numpy("float32")
pool = cf.ThreadPoolExecutor(48); os.makedirs("out/m5", exist_ok=True); what = sys.argv[1]
if what == "m5":
    by = {int(y): c for y, c in json.load(open("since/coins-by-year.json")).items()}
    lab = "BTC ETH SOL BNB XRP DOGE ADA AVAX LINK LTC DOT TRX BCH NEAR UNI ATOM ETC FIL APT ARB".split()
    mine = sorted(set(lab) | {c for v in by.values() for c in v}); n, i = int(sys.argv[2]), int(sys.argv[3])
    for c in mine[i::n]:
        ys = sorted(y for y in range(2022, 2027) if c in lab or c in by[y]); mos = sorted({f"{y}-{m:02d}" for y in ys for m in range(1, 13)} | {f"{y - 1}-{m}" for y in ys for m in ("10", "11", "12")})
        mos = [m for m in mos if m <= "2026-11"]
        got = [table(r, [0, 1, 2, 3, 4, 7]) for r in pool.map(lambda m: get(f"{V}data/spot/monthly/klines/{c}USDT/5m/{c}USDT-5m-{m}.zip"), mos) if r]
        if not got: print("nothing for", c); continue
        t = np.concatenate([g[0] for g in got]); x = np.concatenate([g[1] for g in got]); o = np.argsort(t); np.savez_compressed(f"out/m5/{c}.npz", t=(t[o] // 60000).astype("int32"), x=x[o]); print(c, len(t), flush=True)
elif what == "perp":  # the futures' own daily candles, every USDT perpetual, delisted ones too
    def one(p):
        s = p.rstrip("/").split("/")[-1]; keys = [k for k in ls(p + "1d/", "") if re.search(r"-(202\d-\d\d)\.zip$", k)]
        return s, [table(r, [0, 1, 2, 3, 4, 7]) for r in (get(V + k) for k in keys) if r]
    ps = [p for p in ls("data/futures/um/monthly/klines/") if p.rstrip("/").endswith("USDT") and p.isascii()]; print(len(ps), "perpetuals", flush=True); res = {}
    for s, got in pool.map(one, ps):
        if got: t = np.concatenate([g[0] for g in got]); x = np.concatenate([g[1] for g in got]); o = np.argsort(t); res[s + "_t"] = t[o]; res[s + "_x"] = x[o]
    np.savez_compressed("out/perp.npz", **res); print(len(res) // 2, "saved", flush=True)
else:
    def one(p, kind):
        s = p.rstrip("/").split("/")[-1]; keys = [k for k in ls(p + ("1d/" if kind == "d1" else ""), "") if re.search(r"-(202\d-\d\d)\.zip$", k)]
        got = [table(r, [0, 1, 2, 3, 4, 7] if kind == "d1" else [0, 2]) for r in (get(V + k) for k in keys) if r]
        return s, got
    for kind, pre in (("d1", "data/spot/monthly/klines/"), ("funding", "data/futures/um/monthly/fundingRate/")):
        ps = [p for p in ls(pre) if p.rstrip("/").endswith("USDT") and p.isascii()]; print(kind, len(ps), "pairs", flush=True); res = {}
        for s, got in pool.map(lambda p: one(p, kind), ps):
            if got: t = np.concatenate([g[0] for g in got]); x = np.concatenate([g[1] for g in got]); o = np.argsort(t); res[s + "_t"] = t[o]; res[s + "_x"] = x[o]
        np.savez_compressed(f"out/{kind}.npz", **res); print(kind, len(res) // 2, "saved", flush=True)
