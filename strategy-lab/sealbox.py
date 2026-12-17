#!/usr/bin/env python3
"""Strategy files that reach the lab before anyone may see them (2026-12-18).

A strategy someone describes is written for them by the "Strategy builds" session (tradingagentstack.com/submit-strategy/).
Its code has to get from that session to this server through this public repo, before its author has paid or said it may be
public, and for a sealed run ($39 for 30 days) it stays private for the whole run. So it travels sealed: the session
encrypts a bundle with the lab's public key (strategy-lab/intake/key.pub.pem) and commits only the sealed file
(strategy-lab/intake/<ref>.enc.json). Only this server holds the private key.

The private key is made once by deploy.sh on the host (/srv/tas/data/lab-intake/key.pem, never in this repo, never printed)
and is mounted only into the lab-intake service, which runs this file with no network and no third-party code. That service
opens each sealed file and hands the bundle to the lab that runs its board (spot or leverage), in that lab's own data folder.
The labs, which run community code, never see the key.

A bundle (JSON): ref "S-YYMMDD-XXXX-rN" (the submission id and the build round), token (32 hex characters, the private
address of its check and sealed reports), plan (free, public or sealed), board (spot or futures), class (the strategy class),
file (class + ".py"), code (the Freqtrade file), account (sealed runs only: an opaque "A-..." id, never an email).
The fingerprint of a strategy is the SHA-256 of its code's UTF-8 bytes, the same hash the lab keeps for every file.

Sealed file (JSON): {"v": 1, "ref", "board", "alg": "RSA-OAEP-256+A256GCM", "key", "nonce", "data"} (base64), with the ref
and board bound into the encryption, so a sealed file can't be renamed or moved to the other board.

Commands:
  python3 sealbox.py seal <key.pub.pem> <bundle.json> <out.enc.json>   the build session
  python3 sealbox.py fingerprint <file.py>                                the SHA-256 the lab will publish
  python3 sealbox.py check <bundle.json>                                  says what is wrong with a bundle, if anything
  python3 sealbox.py serve                                                the lab-intake service (compose.yaml)
"""
import base64, datetime as dt, glob, hashlib, json, os, re, sys, time

REF_RE = re.compile(r"^S-\d{6}-[A-Z2-9]{4}-r\d{1,2}$")
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
CLASS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{2,60}$")
ACCOUNT_RE = re.compile(r"^A-[A-Z2-9]{6,12}$")
PLANS = ("free", "public", "sealed")
BOARDS = ("spot", "futures")
MAX_CODE = 200_000
ALG = "RSA-OAEP-256+A256GCM"

IN_DIR = os.environ.get("INTAKE_IN", "/app/intake")
KEY = os.environ.get("INTAKE_KEY", "/key/key.pem")
OUT = {"spot": os.environ.get("INTAKE_OUT_SPOT", "/out/spot/intake"), "futures": os.environ.get("INTAKE_OUT_FUT", "/out/futures/intake")}
EVERY = int(os.environ.get("INTAKE_EVERY", "60"))


def fingerprint(code):
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def problems(b):
    """What is wrong with a bundle, as a list of short reasons (empty if nothing)."""
    bad = []
    if not isinstance(b, dict): return ["not an object"]
    if not REF_RE.match(str(b.get("ref") or "")): bad.append("ref")
    if not TOKEN_RE.match(str(b.get("token") or "")): bad.append("token")
    if b.get("plan") not in PLANS: bad.append("plan")
    if b.get("board") not in BOARDS: bad.append("board")
    if not CLASS_RE.match(str(b.get("class") or "")): bad.append("class")
    if b.get("file") != f"{b.get('class')}.py": bad.append("file must be class + .py")
    code = b.get("code")
    if not isinstance(code, str) or not code.strip() or len(code.encode("utf-8")) > MAX_CODE: bad.append("code")
    elif not re.search(r"^class\s+" + re.escape(str(b.get("class") or "")) + r"\s*\(", code, re.M): bad.append("the class is not in the code")
    if b.get("plan") == "sealed" and not ACCOUNT_RE.match(str(b.get("account") or "")): bad.append("account")
    if b.get("plan") != "sealed" and b.get("account"): bad.append("account is for sealed runs only")
    return bad


