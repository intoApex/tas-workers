#!/usr/bin/env python3
"""The runner's signal hub (runner/hub.py). Run: python3 tests/test_runner_hub.py   No Freqtrade and no network.

The rules this protects: the hub runs only strategies the lab runs today, on the lab's own frozen file (a changed file is
refused), always in dry run with no key; the collector accepts only fills for strategies it runs, keeps every fill on disk
and rebuilds the same state from it after a restart."""
import hashlib, importlib.util, json, os, sys, tempfile, threading, time, urllib.request

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
spec = importlib.util.spec_from_file_location("hub", os.path.join(REPO, "runner", "hub.py"))
hub = importlib.util.module_from_spec(spec); spec.loader.exec_module(hub)

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

base = json.load(open(os.path.join(REPO, "strategy-lab", "config.json")))
market_cfg = json.load(open(os.path.join(REPO, "strategy-lab", "market-orders.json")))
code = b"class Dip(IStrategy):\n    timeframe = '5m'\n"
sha = hashlib.sha256(code).hexdigest()
registry = {"strategies": {"Dip": {"file": "dip.py"}, "Mkt": {"file": "mkt.py", "market_orders": True}, "NoTf": {"file": "notf.py"},
                           "Gone": {"file": "gone.py"}, "Bad": {"file": "../etc/passwd"}},
            "sha256": {"dip.py": sha, "mkt.py": sha, "notf.py": sha, "gone.py": sha, "../etc/passwd": sha}}
results = {"results": [{"strategy": "Dip", "status": "ok", "live": {"timeframe": "5m"}},
                       {"strategy": "Mkt", "status": "ok", "backtest": {"orders_note": "market orders"}},
                       {"strategy": "NoTf", "status": "ok", "backtest": {"timeframe": "5m", "timeframe_note": "not set by the strategy; run on 5m"}},
                       {"strategy": "Gone", "status": "error"}]}

# plan(): only what the lab runs, as the lab ran it
p, why = hub.plan("Dip", registry, results)
check("a bot the lab runs gets a plan with its file and hash", p == {"name": "Dip", "file": "dip.py", "sha256": sha, "timeframe": None, "market": False}, p)
check("a bot the lab doesn't run today is refused", hub.plan("Gone", registry, results)[0] is None and "today" in hub.plan("Gone", registry, results)[1])
check("a bot the lab never saw is refused", hub.plan("Nope", registry, results)[0] is None)
check("a registry file name with a path in it is refused", hub.plan("Bad", registry, results)[0] is None)
check("market orders and the lab's candle size carry over", hub.plan("Mkt", registry, results)[0]["market"] and hub.plan("NoTf", registry, results)[0]["timeframe"] == "5m")

# config_for(): the lab's config, dry run, no key, our webhook
c = hub.config_for(hub.plan("Mkt", registry, results)[0], dict(base, dry_run=False, exchange=dict(base["exchange"], key="k", secret="s")), market_cfg)
check("always dry run with an empty key and secret, even if the base config said otherwise", c["dry_run"] is True and c["exchange"]["key"] == "" and c["exchange"]["secret"] == "")
check("same coins and wallet as the lab", c["exchange"]["pair_whitelist"] == base["exchange"]["pair_whitelist"] and c["dry_run_wallet"] == base["dry_run_wallet"])
check("market orders: the lab's price-side settings are merged in", c["entry_pricing"]["price_side"] == "other" and c["exit_pricing"]["price_side"] == "other" and c["entry_pricing"]["use_order_book"] is True)
check("the webhook posts both kinds of fill to the collector for this bot", c["webhook"]["url"].endswith("/event/Mkt") and c["webhook"]["entry_fill"]["pair"] == "{pair}" and c["webhook"]["exit_fill"]["profit_ratio"] == "{profit_ratio}")
check("the base config is not changed", base["dry_run"] is True and "webhook" not in base)
check("no websocket candle streams (the copies were killed for memory with them on, Dec 10 to 12)", c["exchange"]["enable_ws"] is False and "enable_ws" not in base["exchange"])
check("4 copies unless RUNNER_MAX says otherwise", hub.MAX_COPIES == int(os.environ.get("RUNNER_MAX", "4")))

