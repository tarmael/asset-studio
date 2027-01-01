#!/usr/bin/env python3
"""Download, check and list the models. Everything it knows is in models.json next to it; it needs only Python itself.
Usually started through download-models.sh.

  get_models.py plan   [model ...]    what would be downloaded, its size and licence, and the free disk space
  get_models.py get    [model ...]    download what is missing, check it, and set up the profiles in config.json
  get_models.py verify [model ...]    read every file that is here in full and compare it with its checksum
  get_models.py status                which models are here
  get_models.py lock   [model ...]    maintainers: pin the files in models.json to what is on Hugging Face now

Without names it is the usual set for this card. --vram GB (or VRAM=16) chooses for another card size, and --size Q4_K_M
another size of one image model than the one that suits the card (plan lists them).
To add a model: put it under "models" in models.json, its files under "files" with only repo and file, then run `lock`.

Every file is pinned to one commit, and is only put in place once its size and checksum are right. A download that was
cut off goes on where it stopped. Settings: MODELS_DIR, CONFIG, SKIP_QWEN, SKIP_KLEIN9B, SKIP_PAINT_FULL, SKIP_PAINT21,
SKIP_AUDIO, FLUX3_ENCODER=standard, HF_TOKEN (for models whose terms you have to accept), IGNORE_SPACE=1.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, time, urllib.error, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import image_models as im

MANIFEST = os.path.join(HERE, "models.json")
ROOT = os.environ.get("MODELS_DIR", "models")
CONFIG = os.environ.get("CONFIG", os.path.join(HERE, "..", "config", "config.json"))
HUB = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
TRIES = 5
SPARE = 2 * 2**30                # disk space to leave free
M = im.MANIFEST["models"]; FILES = im.MANIFEST["files"]
at = lambda dest: os.path.join(ROOT, dest)

class Problem(Exception): pass

def files_of(name, gb, size=None):
    return im.files_of(name, gb, size) if "tiers" in M[name] else M[name]["files"]

def usual(tier):
    images = im.usual(tier)
    return [n for n, m in M.items() if (n in images if "tiers" in m else not m.get("optional") and not os.environ.get(m.get("skip", "-")))]

def token():
    if os.environ.get("HF_TOKEN"): return os.environ["HF_TOKEN"].strip()
    home = os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
    for p in (at("audio/hf/token"), os.environ.get("HF_TOKEN_PATH") or os.path.join(home, "token")):      # the second is where `hf auth login` keeps it
        try:
            with open(p) as f:
                if t := f.read().strip(): return t
        except OSError: pass
    return ""

def original(dest):
    """The file as it was downloaded: patched files keep the original next to them."""
    return at(dest) + ".orig" if os.path.isfile(at(dest) + ".orig") else at(dest)

def here(dest):
    try: return os.path.getsize(original(dest)) == FILES[dest]["size"]
    except OSError: return False

def checksum(path, f):
    """The checksum models.json has for the file: sha256 for large files, git's own hash for small ones."""
    if "sha256" in f: h = hashlib.sha256()
    else: h = hashlib.sha1(b"blob %d\0" % os.path.getsize(path))
    with open(path, "rb") as fh:
        while chunk := fh.read(4 * 2**20): h.update(chunk)
    return h.hexdigest()

def right(path, f): return os.path.getsize(path) == f["size"] and checksum(path, f) == (f.get("sha256") or f["git"])

def size(n): return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.1f} MB"

# ---------------------------------------------------------------- download
def same_owner(path):
    """The studio's container runs as root: files it downloads get the owner of the models folder, so its owner can manage them."""
    try:
        o = os.stat(ROOT)
        while os.geteuid() == 0 and o.st_uid and os.path.abspath(path) != os.path.abspath(ROOT): os.chown(path, o.st_uid, o.st_gid); path = os.path.dirname(path)
    except (OSError, AttributeError): pass

def only_one():
    """Two downloads at once would write into the same files. The lock goes when the program ends, however it ends."""
    try: import fcntl
    except ImportError: return
    os.makedirs(ROOT, exist_ok=True); f = open(at(".downloading"), "w"); same_owner(f.name)
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: raise Problem("another download into this folder is running")
    except OSError: pass                                 # (a network folder without locks)
    return f