def _aad(ref, board):
    return f"tas-intake|v1|{ref}|{board}".encode()


def seal(pub_pem, bundle):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    bad = problems(bundle)
    if bad: raise ValueError("bundle: " + ", ".join(bad))
    pub = serialization.load_pem_public_key(pub_pem)
    k = AESGCM.generate_key(bit_length=256); nonce = os.urandom(12)
    data = AESGCM(k).encrypt(nonce, json.dumps(bundle, ensure_ascii=False).encode("utf-8"), _aad(bundle["ref"], bundle["board"]))
    wrapped = pub.encrypt(k, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    b64 = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "ref": bundle["ref"], "board": bundle["board"], "alg": ALG, "key": b64(wrapped), "nonce": b64(nonce), "data": b64(data)}


def open_box(priv_pem, box):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if box.get("v") != 1 or box.get("alg") != ALG: raise ValueError("unknown sealed-file format")
    priv = serialization.load_pem_private_key(priv_pem, password=None)
    k = priv.decrypt(base64.b64decode(box["key"]), padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    b = json.loads(AESGCM(k).decrypt(base64.b64decode(box["nonce"]), base64.b64decode(box["data"]), _aad(box.get("ref"), box.get("board"))))
    if b.get("ref") != box.get("ref") or b.get("board") != box.get("board"): raise ValueError("the bundle's ref or board differs from the sealed file's")
    bad = problems(b)
    if bad: raise ValueError("bundle: " + ", ".join(bad))
    return b


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def open_all(priv_pem, in_dir=IN_DIR, out=OUT):
    """Open every sealed file not yet opened (or changed since), into its board's folder. Returns (opened, failed)."""
    opened = failed = 0
    for p in sorted(glob.glob(os.path.join(in_dir, "*.enc.json"))):
        raw = open(p, "rb").read(); sha = hashlib.sha256(raw).hexdigest()
        try: box = json.loads(raw)
        except ValueError: box = {}
        ref, board = str(box.get("ref") or ""), box.get("board")
        if not REF_RE.match(ref) or board not in BOARDS or os.path.basename(p) != ref + ".enc.json":
            print("skipped (name, ref or board):", os.path.basename(p), flush=True); failed += 1; continue
        dest = os.path.join(out[board], ref + ".json")
        try:
            if json.load(open(dest)).get("envelope_sha256") == sha: continue
        except (OSError, ValueError): pass
        try:
            b = open_box(priv_pem, box)
        except Exception as e:  # never the bundle itself in the log
            print("could not open", ref, type(e).__name__, str(e)[:120], flush=True)
            _write(os.path.join(out[board], ref + ".error.json"), {"ref": ref, "envelope_sha256": sha, "error": f"{type(e).__name__}: {str(e)[:200]}"})
            failed += 1; continue
        b["envelope_sha256"] = sha; b["opened"] = dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"
        _write(dest, b); opened += 1
        try: os.remove(os.path.join(out[board], ref + ".error.json"))
        except OSError: pass
        print("opened", ref, board, b["plan"], flush=True)
    return opened, failed


def serve():
    while True:
        try:
            pem = open(KEY, "rb").read()
        except OSError:
            print("no key at", KEY, "yet (deploy.sh makes it)", flush=True); time.sleep(600); continue
        try: open_all(pem)
        except Exception as e: print("intake round failed:", repr(e)[:200], flush=True)
        time.sleep(EVERY)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["seal"] and len(a) == 4:
        box = seal(open(a[1], "rb").read(), json.load(open(a[2])))
        json.dump(box, open(a[3], "w"), indent=1); print(a[3], "fingerprint", fingerprint(json.load(open(a[2]))["code"]))
    elif a[:1] == ["fingerprint"] and len(a) == 2:
        print(hashlib.sha256(open(a[1], "rb").read()).hexdigest())
    elif a[:1] == ["check"] and len(a) == 2:
        bad = problems(json.load(open(a[1]))); print("ok" if not bad else "problems: " + ", ".join(bad)); sys.exit(1 if bad else 0)
    elif a == ["serve"]:
        serve()
    else:
        print(__doc__); sys.exit(2)
