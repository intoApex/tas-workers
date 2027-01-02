#!/usr/bin/env python3
"""Find GitHub repos of Freqtrade strategies the Lab doesn't have yet (2026-12-23, owner: "we need to constantly be testing
new strategies").

Looks through GitHub's search, reads each repo's files without running any of them, and counts the ones the Lab would take:
they pass lab.admit(), their class name isn't used yet and their code isn't a copy of one already here or in another repo.
Prints the repos with the most to add, and with --write makes their strategy-lab/collections/<owner>__<repo>.json.

  python3 strategy-lab/find_collections.py --taken /tmp/taken.txt --top 40
  python3 strategy-lab/find_collections.py --taken /tmp/taken.txt --write 10 --min 3

--taken: names already in the Lab, one per line. Needs `gh` signed in (search only) and codeload.github.com. A repo's zip is
read in memory, up to --max-mb, and nothing in it is unpacked to disk, imported or run.
"""
import argparse, collections, datetime as dt, glob, io, json, os, re, subprocess, sys, tempfile, threading, time, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("LAB_USER_DATA", tempfile.mkdtemp())
sys.path.insert(0, HERE)
import lab  # noqa: E402

QUERIES = ("freqtrade strategies", "freqtrade strategy", "topic:freqtrade", "topic:freqtrade-strategies", "topic:freqtrade-strategy",
           "freqtrade user_data", "freqtrade bot", "freqtrade futures", "freqtrade in:readme strategies", "IStrategy populate_indicators in:readme",
           # 2026-12-24 (daily scout): the first ten gave 3 repos with three or more new strategies, against 118 on 2026-12-23
           "populate_entry_trend in:readme", "freqtrade strategy backtest results", "freqtrade short strategy", "freqtrade scalping",
           "freqtrade 策略", "freqtrade стратегия", "estrategia freqtrade", "freqtrade strategies pushed:>2026-09-01", "topic:crypto-trading-bot freqtrade",
           # 2026-12-25 (daily scout): the list above gave one repo with three or more new strategies, a parameter sweep
           "freqtrade dca strategy", "freqtrade grid", "freqtrade trailing stop strategy", "freqtrade rsi strategy",
           "freqtrade ema crossover", "freqtrade supertrend", "freqtrade bollinger", "freqtrade ichimoku", "freqtrade binance futures strategy",
           "freqtrade estratégia", "freqtrade stratégie", "freqtrade strategie", "freqtrade 전략", "freqtrade ストラテジー",
           "custom_stoploss populate_exit_trend", "INTERFACE_VERSION = 3 strategy", "topic:algorithmic-trading freqtrade",
           # 2026-12-27 (daily scout): the lists above gave 6 repos that day, against 56 on 2026-12-26
           "freqtrade hyperliquid", "freqtrade bybit strategy", "freqtrade strategies pushed:>2026-11-15", "user_data strategies crypto bot",
           "freqtrade mean reversion", "freqtrade breakout", "freqtrade macd", "freqtrade heikin ashi", "freqtrade 量化 策略", "freqtrade backtesting results 2026",
           # 2026-12-28 (daily scout): the lists above read 1,443 repos and found 8 with anything new, 3 of them kept
           "freqtrade strategies pushed:>2026-12-15", "freqtrade okx strategy", "freqtrade kucoin", "freqtrade vwap", "freqtrade adx",
           "freqtrade stochastic", "freqtrade dry run", "freqtrade paper trading", "freqtrade llm strategy", "freqtrade ai agent strategy",
           # 2026-12-29 (daily scout): the lists above read 1,465 repos and found 10 with anything new, 4 of them kept
           "freqtrade strategies pushed:>2026-12-22", "freqtrade docker-compose strategies", "freqtrade config.json strategy", "freqtrade telegram bot strategy",
           "freqtrade keltner", "freqtrade donchian", "freqtrade momentum strategy", "freqtrade swing", "freqtrade 4h strategy", "freqtrade 1h strategy",
           # 2026-12-30 (daily scout): the lists above read 1,410 repos and found 4 with anything new, none kept
           "freqtrade strategies pushed:>2026-12-26", "freqtrade 15m strategy", "freqtrade 5m scalping strategy", "freqtrade 1d strategy",
           "freqtrade parabolic sar", "freqtrade cci", "freqtrade williams", "freqtrade mfi", "freqtrade obv", "freqtrade hull moving average",
           # 2026-12-31 (daily scout): the lists above read 1,417 repos and found 6 with anything new, 1 of them kept
           "freqtrade strategies pushed:>2026-12-29", "freqtrade strategies created:>2026-12-01", "freqtrade zero lag", "freqtrade fisher transform",
           "freqtrade squeeze momentum", "freqtrade elliott", "freqtrade wavetrend", "freqtrade tema", "freqtrade kama", "freqtrade vortex",
           "freqtrade gpt strategy", "freqtrade claude strategy", "freqtrade 交易策略", "freqtrade стратегии бэктест")
