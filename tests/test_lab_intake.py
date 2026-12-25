#!/usr/bin/env python3
"""Strategies people describe, and sealed runs (2026-12-18): sealbox.py (sealing, opening, the intake service's round) and the
lab's side (quick checks, described files, sealed runs kept out of the public results until unsealed, the public registry).
Run: python3 tests/test_lab_intake.py   No Freqtrade, no network (Freqtrade's runs are stubbed). Needs the cryptography package."""
import datetime as dt, hashlib, importlib.util, json, os, re, stat, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
sb = load("sealbox", os.path.join(REPO, "strategy-lab", "sealbox.py"))
lab = load("lab", os.path.join(REPO, "strategy-lab", "lab.py"))

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIV = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
PUB = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIV2 = other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())

CODE = ("from freqtrade.strategy import IStrategy\nimport pandas as pd\n\nclass {c}(IStrategy):\n    timeframe = '5m'\n"
        "    minimal_roi = {{'0': 0.02}}\n    stoploss = -0.05\n")
def bundle(ref="S-251218-AB2C-r1", plan="sealed", board="spot", cls="Sealed3f9a2c1d", account="A-7K2P9Q", code=None):
    b = {"ref": ref, "token": hashlib.md5(ref.encode()).hexdigest(), "plan": plan, "board": board, "class": cls, "file": cls + ".py",
         "code": code if code is not None else CODE.format(c=cls)}
    if plan == "sealed": b["account"] = account
    return b

# ---- 1. sealbox: bundles, sealing, opening ----
check("a good sealed bundle has no problems", sb.problems(bundle()) == [])
check("a good public bundle has no problems", sb.problems(bundle(plan="public", cls="TASdNatgasFade")) == [])
bad = dict(bundle(), ref="S-251218-ab2c-r1", token="xyz", file="Other.py")
p = sb.problems(bad)
check("bad ref, token and file name are all named", {"ref", "token", "file must be class + .py"} <= set(p), p)
check("a sealed run needs an opaque account", "account" in sb.problems(dict(bundle(), account="someone@example.com")))
check("an account on a public run is refused", "account is for sealed runs only" in sb.problems(dict(bundle(plan="public"), account="A-7K2P9Q")))
check("the class must be in the code", "the class is not in the code" in sb.problems(bundle(code=CODE.format(c="Elsewhere"))))
check("code over the size limit is refused", "code" in sb.problems(bundle(code="x" * (sb.MAX_CODE + 1))))
box = sb.seal(PUB, bundle())
check("the sealed file carries ref and board in the clear, and no code", box["ref"] == "S-251218-AB2C-r1" and box["board"] == "spot"
      and "IStrategy" not in json.dumps(box) and "A-7K2P9Q" not in json.dumps(box))
check("it opens with the server's key", sb.open_box(PRIV, box) == bundle())
try: sb.open_box(PRIV2, box); opened = True
except Exception: opened = False
check("it does not open with another key", not opened)
for k, v in (("ref", "S-251218-ZZZZ-r1"), ("board", "futures")):
    try: sb.open_box(PRIV, dict(box, **{k: v})); opened = True
    except Exception: opened = False
    check(f"a sealed file whose {k} was changed does not open", not opened)
try: sb.seal(PUB, dict(bundle(), plan="cheap")); sealed = True
except ValueError: sealed = False
check("a bad bundle is never sealed", not sealed)
check("the fingerprint is the SHA-256 of the code's bytes", sb.fingerprint(CODE.format(c="X")) == hashlib.sha256(CODE.format(c="X").encode()).hexdigest())

