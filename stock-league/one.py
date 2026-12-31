"""One question to one set of trading rules (run.py starts this as its own process, one call a day). The rules are a file an AI model wrote.
stdin: {"file", "day", "seed", "holdings", "prices": {name: [[day, open, high, low, close, dollars traded], ...]}}
stdout, last line only: {"want": {name: share of the account}} or {"error": "..."}. What the file itself prints goes nowhere."""
import sys, os, json, resource


def main():
    q = json.load(sys.stdin); out = os.dup(1); null = os.open(os.devnull, os.O_WRONLY); os.dup2(null, 1); os.dup2(null, 2)
    gb = 1 << 30; resource.setrlimit(resource.RLIMIT_CPU, (60, 65)); resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    try:
        import numpy as np, pandas as pd, datetime as dt
        resource.setrlimit(resource.RLIMIT_AS, (3 * gb, 3 * gb))
        prices = {}
        for k, rows in q["prices"].items():
            d = pd.DataFrame(rows, columns=["day", "open", "high", "low", "close", "volume"]); d.index = pd.to_datetime(d.pop("day")); prices[k] = d.astype(float)
        np.random.seed(q["seed"]); ns = {"__name__": "rules", "__builtins__": __builtins__}
        exec(compile(open(q["file"], encoding="utf-8").read(), "rules.py", "exec"), ns)
        want = ns["decide"](prices, dict(q["holdings"]), dt.date.fromisoformat(q["day"]))
        if not isinstance(want, dict): raise TypeError(f"decide returned {type(want).__name__}, not a dict")
        r = {"want": {str(k): float(v) for k, v in want.items()}}
    except BaseException as e: r = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    os.write(out, (json.dumps(r) + "\n").encode())


main()
