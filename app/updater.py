"""Updates from GitHub, installed without restarting the container.

The code the container starts with (the mounted repo folder, read-only) is never touched. An update is GitHub's
copy of one commit, unpacked into $DATA/updates/versions/<commit>/; the server then replaces its own process with
that version. After a container restart the mounted server.py runs first and hands over the same way (boot()).

  stable   the newest published GitHub Release, when its version is higher than the running one
  nightly  the newest commit on main
  branch   the newest commit on another branch of the same repository, picked in Settings

What counts as "different" is the content of app/ and scripts/ (compared by git's own hashes), so a commit that
only changes the docs is not an update. Safety: the download must match those hashes, the new code must import in
this container before it is used, and a version that keeps failing to start is dropped for the one before it.
Checks and installs are jobs in the studio's queue (server.py, run_update), so they never overlap other work.
If the mounted code changes later (someone ran git pull), it wins over the installed update.

config.json, the queue, users and models are never touched. An update that needs a newer Docker image
(docker/IMAGE_VERSION went up) is refused with a message: only a rebuild can do that.
"""
import hashlib, io, json, os, re, shutil, subprocess, sys, tarfile, threading, time, urllib.error, urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("ASSET_STUDIO_BASE", HERE)               # the app/ folder the container starts with
ROOT = os.path.join(os.environ.get("DATA", "/data"), "updates")
STATE = os.path.join(ROOT, "state.json")
REPO = os.environ.get("UPDATE_REPO", "tarmael/asset-studio")
API = os.environ.get("UPDATE_API", "https://api.github.com")
DOWNLOAD = os.environ.get("UPDATE_DOWNLOAD", "https://codeload.github.com")
PARTS = ("app", "scripts")
EVERY = 24 * 3600
NATIVE = os.environ.get("AS_NATIVE") == "1"
AGAIN = 75                     # exit code that asks scripts/native.py for a fresh start (Windows can't replace a running process)
TRIES = 3                      # starts without a confirmed run before a version is given up
MAX_BYTES = 200 * 2**20

class UpdateError(Exception): pass

lock = threading.RLock()
status = {"phase": "idle", "error": None, "note": None}         # phase: idle, checking, downloading, waiting
ready = threading.Event()                                       # an update is installed: restart before the next job


# ---------------------------------------------------------------- state
def read():
    s = {"auto": False, "channel": "stable", "branch": "", "current": None, "previous": None, "bad": [], "latest": None, "checked": None}
    try:
        with open(STATE) as f: s.update(json.load(f))
    except (OSError, ValueError): pass
    return s

def write(**changes):
    with lock:
        s = read() | changes
        os.makedirs(ROOT, exist_ok=True)
        with open(STATE + ".tmp", "w") as f: json.dump(s, f, indent=1)
        os.replace(STATE + ".tmp", STATE)
        return s

def folder(sha): return os.path.join(ROOT, "versions", sha)

def file_version(app=HERE):
    try:
        with open(os.path.join(app, "VERSION")) as f: return f.read().strip()
    except OSError: return "0.0.0"

def number(v):
    """'v1.2.3' -> (1, 2, 3); anything after the numbers is ignored."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", v or "")
    n = [int(x) for x in m[1].split(".")] if m else []
    return tuple((n + [0, 0, 0])[:max(3, len(n))])

def image_version():
    """The Docker image's number, copied into it when it is built; images from before that are 1."""
    try:
        with open(os.environ.get("IMAGE_VERSION_FILE", "/etc/asset-studio-image")) as f: return int(f.read().split()[0])
    except (OSError, ValueError, IndexError): return 1