with tempfile.TemporaryDirectory() as t:
    ind = os.path.join(t, "in"); os.makedirs(ind)
    out = {"spot": os.path.join(t, "spot"), "futures": os.path.join(t, "fut")}
    b1, b2 = bundle(), bundle(ref="S-251218-QQ3R-r1", plan="public", board="futures", cls="TASdFutTrend")
    for b in (b1, b2): json.dump(sb.seal(PUB, b), open(os.path.join(ind, b["ref"] + ".enc.json"), "w"))
    json.dump(sb.seal(PUB, b1), open(os.path.join(ind, "S-251218-WRNG-r1.enc.json"), "w"))  # a file whose name is not its ref
    n_open, n_fail = sb.open_all(PRIV, ind, out)
    check("the intake round opens each file into its board's folder", n_open == 2 and os.path.exists(os.path.join(out["spot"], b1["ref"] + ".json"))
          and os.path.exists(os.path.join(out["futures"], b2["ref"] + ".json")), (n_open, n_fail))
    check("a file whose name is not its ref is skipped", n_fail == 1 and not os.path.exists(os.path.join(out["spot"], "S-251218-WRNG-r1.json")))
    mode = stat.S_IMODE(os.stat(os.path.join(out["spot"], b1["ref"] + ".json")).st_mode)
    check("an opened bundle is readable by its owner only", mode == 0o600, oct(mode))
    got = json.load(open(os.path.join(out["spot"], b1["ref"] + ".json")))
    check("the opened bundle keeps the sealed file's hash", got["envelope_sha256"] == hashlib.sha256(open(os.path.join(ind, b1["ref"] + ".enc.json"), "rb").read()).hexdigest())
    check("a second round opens nothing new", sb.open_all(PRIV, ind, out)[0] == 0)
    n_open, n_fail = sb.open_all(PRIV2, ind, out)
    check("files already opened are not opened again, even with a wrong key", n_open == 0)
    json.dump(sb.seal(PUB, bundle(ref="S-251218-NEW2-r1", cls="SealedNew2")), open(os.path.join(ind, "S-251218-NEW2-r1.enc.json"), "w"))
    sb.open_all(PRIV2, ind, out)
    err = json.load(open(os.path.join(out["spot"], "S-251218-NEW2-r1.error.json")))
    check("a file that can't be opened leaves an error note with no bundle in it", err["ref"] == "S-251218-NEW2-r1" and "code" not in err and "token" not in err)
    sb.open_all(PRIV, ind, out)
    check("once it opens, the error note goes", not os.path.exists(os.path.join(out["spot"], "S-251218-NEW2-r1.error.json")))

NEVER = CODE.rstrip("\n") + """
    use_exit_signal = {on}
    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        return "time"
"""

# ---- 2. the lab: described files, sealed runs, the public split ----
def point(t, fut=False):
    lab.FUT = fut; lab.BOARD = "futures" if fut else "spot"
    lab.UD = os.path.join(t, "ud"); lab.PUB = os.path.join(t, "pub")
    lab.INTAKE = os.path.join(lab.UD, "intake"); lab.INTAKE_STATE = os.path.join(lab.UD, "intake-state.json")
    lab.CHECK_DIR = os.path.join(lab.UD, "intake-check"); lab.SEALED_PRIVATE = os.path.join(lab.UD, "sealed-results.json")
    lab.SEALED_LIST = os.path.join(t, "sealed.json"); lab.DESCRIBED = os.path.join(t, "described")
    for d in (lab.INTAKE, lab.PUB, lab.DESCRIBED, os.path.join(lab.UD, "strategies")): os.makedirs(d, exist_ok=True)