def fetch(dest):
    f = FILES[dest]; part = at(dest) + ".part"; os.makedirs(os.path.dirname(part), exist_ok=True)
    url = f"{HUB}/{f['repo']}/resolve/{f['rev']}/{urllib.request.quote(f['file'])}"
    for n in range(1, TRIES + 1):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have > f["size"]: os.remove(part); have = 0
        try:
            if have < f["size"] or not have:
                req = urllib.request.Request(url, headers={"User-Agent": "asset-studio-download"} | ({"Range": f"bytes={have}-"} if have else {}))
                # (unredirected: the token goes to Hugging Face only, not to the file server it points to)
                if token(): req.add_unredirected_header("Authorization", "Bearer " + token())
                with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab" if have and r.status == 206 else "wb") as o:
                    done, told = o.tell(), time.time()
                    while chunk := r.read1(2**20):              # (what has arrived, so a slow line shows progress and loses little)
                        o.write(chunk); o.flush(); done += len(chunk)
                        if time.time() - told > 10: told = time.time(); print(f"        {100 * done // f['size']}% of {size(f['size'])}", flush=True)
            if right(part, f): os.replace(part, at(dest)); same_owner(at(dest)); return
            if os.path.getsize(part) >= f["size"]: os.remove(part); why = "the checksum is wrong"      # start over
            else: why = "it was cut off"                                                               # go on from here
        except urllib.error.HTTPError as e:
            if e.code in (401, 403): raise Problem(f"{f['repo']} needs you to accept its terms: do that on {HUB}/{f['repo']}, then put a token in {at('audio/hf/token')} or HF_TOKEN")
            if e.code == 404: raise Problem(f"{f['repo']}/{f['file']} is gone from Hugging Face")
            if e.code == 416 and os.path.exists(part): os.remove(part)
            why = f"the server answered {e.code}"
        except OSError as e:
            if e.errno == 28: raise Problem("the disk is full")
            why = str(getattr(e, "reason", e))
        if n < TRIES: print(f"        {why}: trying again ({n + 1} of {TRIES})", flush=True); time.sleep(min(30, 2 ** n) * float(os.environ.get("RETRY_WAIT", "1")))
    raise Problem(f"{dest}: {why}, {TRIES} times")

def finish(name):
    """What some models need after the download."""
    after = M[name].get("after"); base = at("Hunyuan/tencent/Hunyuan3D-2/")
    if after == "paint-turbo":           # its unet loader, patched to read the .safetensors copy
        shutil.copy(os.path.join(HERE, "paint_unet_modules.py"), base + "hunyuan3d-paint-v2-0-turbo/unet/modules.py")
    elif after == "paint-full":
        subprocess.run([sys.executable, os.path.join(HERE, "patch_paint_full.py"), base + "hunyuan3d-paint-v2-0/unet/modules.py"], check=True)

def missing(names, gb, size=None): return [d for d in dict.fromkeys(d for n in names for d in files_of(n, gb, size)) if not here(d)]

def space():
    d = os.path.abspath(ROOT)
    while not os.path.isdir(d): d = os.path.dirname(d)
    return shutil.disk_usage(d).free

def still_to_get(dests):
    def part(d):
        try: return os.path.getsize(at(d) + ".part")
        except OSError: return os.path.getsize(at(d)) if os.path.isfile(at(d)) else 0      # not started, or finished this moment
    return sum(max(0, FILES[d]["size"] - part(d)) for d in dests)

def get(names, gb, which=None, setup=True):
    lock = only_one()
    want = missing(names, gb, which); need = still_to_get(want)
    if need + SPARE > space() and not os.environ.get("IGNORE_SPACE"):
        raise Problem(f"not enough disk space: {size(need)} to download, {size(space())} free. Leave models out (see the top of download-models.sh), "
                      "name the ones you want, or free some space.")
    failed = []
    for n in names:
        todo = missing([n], gb, which); print(f"{'get ' if todo else 'have'}  {M[n]['title']}" + (f"  ({size(still_to_get(todo))})" if todo else ""), flush=True)
        if M[n].get("gated") and todo and not token():
            print(f"      skipped: accept its terms on {HUB}/{FILES[todo[0]]['repo']}, put a token in {at('audio/hf/token')}, and run this again"); continue
        try:
            for i, d in enumerate(todo, 1):
                print(f"      {i}/{len(todo)}  {d}  ({size(FILES[d]['size'])})", flush=True); fetch(d)
            finish(n)
        except Problem as e: failed.append(n); print(f"      FAILED: {e}", flush=True)
    if setup: im.config([n for n in names if n not in failed and not missing([n], gb, which)], gb, CONFIG, which)
    if failed: raise Problem(f"not complete: {', '.join(failed)}. Run this again: it goes on where it stopped.")

def verify(names, gb, size=None):
    bad = 0
    for n in names:
        for d in files_of(n, gb, size):
            p = original(d)
            state = "missing" if not os.path.isfile(p) else "ok" if right(p, FILES[d]) else "WRONG"
            bad += state != "ok"
            if state != "ok": print(f"{state:8}{d}", flush=True)
            if state == "WRONG": print("        delete it and download again: " + p)
        print(f"checked {M[n]['title']}", flush=True)
    if bad: raise Problem(f"{bad} file(s) are missing or wrong")

