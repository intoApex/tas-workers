"""Freqtrade's own data download, for Hyperliquid (2026-12-09).

`freqtrade download-data` refuses Hyperliquid: the exchange keeps only its most recent candles (about 5,000 per timeframe),
so Freqtrade marks it "no history" (ohlcv_has_history False) and stops ("does not support downloading trades or ohlcv
data"). Keeping those recent candles from now on is exactly what the recorder is for. This runs Freqtrade's same download
path (the same pair names, file format, futures, funding-rate and mark candles) with that one flag set, for one timeframe,
asking only for the window Hyperliquid still serves, so each pair takes a call or two. Later runs append from the newest
candle on disk, as Freqtrade always does.

Run (in the freqtrade image): python /app/ftdl.py <config.json> <user_data dir> <timeframe>
Prints one JSON line: {"timeframe", "days", "ok", "missing" | "error"}.
"""
import json, sys

# The window Hyperliquid serves for each timeframe (5,000 candles), in whole days, rounded down.
KEEPS_DAYS = {"1m": 3, "5m": 17, "15m": 52, "1h": 208, "4h": 833, "1d": 4999}


def run(cfg, userdir, tf, *, setup=None, load=None, download=None):
    """Download one timeframe. The three keyword arguments are for tests: Freqtrade's own functions by default."""
    if setup is None:
        from freqtrade.configuration import setup_utils_configuration as setup
    if load is None:
        from freqtrade.resolvers.exchange_resolver import ExchangeResolver
        load = lambda config: ExchangeResolver.load_exchange(config, validate=False)
    if download is None:
        from freqtrade.data.history.history_utils import download_data as download
    from freqtrade.enums import RunMode
    days = KEEPS_DAYS.get(tf, 3)
    config = setup({"config": [cfg], "user_data_dir": userdir, "timeframes": [tf], "days": days,
                    "trading_mode": "futures", "dataformat_ohlcv": "feather"}, RunMode.UTIL_EXCHANGE)
    config["pairs"] = list(config["exchange"]["pair_whitelist"])
    exchange = load(config)
    exchange._ft_has["ohlcv_has_history"] = True  # the one change: Hyperliquid's recent candles are what we keep
    missing = download(config, exchange)
    return {"timeframe": tf, "days": days, "ok": True, "missing": missing or []}


if __name__ == "__main__":
    try:
        out = run(sys.argv[1], sys.argv[2], sys.argv[3])
    except Exception as e:  # noqa: BLE001 - reported to the recorder, which keeps going
        out = {"timeframe": sys.argv[3] if len(sys.argv) > 3 else None, "ok": False, "error": repr(e)[-400:]}
    print(json.dumps(out))
    sys.exit(0 if out.get("ok") else 1)