with tempfile.TemporaryDirectory() as t:
    point(t)
    ind = os.path.join(t, "in"); os.makedirs(ind)
    bs = [bundle(), bundle(ref="S-251218-BB4D-r1", cls="Sealed00aa11bb", account="A-7K2P9Q"),
          bundle(ref="S-251218-CC5E-r1", plan="public", cls="TASdNatgasFade"), bundle(ref="S-251218-DD6F-r1", board="futures", cls="SealedFut01")]
    for b in bs: json.dump(sb.seal(PUB, b), open(os.path.join(ind, b["ref"] + ".enc.json"), "w"))
    sb.open_all(PRIV, ind, {"spot": lab.INTAKE, "futures": os.path.join(t, "fut-intake")})
    check("the spot lab sees only spot bundles", sorted(lab.intake_bundles()) == ["S-251218-AB2C-r1", "S-251218-BB4D-r1", "S-251218-CC5E-r1"])

    json.dump({"_about": "x", "S-251218-AB2C-r1": {"account": "A-7K2P9Q", "board": "spot", "unseal": None},
               "S-251218-BB4D-r1": {"account": "A-7K2P9Q", "board": "spot", "unseal": "2027-01-05"},
               "S-251218-CC5E-r1": {"account": "A-7K2P9Q", "board": "spot", "unseal": None},  # a public plan: never started as sealed
               "S-251218-DD6F-r1": {"account": "A-9ZZ3KM", "board": "futures", "unseal": None}}, open(lab.SEALED_LIST, "w"))
    reg = {"files": {}}
    lab.install_sealed(reg)
    st = os.path.join(lab.UD, "strategies")
    check("sealed runs on the list start, as sealed:<file>", reg["files"] == {"Sealed3f9a2c1d.py": "sealed:Sealed3f9a2c1d.py", "Sealed00aa11bb.py": "sealed:Sealed00aa11bb.py"}, reg["files"])
    check("a public plan on the list is not started as sealed", not os.path.exists(os.path.join(st, "TASdNatgasFade.py")))
    check("the file in the lab is the code's exact bytes", hashlib.sha256(open(os.path.join(st, "Sealed3f9a2c1d.py"), "rb").read()).hexdigest() == sb.fingerprint(bs[0]["code"]))
    check("the lab keeps token, ref and account for each sealed bot", reg["sealed"]["Sealed3f9a2c1d"] == {"ref": "S-251218-AB2C-r1", "token": bs[0]["token"], "account": "A-7K2P9Q", "file": "Sealed3f9a2c1d.py"})
    reg2 = json.loads(json.dumps(reg)); lab.install_sealed(reg2)
    check("a sealed run is installed once", reg2 == reg)

    open(os.path.join(lab.DESCRIBED, "TASdNatgasFade.py"), "w").write(CODE.format(c="TASdNatgasFade"))
    open(os.path.join(lab.DESCRIBED, "TASdBad.py"), "w").write("import os\n" + CODE.format(c="TASdBad"))
    files = {}; lab.install_described(files)
    check("a described file starts as an open bot with a link to its code", files == {"TASdNatgasFade.py": "tas-workers:strategy-lab/described/TASdNatgasFade.py"}, files)
    check("a described file that fails the code read is not copied in", not os.path.exists(os.path.join(st, "TASdBad.py")))
    # 2026-12-25: a described bot whose timed exit was switched off bought five coins and never sold
    open(os.path.join(lab.DESCRIBED, "TASdNeverSells.py"), "w").write(NEVER.format(c="TASdNeverSells", on=False))
    open(os.path.join(lab.DESCRIBED, "TASdSells.py"), "w").write(NEVER.format(c="TASdSells", on=True))
    files = {}; lab.install_described(files)
    check("a described file whose exit can never fire is not started; the same file with it on is", list(files) == ["TASdSells.py"], files)

    check("only runs still sealed are hidden", lab.sealed_hidden(reg) == {"Sealed3f9a2c1d"})
    today = dt.date(2026, 12, 20)
    reg["strategies"] = {"Sealed3f9a2c1d": {"added": "2026-12-19"}, "Sealed00aa11bb": {"added": "2026-12-19"}, "Open1": {"added": "2026-11-01"}}
    reg["sha256"] = {"Sealed3f9a2c1d.py": "a" * 64, "Sealed00aa11bb.py": "b" * 64}
    results = [{"strategy": n, "source": src, "added": reg["strategies"][n]["added"], "status": "ok", "live": {"profit_total": 0.01}}
               for n, src in (("Sealed3f9a2c1d", "sealed:Sealed3f9a2c1d.py"), ("Sealed00aa11bb", "sealed:Sealed00aa11bb.py"), ("Open1", "freqtrade/freqtrade-strategies:Open1.py"))]
    lab.publish_sealed(reg, results, {"Sealed3f9a2c1d": {"daily": {"t": [1]}, "last": {}}}, today)
    rep = json.load(open(os.path.join(lab.PUB, "sealed", bs[0]["token"] + ".json")))
    check("a sealed run's report is at its private address", rep["strategy"] == "Sealed3f9a2c1d" and rep["fingerprint"] == "a" * 64 and rep["result"]["live"]["profit_total"] == 0.01 and rep["curve"])
    check("an unsealed run gets no private report", not os.path.exists(os.path.join(lab.PUB, "sealed", bs[1]["token"] + ".json")))
    regp = json.load(open(os.path.join(lab.PUB, "sealed", "registry.json")))
    runs = {r["fingerprint"]: r for r in regp["runs"]}
    check("the public registry lists every sealed run's fingerprint, start and account", set(runs) == {"a" * 64, "b" * 64}
          and runs["a" * 64] == {"fingerprint": "a" * 64, "started": "2026-12-19", "board": "spot", "account": "A-7K2P9Q", "unsealed": None})
    check("the registry names a strategy only once it is unsealed", runs["b" * 64].get("strategy") == "Sealed00aa11bb" and "strategy" not in runs["a" * 64])
    check("the registry has no token, ref or email", not re.search(r"token|S-2512|@", json.dumps(regp["runs"])))
    check("the last result of a sealed run is kept on the server for its checks", list(lab.private_sealed()) == ["Sealed3f9a2c1d"])
    pub = lab.split_sealed(reg, results)
    names = [r["strategy"] for r in pub]
    check("results.json leaves out runs still sealed", names == ["Sealed00aa11bb", "Open1"], names)
    un = pub[0]
    check("an unsealed run shows as closed source with its sealed facts", un["source"] == "closed:Sealed00aa11bb.py"
          and un["sealed"] == {"started": "2026-12-19", "unsealed": "2027-01-05", "account": "A-7K2P9Q", "account_sealed_runs": 3}, un.get("sealed"))
    check("open bots are left as they were", pub[1]["source"] == "freqtrade/freqtrade-strategies:Open1.py" and "sealed" not in pub[1])