# prepare(): the frozen file or nothing
with tempfile.TemporaryDirectory() as t:
    lab, ud = os.path.join(t, "lab"), os.path.join(t, "ud")
    os.makedirs(os.path.join(lab, "strategies"))
    open(os.path.join(lab, "strategies", "dip.py"), "wb").write(code)
    d = hub.prepare(hub.plan("Dip", registry, results)[0], base, market_cfg, lab=lab, ud=ud)
    check("prepare copies the file and writes the config", open(os.path.join(d, "strategies", "dip.py"), "rb").read() == code and json.load(open(os.path.join(d, "config.json")))["bot_name"] == "tas-runner-Dip")
    open(os.path.join(lab, "strategies", "dip.py"), "ab").write(b"# changed\n")
    try:
        hub.prepare(hub.plan("Dip", registry, results)[0], base, market_cfg, lab=lab, ud=ud); refused = False
    except RuntimeError as e:
        refused = "changed" in str(e)
    check("a file that changed since the lab first saw it is refused", refused)

    # Book: fills in, state out, and the same state after a restart
    book = hub.Book(ud, ["Dip"])
    entry = {"event": "entry_fill", "pair": "BTC/USDT", "trade_id": "7", "open_rate": "65000.5", "amount": "0.003", "stake_amount": "199.8", "open_date": "2026-11-14 10:00:00", "junk": "x"}
    check("an entry fill is accepted", book.add("Dip", entry) == (True, "ok"))
    check("numbers are numbers, unknown fields are dropped", book.recent["Dip"][-1]["open_rate"] == 65000.5 and "junk" not in book.recent["Dip"][-1])
    check("an open trade appears", list(book.open["Dip"]) == ["7"])
    check("a fill for a bot we don't run is refused", book.add("Other", entry)[0] is False)
    check("anything that isn't a fill is refused", book.add("Dip", {"event": "status"})[0] is False and book.add("Dip", "x")[0] is False and book.add("Dip", {"event": "entry_fill"})[0] is False)
    book.add("Dip", {"event": "exit_fill", "pair": "BTC/USDT", "trade_id": "7", "close_rate": "65500", "profit_ratio": "0.0057", "exit_reason": "roi"})
    check("an exit fill closes it", book.open["Dip"] == {} and book.total["Dip"] == 2)
    book.add("Dip", dict(entry, trade_id="8"))
    again = hub.Book(ud, ["Dip"])
    check("after a restart the state is rebuilt from the file", list(again.open["Dip"]) == ["8"] and again.total["Dip"] == 3 and again.recent["Dip"] == book.recent["Dip"])
    pub = again.public({"Dip": {"running": True}})
    check("the public file says paper money and lists the newest fill first", "Paper money" in pub["about"] and pub["strategies"]["Dip"]["recent"][0]["trade_id"] == "8" and pub["strategies"]["Dip"]["process"]["running"] is True)

    # the collector over HTTP, as Freqtrade's webhook calls it
    hits = []
    srv = hub.http.server.ThreadingHTTPServer(("127.0.0.1", 0), hub.make_handler(again, lambda: hits.append(1)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    def post(path, body):
        req = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            return urllib.request.urlopen(req, timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code
    code = post("/event/Dip", dict(entry, trade_id="9"))
    for _ in range(100):  # the handler publishes after it has answered: give its thread a moment (this test was flaky)
        if hits: break
        time.sleep(0.01)
    check("POST /event/<bot> with a fill: 200, published", code == 200 and hits == [1])
    check("unknown bot or path: 400, not published", post("/event/Other", entry) == 400 and post("/event/../x", entry) == 400 and hits == [1])
    srv.shutdown()

# the shipped list: valid names, and none of them the lab's test strategies
# offered(): the lab's stages first, then records up after stressed costs with both checks passed; strategies.json fills any room
res = {"results": [
    {"strategy": "Cand", "status": "ok", "stage": "candidate", "realism": {"after_costs": {"profit_total_stressed": 0.01}}},
    {"strategy": "Proven", "status": "ok", "stage": "proven_paper", "realism": {"after_costs": {"profit_total_stressed": 0.02}}},
    {"strategy": "UpClean", "status": "ok", "stage": "testing", "lookahead_bias": False, "recursive_ok": True, "realism": {"after_costs": {"profit_total_stressed": 0.05}}},
    {"strategy": "UpBetter", "status": "ok", "stage": "testing", "lookahead_bias": False, "recursive_ok": True, "realism": {"after_costs": {"profit_total_stressed": 0.09}}},
    {"strategy": "UpPeeks", "status": "ok", "stage": "testing", "lookahead_bias": True, "recursive_ok": True, "realism": {"after_costs": {"profit_total_stressed": 0.5}}},
    {"strategy": "UpNoWarmup", "status": "ok", "stage": "testing", "lookahead_bias": False, "recursive_ok": None, "realism": {"after_costs": {"profit_total_stressed": 0.5}}},
    {"strategy": "Down", "status": "ok", "stage": "testing", "lookahead_bias": False, "recursive_ok": True, "realism": {"after_costs": {"profit_total_stressed": -0.01}}},
    {"strategy": "Broken", "status": "error", "stage": "candidate"},
    {"strategy": "../x", "status": "ok", "stage": "candidate"}]}
check("picks: proven, then candidates, then the best clean records that are up", hub.auto_picks(res) == ["Proven", "Cand", "UpBetter", "UpClean"], hub.auto_picks(res))
check("a record that peeks, lacks a warm-up verdict, is down, broken or badly named is not copied",
      not {"UpPeeks", "UpNoWarmup", "Down", "Broken", "../x"} & set(hub.auto_picks(res)))
check("the number of copies is capped", hub.auto_picks(res, limit=2) == ["Proven", "Cand"])
names = hub.named()
check(f"runner/strategies.json is valid and names at most 5 bots of its own ({len(names)})", 0 <= len(names) <= 5, names)
check("no results: only the bots named in strategies.json", hub.offered({}) == names[:hub.MAX_COPIES])

# a copy starts at a UTC midnight; one idle too long starts over
T = int(hub.dt.datetime(2026, 12, 2, 10, 13, tzinfo=hub.dt.timezone.utc).timestamp())
check("the next midnight", hub.iso(hub.next_midnight(T)) == "2026-12-03T00:00:00+00:00", hub.iso(hub.next_midnight(T)))
with tempfile.TemporaryDirectory() as t:
    d = os.path.join(t, "Dip"); os.makedirs(d)
    check("a new copy waits for the next midnight", hub.copy_state(d, T) == ("wait", hub.next_midnight(T)))
    hub.save_json(os.path.join(d, "started.json"), {"started": "2026-12-01T00:00:00+00:00"})
    hub.touch(os.path.join(d, "heartbeat")); os.utime(os.path.join(d, "heartbeat"), (T - 600, T - 600))
    check("a started copy with a fresh heartbeat resumes its record", hub.copy_state(d, T) == ("run", "2026-12-01T00:00:00+00:00"))
    os.utime(os.path.join(d, "heartbeat"), (T - 3 * 3600, T - 3 * 3600))
    kind, when = hub.copy_state(d, T)
    kept = [x for x in os.listdir(t) if x.startswith("Dip-until-")]
    check("one idle for hours starts over at the next midnight; its old record is kept aside",
          kind == "wait" and when == hub.next_midnight(T) and len(kept) == 1 and not os.path.exists(os.path.join(d, "started.json")), (kind, kept))

# Why a copy stopped (2026-12-10): the exit code in words and its last error lines, with no folder paths
with tempfile.TemporaryDirectory() as t:
    d = os.path.join(t, "Dip")
    os.makedirs(d)
    with open(os.path.join(d, "freqtrade.log"), "w") as fh:
        fh.write("2026-12-10 09:00:00 - freqtrade - INFO - Bot heartbeat\n" * 50)
        fh.write(f"2026-12-10 09:01:00 - freqtrade.exchange - ERROR - fetch_ohlcv failed for {d}/data\n")
        fh.write("2026-12-10 09:02:00 - freqtrade - INFO - still fine\n")
        fh.write("2026-12-10 09:03:00 - freqtrade - CRITICAL - Fatal exception!\n")
    n = hub.exit_note(d, -9, "2026-12-10T09:04:00+00:00")
    check("an exit is noted with its code in words", n["code"] == -9 and "memory" in n["meaning"] and n["at"] == "2026-12-10T09:04:00+00:00", n)
    check("only error lines, the last ones, and no folder paths", len(n["log"]) == 2 and "CRITICAL" in n["log"][-1] and "<copy>/data" in n["log"][0]
          and d not in " ".join(n["log"]) and not any("INFO" in x for x in n["log"]), n["log"])
    check("no log yet: the code alone", hub.exit_note(os.path.join(t, "none"), 1)["log"] == [] and hub.exit_note(os.path.join(t, "none"), 1)["meaning"] == "exited with an error")

# 2026-12-12 night: memory readouts in status.json, from a fake /proc and cgroup folder
with tempfile.TemporaryDirectory() as t:
    proc, cg = os.path.join(t, "proc"), os.path.join(t, "cg")
    for pid, kb in (("100", 409600), ("101", 51200)):
        os.makedirs(os.path.join(proc, pid, "task", pid))
        open(os.path.join(proc, pid, "status"), "w").write(f"Name:\tfreqtrade\nVmRSS:\t   {kb} kB\n")
        open(os.path.join(proc, pid, "task", pid, "children"), "w").write("101 " if pid == "100" else "")
    check("a copy's memory counts the process and its children", hub.proc_rss_mb(100, proc) == 450, hub.proc_rss_mb(100, proc))
    check("a copy that is gone reads as None", hub.proc_rss_mb(999, proc) is None)
    os.makedirs(cg)
    for name, v in (("memory.current", str(1700 * 1048576)), ("memory.max", str(2400 * 1048576)), ("memory.peak", str(2399 * 1048576)),
                    ("memory.events", "low 0\nhigh 0\nmax 12\noom 3\noom_kill 3\n")):
        open(os.path.join(cg, name), "w").write(v + "\n")
    m = hub.container_memory(cg)
    check("the container's use, cap, peak and out-of-memory kills", m == {"used_mb": 1700, "limit_mb": 2400, "peak_mb": 2399, "oom_kills": 3}, m)
    open(os.path.join(cg, "memory.max"), "w").write("max\n")
    check("no cap set: limit left out", "limit_mb" not in hub.container_memory(cg))
    check("no cgroup files: empty, no error", hub.container_memory(os.path.join(t, "none")) == {})

# Hyperliquid copies (engine fix 2, 2026-12-20): every bot at a stage gets a second copy on Hyperliquid
res_hl = {"results": [
    {"strategy": "Cand", "status": "ok", "stage": "candidate", "realism": {"after_costs": {"profit_total_stressed": 0.05}}},
    {"strategy": "Proven", "status": "ok", "stage": "proven_paper", "realism": {"after_costs": {"profit_total_stressed": 0.01}}},
    {"strategy": "Testing", "status": "ok", "stage": "testing", "realism": {"after_costs": {"profit_total_stressed": 0.5}}},
    {"strategy": "Dip", "status": "ok", "stage": "candidate", "live": {"timeframe": "5m"}}]}
check("Hyperliquid copies go to bots at a stage only, proven first", hub.hl_picks(res_hl, limit=5) == ["Proven", "Cand", "Dip"], hub.hl_picks(res_hl, limit=5))
check("and are capped by RUNNER_HL_MAX", len(hub.hl_picks(res_hl)) == min(3, hub.HL_MAX))
check("every copy: the Binance ones, then <bot>__hl", hub.offered_all(res_hl)[-len(hub.hl_picks(res_hl)):] == [n + "__hl" for n in hub.hl_picks(res_hl)])
ph, _ = hub.plan("Dip__hl", registry, results)
check("a Hyperliquid copy runs the bot's own class from its own frozen file", ph["name"] == "Dip__hl" and ph["cls"] == "Dip" and ph["file"] == "dip.py" and ph["sha256"] == sha and ph["venue"] == "hyperliquid")
ch = hub.config_for(ph, base, market_cfg)
check("on Hyperliquid: the same 20 coins as USDC perpetuals, isolated, dry run, no key",
      ch["exchange"]["name"] == "hyperliquid" and ch["exchange"]["pair_whitelist"] == [p.split("/")[0] + "/USDC:USDC" for p in base["exchange"]["pair_whitelist"]]
      and ch["stake_currency"] == "USDC" and ch["trading_mode"] == "futures" and ch["margin_mode"] == "isolated"
      and ch["dry_run"] is True and ch["exchange"]["key"] == "" and ch["exchange"]["secret"] == "")
check("the same $1,000 wallet, 5 open trades and order rules as the lab", ch["dry_run_wallet"] == base["dry_run_wallet"] and ch["max_open_trades"] == base["max_open_trades"]
      and ch["entry_pricing"] == base["entry_pricing"] and ch["exchange"]["enable_ws"] is False)
check("its fills go to the collector under its own name", ch["webhook"]["url"].endswith("/event/Dip__hl") and ch["bot_name"] == "tas-runner-Dip__hl")
check("the Binance config is untouched", base["exchange"]["name"] == "binance" and base["stake_currency"] == "USDT")
check("a file that writes USDT pairs can't run on Hyperliquid", "USDT" in (hub.hl_refusal("class A:\n    def f(self):\n        return 'BTC/USDT'\n") or ""))
check("an old setting name can't run on Hyperliquid, and the reason names it", "sell_profit_only" in (hub.hl_refusal("class A:\n    sell_profit_only = True\n") or "") and "use_sell_signal" in (hub.hl_refusal("class A:\n    use_sell_signal: bool = True\n") or ""))
check("the new names are fine", hub.hl_refusal("class A:\n    exit_profit_only = True\n    use_exit_signal = True\n") is None)
check("a stopped copy starts again within ten minutes", hub.next_try(1, 1, 1000.0) == 1060.0 and hub.next_try(0, 40, 1000.0) == 1600.0)
check("one that never gets going is tried once a day", hub.next_try(hub.QUICK_EXITS_MAX, 6, 1000.0) == 87400.0)
check("USDT in a docstring is fine", hub.hl_refusal('"""Trades Binance USDT pairs in the lab."""\nclass A:\n    """USDT"""\n    x = 1\n') is None)
check("a file that needs more history than Hyperliquid serves can't run there", "history" in (hub.hl_refusal("class A:\n    startup_candle_count = 6000\n") or ""))
check("a file built from the stake currency is fine", hub.hl_refusal("class A:\n    startup_candle_count = 400\n    def f(self):\n        s = self.config['stake_currency']\n        return f'BTC/{s}'\n") is None)
with tempfile.TemporaryDirectory() as t:
    lab, ud = os.path.join(t, "lab"), os.path.join(t, "ud")
    os.makedirs(os.path.join(lab, "strategies"))
    open(os.path.join(lab, "strategies", "dip.py"), "wb").write(b"class Dip(IStrategy):\n    timeframe = '5m'\n")
    d = hub.prepare(ph, base, market_cfg, lab=lab, ud=ud)
    check("a Hyperliquid copy has its own folder", d.endswith("Dip__hl") and json.load(open(os.path.join(d, "config.json")))["exchange"]["name"] == "hyperliquid")
    bad = b"class Dip(IStrategy):\n    timeframe = '5m'\n    def informative_pairs(self):\n        return [('BTC/USDT', '5m')]\n"
    open(os.path.join(lab, "strategies", "dip.py"), "wb").write(bad)
    try:
        hub.prepare(dict(ph, sha256=hashlib.sha256(bad).hexdigest()), base, market_cfg, lab=lab, ud=ud); r = False
    except RuntimeError as e:
        r = "not on Hyperliquid" in str(e)
    check("prepare refuses it with the reason, for status.json", r)
src_hub = open(os.path.join(REPO, "runner", "hub.py")).read()
check("the process runs the bot's class, not the copy's name", '"--strategy", classes[n]' in src_hub)
check("a restart compares every copy, both venues", "want = offered_all(" in src_hub and "names = offered_all(results)" in src_hub)

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