def status(gb):
    for n, m in M.items():
        gone, all_ = min(((missing([n], gb, k), files_of(n, gb, k)) for k in [None, *m.get("sizes", {})]), key=lambda x: len(x[0]))     # (whichever size is here)
        print(f"  {n:14}{'here' if not gone else 'not here' if len(gone) == len(all_) else f'incomplete ({len(gone)} of {len(all_)} files missing)':38}{m['title']}")

def plan(names, tier, gb, what):
    im.plan([n for n in names if "tiers" in M[n]], tier, gb, what)
    print(f"  {'other models':18}{'size':>9}  licence")
    for n, m in M.items():
        if "tiers" not in m: print(f"{'*' if n in names else ' '} {n:18}{size(sum(FILES[d]['size'] for d in m['files'])):>9}  {m['licence']['name']}: selling {dict(yes='allowed', no='NOT allowed', limited='allowed with limits').get(m['licence']['sell'])}")
    want = missing(names, tier)
    print(f"\n  Still to download: {size(still_to_get(want))}. Free disk space: {size(space())}.\n")

# ---------------------------------------------------------------- maintainers
def lock(names):
    """Write the current commit, size and checksum of every file into models.json."""
    man = json.load(open(MANIFEST, encoding="utf-8")); mine = set()
    for n in names or man["models"]:
        m = man["models"][n]
        mine |= {*m.get("files", []), *m.get("edit_files", {}).values(), *(m[k] for k in ("vae", "encoder_standard") if k in m), *m.get("sizes", {}).values(), *(f for t in m.get("tiers", {}).values() for f in t[:2])}
    repos = {}
    for d in sorted(mine):
        f = man["files"][d]; r = f["repo"]
        if r not in repos:
            with urllib.request.urlopen(urllib.request.Request(f"{HUB}/api/models/{r}?blobs=true", headers={"User-Agent": "asset-studio-download"}), timeout=60) as a: repos[r] = json.load(a)
        s = next((x for x in repos[r]["siblings"] if x["rfilename"] == f["file"]), None)
        if not s: raise Problem(f"{r} has no file {f['file']}")
        man["files"][d] = {"repo": r, "file": f["file"], "rev": repos[r]["sha"], "size": s["size"]} | ({"sha256": s["lfs"]["sha256"]} if s.get("lfs") else {"git": s["blobId"]})
    write(man); print(f"pinned {len(mine)} files from {len(repos)} repositories")

def write(man):
    """models.json with one model setting and one file per line, so changes are easy to read."""
    one = lambda x: json.dumps(x, ensure_ascii=False)
    models = ",\n".join(f"    {one(n)}: {{\n" + ",\n".join(f"      {one(k)}: {one(v)}" for k, v in m.items()) + "\n    }" for n, m in man["models"].items())
    files = ",\n".join(f"    {one(d)}: {one(f)}" for d, f in man["files"].items())
    with open(MANIFEST, "w", encoding="utf-8") as o: o.write(f'{{\n  "_help": {one(man["_help"])},\n  "models": {{\n{models}\n  }},\n  "files": {{\n{files}\n  }}\n}}\n')

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=["plan", "get", "verify", "status", "lock"]); ap.add_argument("models", nargs="*"); ap.add_argument("--vram", type=float); ap.add_argument("--size")
    ap.add_argument("--no-config", action="store_true", help="leave config.json alone (the studio sets it up itself)")
    a = ap.parse_args()
    bad = [m for m in a.models if m not in M]
    if bad: sys.exit(f"no model named {', '.join(bad)} (have: {', '.join(M)})")
    if a.size and (len(a.models) != 1 or a.size not in M[a.models[0]].get("sizes", {})):
        sys.exit("--size goes with the name of one image model: " + "; ".join(f"{n}: {', '.join(m['sizes'])}" for n, m in M.items() if "sizes" in m))
    gb, what = (a.vram, "set by you") if a.vram else (0, "") if a.do == "lock" else im.detect()
    tier = im.tier_of(gb); names = a.models or usual(tier)
    try:
        if a.do == "plan": plan(names, tier, gb, what)
        elif a.do == "get": get(names, gb, a.size, not a.no_config); print(f"done. Models are in {ROOT}")
        elif a.do == "verify": verify(names, gb, a.size)
        elif a.do == "status": status(gb)
        else: lock(a.models)
    except Problem as e: sys.exit(f"{e}")
    except KeyboardInterrupt: sys.exit("stopped: run it again to go on")