# ---- 3. quick checks between runs ----
class FakeRealism:
    def cost_model(self, d): return {"BTC/USDT": {}}
    def fetch_ticks(self, *a): return {}
    def Candles(self, *a): return object()
    def check_fills(self, *a): return ({}, [])
    def after_costs(self, *a, **k): return {"profit_total": 0.03, "profit_total_stressed": 0.01}
    def matched_holding(self, *a): return {"holding_matched": -0.02, "holding_full": -0.05, "avg_exposure": 0.4}
    def twins(self, *a, **k): return {"twins": 1000, "beat_share": 0.81, "twin_median": 0.0, "twin_p95": 0.04, "trades_used": 30}

with tempfile.TemporaryDirectory() as t:
    point(t)
    calls = []
    def fake_bt(name, start, tf=None, market=False, end=None, keep=False, detail=None, bdir=None, timeout=None, spath=None):
        calls.append(("bt", name, start, end, spath, os.path.exists(os.path.join(spath or "", name + ".py"))))
        return {"status": "ok", "timeframe": "5m", "trades": 30, "profit_total": 0.05, "market_change": -0.04, "max_drawdown": 0.06,
                "max_drawdown_marked": 0.07, "winrate": 0.6, "_raw": {"starting_balance": 1000, "trades": []}}
    def fake_la(name, start, end=None, pairs=None, market=False, out_csv=None, spath=None):
        calls.append(("la", name, start, end, spath)); return False, {"total_signals": "40"}
    lab.backtest, lab.la_run, lab.realism, lab.lab_pairs = fake_bt, fake_la, FakeRealism(), (lambda: ["BTC/USDT", "ETH/USDT"])
    lab.check_end = lambda reg: dt.date(2026, 12, 17)
    ind = os.path.join(t, "in"); os.makedirs(ind)
    good, bad, clash = bundle(plan="public", cls="TASdNatgasFade", ref="S-251218-CC5E-r1"), bundle(ref="S-251218-EE7G-r1", cls="SealedBad01", code="import os\n" + CODE.format(c="SealedBad01")), bundle(ref="S-251218-FF8H-r1", cls="Taken01")
    open(os.path.join(lab.UD, "strategies", "Taken01.py"), "w").write(CODE.format(c="Taken01") + "# another file\n")
    for b in (good, bad, clash): json.dump(sb.seal(PUB, b), open(os.path.join(ind, b["ref"] + ".enc.json"), "w"))
    sb.open_all(PRIV, ind, {"spot": lab.INTAKE, "futures": os.path.join(t, "fi")})
    far = lab.time.time() + 10 * 86400
    done = [lab.intake_round(far) for _ in range(4)]
    check("one quick check per call, then nothing left", done == [True, True, True, False], done)
    res = json.load(open(os.path.join(lab.PUB, "intake", good["token"] + ".json")))
    never, theirs = bundle(plan="free", cls="TASdNeverSells", ref="S-251218-GG9J-r1", code=NEVER.format(c="TASdNeverSells", on=False)), bundle(ref="S-251218-HH2K-r1", plan="public", cls="SomeonesBot", code=NEVER.format(c="SomeonesBot", on=False))
    for b in (never, theirs): json.dump(sb.seal(PUB, b), open(os.path.join(ind, b["ref"] + ".enc.json"), "w"))
    sb.open_all(PRIV, ind, {"spot": lab.INTAKE, "futures": os.path.join(t, "fi")})
    while lab.intake_round(far): pass
    r1, r2 = (json.load(open(os.path.join(lab.PUB, "intake", b["token"] + ".json"))) for b in (never, theirs))
    check("a file we wrote with a dead exit gets a reason, never a result", r1["status"] == "not_admitted" and "custom_exit never runs" in r1["reason"] and "worth_usd" not in r1, r1)
    check("someone's own file still gets its result, with a note", r2["status"] == "ok" and "custom_exit never runs" in r2.get("exit_note", ""), r2)
    check("the check reads the file from its own folder, never the lab's", any(c[0] == "bt" and c[4] and c[4].startswith(lab.CHECK_DIR) and c[5] for c in calls))
    check("the backtest covers the lab's 45 days to the last day with candles", any(c[0] == "bt" and c[3] == dt.date(2026, 12, 17) and c[2] == dt.date(2026, 11, 2) for c in calls))
    check("the lookahead analysis runs on the same file", any(c[0] == "la" and c[4] and c[4].startswith(lab.CHECK_DIR) for c in calls))
    check("the check folder is removed afterwards", not os.listdir(lab.CHECK_DIR) if os.path.isdir(lab.CHECK_DIR) else True)
    check("the answer has the numbers the build session needs", res["status"] == "ok" and res["worth_usd"] == 1050.0 and res["holding_usd"] == 960.0
          and res["after_costs_usd"] == 1030.0 and res["stressed_usd"] == 1010.0 and res["holding_matched_usd"] == 980.0
          and res["twins"]["beat_share"] == 0.81 and res["lookahead"] == "clean" and res["trades"] == 30
          and res["window"] == {"from": "2026-11-02", "to": "2026-12-17", "days": 45} and res["fingerprint"] == sb.fingerprint(good["code"]), res)
    check("the answer calls itself a hint, not a record", "a hint, not a record" in res["about"])
    rb = json.load(open(os.path.join(lab.PUB, "intake", bad["token"] + ".json")))
    check("a file the code read refuses gets its reason", rb["status"] == "not_admitted" and "imports os" in rb["reason"])
    rc = json.load(open(os.path.join(lab.PUB, "intake", clash["token"] + ".json")))
    check("a class name the lab already runs is refused", rc["status"] == "name_taken")
    check("nothing from a quick check reaches the lab's strategies or results",
          not os.path.exists(os.path.join(lab.UD, "strategies", "TASdNatgasFade.py")) and not os.path.exists(os.path.join(lab.PUB, "results.json")))
    st = json.load(open(lab.INTAKE_STATE))
    check("each check is remembered with its sealed file's hash", st[good["ref"]]["status"] == "ok" and st[good["ref"]]["envelope"])
    json.dump(sb.seal(PUB, dict(good, code=good["code"] + "    # v2\n")), open(os.path.join(ind, good["ref"] + ".enc.json"), "w"))
    sb.open_all(PRIV, ind, {"spot": lab.INTAKE, "futures": os.path.join(t, "fi")})
    check("a changed sealed file is checked again", lab.intake_round(far) is True and json.load(open(os.path.join(lab.PUB, "intake", good["token"] + ".json")))["fingerprint"] != res["fingerprint"])
    check("no check starts when the next daily run is too close", lab.intake_round(lab.time.time() + 60) is False)
    # a check that keeps bringing the lab down is answered with an error after INTAKE_TRIES tries
    crash = bundle(ref="S-251218-GG9J-r1", plan="public", cls="TASdCrash")
    json.dump(sb.seal(PUB, crash), open(os.path.join(ind, crash["ref"] + ".enc.json"), "w"))
    sb.open_all(PRIV, ind, {"spot": lab.INTAKE, "futures": os.path.join(t, "fi")})
    st = json.load(open(lab.INTAKE_STATE)); st[crash["ref"]] = {"envelope": json.load(open(os.path.join(lab.INTAKE, crash["ref"] + ".json")))["envelope_sha256"], "tries": 2}
    json.dump(st, open(lab.INTAKE_STATE, "w"))
    lab.intake_round(far)
    rx = json.load(open(os.path.join(lab.PUB, "intake", crash["token"] + ".json")))
    check("after two stopped tries the answer is an error, not a third try", rx["status"] == "error" and "stopped 2 times" in rx["reason"])
    open(os.path.join(lab.INTAKE, "S-251218-HHAK-r1.error.json"), "w").write(json.dumps({"ref": "S-251218-HHAK-r1", "error": "InvalidTag: "}))
    lab.intake_round(far)
    check("files that could not be opened are listed publicly by ref only", json.load(open(os.path.join(lab.PUB, "intake", "errors.json")))["refs"] == {"S-251218-HHAK-r1": "InvalidTag: "})

