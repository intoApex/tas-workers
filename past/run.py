#!/usr/bin/env python3
"""Runs the history jobs side by side until each is done, then once a week for what is new (moves.py, funding.py, settled.py, options.py, leads.py). Where they are: /public/past/status.json.
Restarts itself on new code and goes on where it stopped."""
import concurrent.futures as cf, datetime as dt, json, os, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import funding, leads, moves, options, settled
PUB = os.environ.get("PAST_PUBLIC", "/public/past"); S = {}
code = lambda: max(os.path.getmtime(os.path.join(HERE, f)) for f in os.listdir(HERE) if f.endswith(".py"))
START = code(); stop = lambda: code() > START
now = lambda: dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def status(job, line):
    S[job] = {"at": now(), "is": line}; print(now(), line, flush=True); os.makedirs(PUB, exist_ok=True)
    with open(os.path.join(PUB, f"status.json.{job}.tmp".replace(" ", "-")), "w") as f: json.dump(S, f)
    os.replace(f.name, os.path.join(PUB, "status.json"))


def labs_are_running():
    """From 02:00 to 06:30 UTC the two Strategy Labs replay their bots and need the memory and the cores: no new month is started then."""
    while (2, 0) <= dt.datetime.now(dt.timezone.utc).timetuple()[3:5] < (6, 30) and not stop(): time.sleep(60)


def job(name, f):
    while not stop():
        try: f(lambda line: status(name, line)); wait = 6 * 3600
        except Exception as e: traceback.print_exc(); status(name, f"stopped: {e!r}"[:300]); wait = 1800
        t = time.time()
        while time.time() - t < wait and not stop(): time.sleep(20)


if __name__ == "__main__":
    jobs = {"moves": lambda s: moves.run(s, stop, wait=labs_are_running), **{"funding " + g[0]: (lambda s, g=g: [funding.run(n, s, stop) for n in g]) for g in funding.ONE_AFTER_THE_OTHER},
            **{"settled " + v: (lambda s, v=v: settled.run(v, s, stop)) for v in settled.VENUES}, "options": lambda s: options.run(s, stop), "leads": lambda s: leads.run(s, stop)}
    with cf.ThreadPoolExecutor(len(jobs)) as pool: list(pool.map(lambda k: job(k, jobs[k]), jobs))
    print("new code on disk: restarting", flush=True)