# not collections: Freqtrade itself, its UI and libraries, and lists of links
SKIP = re.compile(r"^(freqtrade/(freqtrade|frequi|technical|ftui)|ccxt/ccxt)$|awesome|best-of-|^intoApex/", re.I)
SKIP_WORDS = tuple(w for w in lab.PINNED_SKIP if w != "futures") + ("freqtrade/templates/", "freqtrade/optimize/", "freqtrade/strategy/", "/tests/")


def search(pages=3, pause=2.2):
    """{owner/repo: {stars, pushed, about}} for every query, by stars and by last update."""
    out = {}
    for q in QUERIES:
        for sort in ("stars", "updated"):
            for page in range(1, pages + 1):
                r = subprocess.run(["gh", "api", "-X", "GET", "search/repositories", "-f", "q=" + q, "-f", "sort=" + sort, "-f", "order=desc",
                                    "-f", "per_page=100", "-f", f"page={page}"], capture_output=True, text=True)
                time.sleep(pause)
                try: items = json.loads(r.stdout).get("items") or []
                except ValueError: items = []
                for i in items:
                    if not i.get("fork") and not SKIP.search(i["full_name"]):
                        out[i["full_name"]] = {"stars": i["stargazers_count"], "pushed": (i.get("pushed_at") or "")[:10], "about": (i.get("description") or "")[:120]}
                if len(items) < 100: break
    return out


def read_zip(repo, ref="HEAD", max_mb=60):
    """(commit, {path: bytes} of its .py files that mention IStrategy), or (None, why)."""
    try:
        req = urllib.request.Request(f"https://codeload.github.com/{repo}/zip/{ref}", headers={"User-Agent": "TradingAgentStack-strategy-lab/1.0"})
        with urllib.request.urlopen(req, timeout=120) as h:
            buf = io.BytesIO()
            while True:
                chunk = h.read(1 << 20)
                if not chunk: break
                buf.write(chunk)
                if buf.tell() > max_mb << 20: return None, f"over {max_mb} MB"
        z = zipfile.ZipFile(buf)
        commit = (z.comment or b"").decode("ascii", "ignore").strip()  # GitHub writes the commit into the zip's comment
        out = {}
        for i in z.infolist():
            if not i.filename.endswith(".py") or i.file_size > 2_000_000: continue
            rel = i.filename.split("/", 1)[1] if "/" in i.filename else i.filename
            if any(w in rel.lower() for w in SKIP_WORDS): continue
            raw = z.read(i)
            if b"IStrategy" in raw: out[rel] = raw
        return (commit or None), out
    except Exception as e:
        return None, repr(e)[:120]