# ---- 4. wiring, compose and deploy ----
src = open(os.path.join(REPO, "strategy-lab", "lab.py")).read()
run = src[src.index("def run_once():"):src.index("def code_sig(")]
check("the daily run installs described files and sealed runs", "install_described(reg[\"files\"])" in run and "install_sealed(reg)" in run)
check("the daily run splits sealed runs out before results.json is written",
      run.index("results = split_sealed(reg, results)") < run.index('save_json(os.path.join(PUB, "results.json")') and run.index("publish_sealed(") < run.index("split_sealed("))
check("trades of a sealed run are never published", "if n not in hidden: save_trades(" in run)
check("curves of a sealed run are kept apart", "if n in hidden: sealed_curves[n]" in run)
check("the code summary skips sealed files too", 'startswith(("closed:", "sealed:"))' in run)
check("sealed runs keep their checks and labelled backtests", src.count("prev.update(private_sealed())") == 2)
check("quick checks run between daily runs, before the lookahead backlog", "worked = intake_round(next_run_epoch())" in src
      and src.index("worked = intake_round(next_run_epoch())") < src.index('turns = [("gate", gate_round)]'))
import yaml
svc = yaml.safe_load(open(os.path.join(REPO, "compose.yaml")))["services"]
li = svc["lab-intake"]
check("the intake service has no network", li.get("network_mode") == "none")
check("it mounts the key read-only", "/srv/tas/data/lab-intake:/key:ro" in li["volumes"])
check("no other service mounts the key", all(not any("lab-intake" in v for v in s.get("volumes", [])) for n, s in svc.items() if n != "lab-intake"))
check("it writes only to the two labs' intake folders", sorted(v for v in li["volumes"] if not v.endswith(":ro")) ==
      ["/srv/tas/data/strategy-lab-futures/intake:/out/futures/intake", "/srv/tas/data/strategy-lab/intake:/out/spot/intake"])
dep = open(os.path.join(REPO, "deploy.sh")).read()
check("deploy.sh makes the key with a private umask and never prints it", "umask 077" in dep and "genpkey" in dep
      and not re.search(r'(cat|echo|printf)[^\n]*key\.pem', dep) and dep.index("lab-intake") < dep.index("docker compose up"))
check("only the public half is published", '-pubout -out "$PUBLIC/lab-intake/key.pub.pem.tmp"' in dep)
sl = json.load(open(os.path.join(REPO, "strategy-lab", "intake", "sealed.json")))
check("the repo's sealed list starts empty", [k for k in sl if not k.startswith("_")] == [])

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