# ---------------------------------------------------------------- git's hashes, without git
def tree_sha(path):
    """The hash git gives this folder, so it can be compared with GitHub's. Python's caches are left out."""
    rows = []
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if name == "__pycache__" or name.endswith(".pyc"): continue
        if os.path.isdir(p): rows.append((name + "/", b"40000", name, tree_sha(p)))
        else:
            with open(p, "rb") as f: data = f.read()
            mode = b"100755" if os.stat(p).st_mode & 0o100 else b"100644"
            rows.append((name, mode, name, hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()))
    body = b"".join(mode + b" " + name.encode() + b"\0" + bytes.fromhex(sha) for _, mode, name, sha in sorted(rows, key=lambda r: r[0].encode()))
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()

def content(app):
    """{app: hash, scripts: hash} of the version whose app/ folder this is."""
    out = {}
    for part in PARTS:
        try: out[part] = tree_sha(os.path.join(os.path.dirname(app), part))
        except OSError: out[part] = None
    return out


# ---------------------------------------------------------------- GitHub
def _get(url, limit=MAX_BYTES):
    req = urllib.request.Request(url, headers={"User-Agent": "asset-studio-updater", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: data = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        if e.code in (404, 422): raise                            # 422: no such branch or tag
        if e.code in (403, 429): raise UpdateError("GitHub is limiting requests from this network: try again in an hour")
        raise UpdateError(f"GitHub answered {e.code}")
    except (OSError, ValueError) as e:
        raise UpdateError(f"can't reach GitHub: {getattr(e, 'reason', e)}")
    if len(data) > limit: raise UpdateError("the download is larger than expected")
    return data

def _api(path): return json.loads(_get(f"{API}/repos/{REPO}/{path}", 20 * 2**20))

def branches():
    """The names of the repository's branches, main first."""
    names = []
    try:
        for page in range(1, 6):
            got = [b["name"] for b in _api(f"branches?per_page=100&page={page}")]; names += got
            if len(got) < 100: break
    except urllib.error.HTTPError: raise UpdateError(f"{REPO} not found on GitHub")
    return sorted(names, key=lambda n: (n != "main", n.lower()))

def find_latest(channel, branch=""):
    """The version this channel offers, or None (no release published yet)."""
    if channel == "branch" and not branch: raise UpdateError("no branch is chosen")
    rel = None
    if channel == "stable":
        try: rel = _api("releases/latest")
        except urllib.error.HTTPError: return None
    ref = rel["tag_name"] if rel else branch if channel == "branch" else "main"
    try:
        c = _api("commits/" + urllib.request.quote(ref if rel else "heads/" + ref, safe=""))
        entries = {e["path"]: e["sha"] for e in _api("git/trees/" + c["commit"]["tree"]["sha"])["tree"]}
    except urllib.error.HTTPError: raise UpdateError(f"the branch {ref} is not in {REPO} on GitHub any more: choose another" if channel == "branch" else f"{ref} not found in {REPO} on GitHub")
    if not re.fullmatch(r"[0-9a-f]{40}", c["sha"]): raise UpdateError("GitHub's answer made no sense")
    return {"channel": channel, "branch": branch if channel == "branch" else "", "sha": c["sha"], "name": ref if rel else f"{ref} {c['sha'][:7]}",
            "notes": ((rel.get("body") or "") if rel else c["commit"]["message"])[:4000],
            "date": rel["published_at"] if rel else c["commit"]["committer"]["date"],
            "content": {p: entries.get(p) for p in PARTS}}

def compare(latest):
    """none (nothing published), same, newer, or older (stable only: the running code is ahead of the release)."""
    if not latest: return "none"
    if latest["content"] == RUNNING: return "same"
    if latest["channel"] != "stable": return "newer"
    cur = read()["current"]
    mine = cur["name"] if cur and cur["channel"] == "stable" and HERE == os.path.join(folder(cur["sha"]), "app") else file_version()
    return "newer" if number(latest["name"]) > number(mine) else "older"

def check():
    s = read(); latest = find_latest(s["channel"], s["branch"])
    write(latest=latest, checked=datetime.now().isoformat(timespec="seconds"))
    return latest

def install(v, stopped=lambda: False):
    """Download, verify and test a version, then make it the one to start. False if it was stopped before that."""
    s = read(); dst = folder(v["sha"]); tmp = dst + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    try:
        try: data = _get(f"{DOWNLOAD}/{REPO}/tar.gz/{v['sha']}")
        except urllib.error.HTTPError: raise UpdateError("that version is gone from GitHub")
        need = 1
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            keep = []
            for m in t.getmembers():
                rel = m.name.partition("/")[2]                   # GitHub puts everything in one <repo>-<commit>/ folder
                if rel == "docker/IMAGE_VERSION" and m.isfile(): need = int(t.extractfile(m).read().split()[0])
                if rel.split("/")[0] in PARTS and (m.isfile() or m.isdir()): m.name = rel; keep.append(m)
            t.extractall(tmp, members=keep, filter="data")
        if content(os.path.join(tmp, "app")) != v["content"]: raise UpdateError("the download doesn't match GitHub's checksums")
        if not os.path.exists(os.path.join(tmp, "app", "updater.py")):
            raise UpdateError(f"{v['name']} is from before the studio could update itself, so it couldn't update again: install it by hand if you need it")
        if need > image_version():
            raise UpdateError(f"{v['name']} needs " + ("newer parts around the studio: get the new version by hand once (git pull, or download it again) and run the installer" if NATIVE
                              else "a newer Docker image: update by hand once (git pull, then docker compose up -d --build)"))
        r = subprocess.run([sys.executable, "-c", "import server"], cwd=os.path.join(tmp, "app"), capture_output=True, text=True, timeout=180,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        if r.returncode: raise UpdateError(f"{v['name']} doesn't start here, so it was not installed: "
                                           + ((r.stderr.strip().splitlines() or ["no reason given"])[-1])[:300])
        if stopped(): return False
        if s["current"] and s["current"]["sha"] == v["sha"]: s["current"] = None
        shutil.rmtree(dst, ignore_errors=True); os.rename(tmp, dst)
    except (tarfile.TarError, ValueError, subprocess.TimeoutExpired) as e: raise UpdateError(f"the update couldn't be unpacked or tested: {e}")
    finally: shutil.rmtree(tmp, ignore_errors=True)
    running = s["current"] if s["current"] and s["current"].get("ok") and HERE == os.path.join(folder(s["current"]["sha"]), "app") else None
    write(current={k: v[k] for k in ("sha", "name", "channel", "date")} |
          {"ok": False, "tries": 0, "base": content(BASE), "installed": datetime.now().isoformat(timespec="seconds")},
          previous=running, bad=[b for b in s["bad"] if b != v["sha"]])
    keep = {v["sha"]} | ({running["sha"]} if running else set())
    for d in os.listdir(os.path.join(ROOT, "versions")):          # only the running and the new version stay
        if d not in keep and os.path.join(folder(d), "app") != HERE: shutil.rmtree(folder(d), ignore_errors=True)
    return True

def run(do_install, force=False, auto=False, log=print, step=lambda text: None, stopped=lambda: False):
    """Check, and install if there is something: one job of the studio's queue. Returns what happened, in words; raises
    UpdateError. force: also a release older than the running code. step: told each stage. stopped: true once the job was
    cancelled (looked at before the new version is made the one to start, not after)."""
    try:
        status.update(phase="checking", error=None, note=None); step("checking GitHub")
        v = check(); how = compare(v)
        if how in ("none", "same"): return "No release has been published yet." if how == "none" else "Up to date."
        if not (how == "newer" or force and how == "older"): return f"Ahead of the latest release ({v['name']})."
        if not do_install: return f"{v['name']} is available."
        if auto and v["sha"] in read()["bad"]: status["note"] = f"{v['name']} failed to start earlier, so it is skipped"; return status["note"] + "."
        if stopped(): return "Stopped."
        status["phase"] = "downloading"; step(f"downloading and testing {v['name']}"); log(f"update: downloading {v['name']}")
        if not install(v, stopped): return "Stopped."
        log(f"update: {v['name']} installed")
        status["phase"] = "waiting"; ready.set()
        return f"{v['name']} installed."
    except UpdateError as e: status["error"] = str(e); log(f"update: {e}"); raise
    except Exception as e: status["error"] = f"update failed: {e}"; log(f"update failed: {e!r}"); raise UpdateError(status["error"])
    finally:
        if not ready.is_set(): status["phase"] = "idle"

def schedule(queue):
    """Background thread: confirm this start worked, then with auto on, queue an update now and every 24 hours."""
    def loop():
        time.sleep(float(os.environ.get("UPDATE_CONFIRM_SECONDS", "20")))      # still running after this: the version works
        with lock:
            cur = read()["current"]
            if cur and HERE == os.path.join(folder(cur["sha"]), "app") and not cur["ok"]: write(current=cur | {"ok": True, "tries": 0})
        due = 0
        while True:
            if read()["auto"] and time.time() >= due:
                try: queue()
                except Exception as e: print(f"update: couldn't be queued: {e!r}", flush=True)
                due = time.time() + EVERY
            time.sleep(30)
    threading.Thread(target=loop, daemon=True).start()

def info():
    s = read(); cur = s["current"]; mine = cur and HERE == os.path.join(folder(cur["sha"]), "app")
    latest = s["latest"] if s["latest"] and s["latest"]["channel"] == s["channel"] and (s["channel"] != "branch" or s["latest"].get("branch") == s["branch"]) else None
    return {"auto": s["auto"], "channel": s["channel"], "branch": s["branch"], "repo": REPO, "checked": s["checked"], **status,
            "running": {"version": file_version(), "name": cur["name"], "installed": cur["installed"]} if mine else
                       {"version": file_version(), "name": None, "installed": None},
            "latest": latest and {k: latest[k] for k in ("name", "notes", "date", "sha")},
            "compare": compare(latest) if latest else "none" if s["checked"] and s["latest"] is None else None}


# ---------------------------------------------------------------- starting
def restart():
    """Replace this process with a fresh start. The process id stays, so the container doesn't notice."""
    sys.stdout.flush(); sys.stderr.flush()
    if os.name == "nt": os._exit(AGAIN)
    os.environ["ASSET_STUDIO_BASE"] = BASE
    os.execv(sys.executable, [sys.executable, os.path.join(BASE, "server.py")])

def boot(log=print):
    """First thing at start: hand over to the installed update, if there is a good one. Returns if this is it."""
    if os.environ.get("ASSET_STUDIO_BASE") and HERE != BASE: return           # we are the update
    try:
        s = read(); cur = s["current"]
        if cur and cur["base"] != content(BASE):
            log("update: the mounted code changed since the last update, so it is used instead")
            write(current=None, previous=None, latest=None, checked=None); return
        if cur and not cur["ok"] and cur["tries"] >= TRIES:
            log(f"update: {cur['name']} did not start {TRIES} times: going back")
            s = write(current=s["previous"], previous=None, bad=(s["bad"] + [cur["sha"]])[-20:]); cur = s["current"]
        if not cur: return
        target = os.path.join(folder(cur["sha"]), "app", "server.py")
        if not os.path.isfile(target): write(current=None); return
        if not cur["ok"]: write(current=cur | {"tries": cur["tries"] + 1})
    except Exception as e:
        log(f"update: starting the container's own code instead ({e!r})"); return
    log(f"update: running {cur['name']}"); sys.stdout.flush()
    os.environ["ASSET_STUDIO_BASE"] = BASE
    if os.name == "nt":
        p = subprocess.Popen([sys.executable, target])
        while True:
            try: os._exit(p.wait())
            except KeyboardInterrupt: pass                       # Ctrl+C reaches both: the studio ends by itself
    os.execv(sys.executable, [sys.executable, target])

RUNNING = content(HERE)          # what this process is, read once at start: the mounted files can change under it
BUILD = hashlib.sha1(json.dumps(RUNNING, sort_keys=True).encode()).hexdigest()[:12]      # open pages compare this to offer a reload
