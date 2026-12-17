#!/usr/bin/env python3
"""Closed-source files in the Strategy Lab (2026-12-13: the $20 paid run takes closed code). A file in the private intake
folder is installed like a baseline, never replaced once there, registered as "closed:<file>", and gets no code summary.
Run: python3 tests/test_lab_private.py   No Freqtrade, no network."""
import importlib.util, os, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
spec = importlib.util.spec_from_file_location("lab", os.path.join(REPO, "strategy-lab", "lab.py"))
lab = importlib.util.module_from_spec(spec); spec.loader.exec_module(lab)

ok = True
def check(name, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and bool(cond)

with tempfile.TemporaryDirectory() as t:
    lab.UD = os.path.join(t, "ud"); lab.PRIVATE = os.path.join(t, "ud", "private")
    os.makedirs(lab.PRIVATE)
    open(os.path.join(lab.PRIVATE, "SecretSauce.py"), "w").write("class SecretSauce: pass\n")
    open(os.path.join(lab.PRIVATE, "notes.txt"), "w").write("not a strategy\n")
    files = {}
    lab.install_private(files)
    dest = os.path.join(lab.UD, "strategies", "SecretSauce.py")
    check("a private file is installed into the lab's strategies", os.path.exists(dest))
    check("its source is closed:<file>, with no repo or link", files == {"SecretSauce.py": "closed:SecretSauce.py"}, files)
    open(os.path.join(lab.PRIVATE, "SecretSauce.py"), "w").write("class SecretSauce: changed = 1\n")
    files2 = {}
    lab.install_private(files2)
    check("a file already in the lab is never replaced", open(dest).read() == "class SecretSauce: pass\n" and files2 == {})
    check("the private folder sits inside the lab's own data folder by default",
          lab.PRIVATE.startswith(lab.UD) and os.environ.get("LAB_PRIVATE") is None)

src = open(os.path.join(REPO, "strategy-lab", "lab.py")).read()
check("results skip the code summary for closed files (and sealed ones, 2026-12-18)", 'not str(meta.get("source") or "").startswith(("closed:", "sealed:"))' in src)

print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