def judge(files, names, keys):
    """Which of a repo's files the Lab would take. names, keys: what is here already; both grow as files are taken."""
    got = {"spot": [], "futures": []}; why_not = collections.Counter()
    for rel, raw in sorted(files.items()):
        why, classes = lab.admit(raw.decode("utf-8", "replace"))
        if why: why_not[why] += 1; continue
        k = lab.code_key(raw, classes)
        if k in keys: why_not["same code"] += 1; continue
        if names & set(classes): why_not["same name"] += 1; continue
        keys.add(k); names |= set(classes)
        got["futures" if lab._SHORTS.search(raw) else "spot"].append(rel)
    return got, why_not


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--taken", action="append", default=[]); ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--write", type=int, default=0, help="add the best N repos"); ap.add_argument("--min", type=int, default=3)
    ap.add_argument("--max-mb", type=int, default=60); ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--repos", help="a file of owner/repo lines to read instead of searching"); ap.add_argument("--json")
    a = ap.parse_args()
    names, keys = set(), set()
    for f in a.taken: names |= {l.strip() for l in open(f) if l.strip()}
    have = {r.lower() for r, *_ in lab.PINNED}
    known = [(r, c) for r, c, *_ in lab.load_collections()] + [(r, c) for r, c, *_ in lab.PINNED]
    have |= {r.lower() for r, _ in known}
    with ThreadPoolExecutor(8) as pool:
        for (r, c), (_, files) in zip(known, pool.map(lambda x: read_zip(x[0], x[1], 200), known)):
            if isinstance(files, dict): judge(files, names, keys)
            else: print("not read, so its files can't be told from new ones:", r, files, file=sys.stderr)
        found = {l.strip(): {} for l in open(a.repos) if l.strip()} if a.repos else search(a.pages)
        found = {r: m for r, m in found.items() if r.lower() not in have and not SKIP.search(r)}
        print(f"{len(found)} repos to read; {len(names)} names and {len(keys)} strategies known", file=sys.stderr)
        read = list(pool.map(lambda r: (r, *read_zip(r, max_mb=a.max_mb)), found))
    rows = []
    # the repo with the most stars keeps a file that several repos share
    for r, commit, files in sorted(read, key=lambda x: (-(found[x[0]].get("stars") or 0), x[0])):
        if not isinstance(files, dict) or not files or not commit: continue
        got, why_not = judge(files, names, keys)
        n = len(got["spot"]) + len(got["futures"])
        if n: rows.append({"repo": r, "commit": commit, "new": n, "spot": len(got["spot"]), "futures": len(got["futures"]),
                           "read": len(files), **found[r], "files": got, "not_taken": dict(why_not.most_common(4))})
    rows.sort(key=lambda x: (-x["new"], -(x.get("stars") or 0)))
    print(f"{len(rows)} repos with something new: {sum(x['spot'] for x in rows)} spot and {sum(x['futures'] for x in rows)} leverage strategies")
    for x in rows[: a.top]:
        print(f"{x['new']:4d} new ({x['spot']} spot, {x['futures']} leverage) of {x['read']:4d} | {x.get('stars', '?')} stars, {x.get('pushed', '?')} | {x['repo']} | {x.get('about', '')[:70]}")
    if a.json: json.dump(rows, open(a.json, "w"), indent=1)
    today = str(dt.date.today()); wrote = 0
    for x in rows:
        if wrote >= a.write or x["new"] < a.min: break
        f = os.path.join(HERE, "collections", x["repo"].replace("/", "__") + ".json")
        if os.path.exists(f): continue
        fresh = (x.get("pushed") or "") >= str(dt.date.today() - dt.timedelta(days=365))
        json.dump({"repo": x["repo"], "commit": x["commit"], "folders": [""], "extra": [], "board": "both",
                   "priority": min(9, (5 if fresh else 2) + (x.get("stars") or 0) // 50), "added": today,
                   "why": f"{x['new']} strategies the Lab didn't have ({x['spot']} spot, {x['futures']} leverage), {x.get('stars', 0)} stars, updated {x.get('pushed', '')}",
                   "found_by": "find_collections.py"}, open(f, "w"), indent=1)
        wrote += 1; print("added", os.path.basename(f))


if __name__ == "__main__":
    main()
