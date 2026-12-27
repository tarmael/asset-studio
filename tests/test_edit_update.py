"""Image editing and queued updates through the studio's own API and worker, with stand-ins for sd-cli and GitHub.

  python tests/test_edit_update.py        # needs fastapi, python-multipart, httpx, pillow; no GPU and no models
"""
import io, json, os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(HERE, "..", "app"); T = tempfile.mkdtemp()
os.environ.update(DATA=T + "/data", STUDIO=T + "/studio", CONFIG=T + "/config.json", GPU_SYSFS=T + "/nogpu", PATH=T + "/bin" + os.pathsep + os.environ["PATH"], FAKE_LOG=T + "/calls")
os.makedirs(T + "/bin"); os.makedirs(T + "/data")
cfg = json.load(open(os.path.join(HERE, "..", "config", "config.json")))
cfg["t2i"]["profiles"]["noedit"] = cfg["t2i"]["profiles"]["klein"] | {"edit": False}
json.dump(cfg, open(T + "/config.json", "w"))
with open(T + "/bin/sd-cli", "w") as f: f.write(f"""#!{sys.executable}
import json, os, sys, time
from PIL import Image
a = sys.argv[1:]; at = lambda k: a[a.index(k) + 1]
open(os.environ["FAKE_LOG"], "a").write(json.dumps(a) + "\\n")
if "slow" in at("-p"): time.sleep(1.5)
Image.new("RGB", (int(at("-W")), int(at("-H"))), (200, 30, 30)).save(at("-o"))
""")
os.chmod(T + "/bin/sd-cli", 0o755)
sys.path.insert(0, APP)
import server, updater
from PIL import Image
from fastapi.testclient import TestClient

if os.name == "nt":       # Windows can't run a script by its first line
    run = server.run_logged; server.run_logged = lambda job, cmd, *a, **k: run(job, ([sys.executable, T + "/bin/sd-cli"] if cmd[0] == "sd-cli" else [cmd[0]]) + cmd[1:], *a, **k)

fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg, flush=True)

for kind in server.STAGE:
    for sub in server.SUBS: os.makedirs(server.sdir(kind, sub), exist_ok=True)
for d in (server.T2I_IN, server.library.disk(None), server.boards.root()): os.makedirs(d, exist_ok=True)
server.auth.store()
restarts = []; updater.restart = lambda: (restarts.append([j["status"] for j in server.state["jobs"]]), updater.ready.clear(), updater.status.update(phase="idle"))
threading.Thread(target=server.worker, daemon=True).start()
c = TestClient(server.app, client=("127.0.0.1", 5000), base_url="http://localhost")

def png(size, colour=(10, 200, 10, 255), mode="RGBA"):
    b = io.BytesIO(); Image.new(mode, size, colour[:len(mode)]).save(b, "PNG"); b.seek(0); return b
def wait(jid, secs=20):
    end = time.time() + secs
    while time.time() < end:
        j = next((j for j in server.state["jobs"] if j["id"] == jid), None)
        if j and j["status"] not in ("queued", "running"): return j
        time.sleep(0.05)
    raise SystemExit(f"job {jid} never finished")
calls = lambda: [json.loads(l) for l in open(T + "/calls")]
def edit(files=(), **data): return c.post("/api/edit", data={"prompt": "make it red", "models": "klein", **data}, files=[("files", (f"p{i}.png", f)) for i, f in enumerate(files)])

# ---- editing
r = edit([png((1600, 900)), png((3000, 3000), (0, 0, 0, 0))]); check(r.status_code == 200, f"an edit with two pictures is queued {r.text[:90] if r.status_code != 200 else ''}")
j = wait(r.json()["id"]); a = calls()[-1]
refs = [a[i + 1] for i, x in enumerate(a) if x == "-r"]
check(j["status"] == "done" and [os.path.basename(x) for x in refs] == ["image1.png", "image2.png"], "both reach the model, in order")
W, H = int(a[a.index("-W") + 1]), int(a[a.index("-H") + 1])
check(W % 32 == H % 32 == 0 and abs(W / H - 16 / 9) < 0.05 and 0.85e6 < W * H < 1.2e6, f"the result keeps the picture's shape: {W}x{H}")
one, two = (Image.open(j["inputs"][k]) for k in ("image1", "image2"))
check(one.size == (W, H), "the picture to change has the result's pixels, so nothing shifts")
check(two.size == (1024, 1024) and two.getpixel((5, 5)) == (255, 255, 255), "a reference is shrunk, transparent parts white")
made = j["outputs"][0]["path"]; check(os.path.isfile(made) and j["outputs"][0]["meta"].get("edit"), "the result is in the library, marked as an edit")

r = edit(paths=json.dumps([made]), models="qwen", size="512x768"); j2 = wait(r.json()["id"]); a = calls()[-1]
check(j2["parent"] == j["id"] and "--llm_vision" in a and a[a.index("-H") + 1] == "768", "a studio picture edited with qwen: linked to its job, vision file passed, size kept")
check(os.path.isfile(made), "the original is kept")
r = edit([png((40, 900))]); a = (wait(r.json()["id"]), calls()[-1])[1]
check(int(a[a.index("-H") + 1]) <= 3 * int(a[a.index("-W") + 1]) + 64, "a very long picture gets a size models can draw")
for why, code, kw in [("no picture", 400, {}), ("five pictures", 400, {"files": [png((64, 64)) for _ in range(5)]}), ("not a picture", 400, {"files": [io.BytesIO(b"hello")]}),
                      ("a file outside the studio", 400, {"paths": json.dumps([T + "/config.json"])}), ("the user list", 400, {"paths": json.dumps([T + "/data/auth.json"])}),
                      ("a model that can't edit", 400, {"files": [png((64, 64))], "models": "noedit"}), ("a bad size", 400, {"files": [png((64, 64))], "size": "9x9"})]:
    r = edit(**kw); check(r.status_code == code, f"refused: {why} ({r.json().get('detail', '')[:60]})")
check(not os.listdir(server.sdir("t2i", "processing")), "refused edits leave nothing behind")
r = c.post("/api/t2i", json={"prompt": "a cat", "models": ["klein"]}); wait(r.json()["id"]); check("-r" not in calls()[-1], "text to image is unchanged")
check("noedit" not in c.get("/api/state").json()["edit_models"], "the page is told which models edit")

# ---- updates in the queue
new = {"channel": "stable", "sha": "a" * 40, "name": "v9.0.0", "notes": "", "date": "2026-01-01", "content": {"app": "x", "scripts": "y"}}
real_find = updater.find_latest; updater.find_latest = lambda ch, br="": dict(new); installed = []
def install(v, stopped=lambda: False):
    time.sleep(0.4)
    if stopped(): return False
    installed.append(v["name"]); return True
updater.install = install
slow = [c.post("/api/t2i", json={"prompt": f"slow {i}", "models": ["klein"]}).json()["id"] for i in range(2)]
r = c.post("/api/update/now"); u = c.get("/api/update").json()
check(r.status_code == 200 and u["phase"] == "queued" and u["ahead"] == 2, f"an update waits behind the jobs before it: {u['phase']}, {u.get('ahead')} ahead")
after = c.post("/api/t2i", json={"prompt": "slow after", "models": ["klein"]}).json()["id"]
check(c.post("/api/update/check").status_code == 409, "only one update at a time")
up = wait(r.json()["job"]); end = time.time() + 10
while not restarts and time.time() < end: time.sleep(0.05)      # the worker lets uploads and the inbox finish first
check(up["status"] == "done" and up["result"] == "v9.0.0 installed." and installed == ["v9.0.0"], "it installs when its turn comes")
check(len(restarts) == 1 and restarts[0].count("queued") == 1 and "running" not in restarts[0], "it restarts before the next job, with nothing running")
check(wait(after)["status"] == "done", "the jobs behind it carry on")
r = c.post("/api/update/check"); up = wait(r.json()["job"])
check(up["result"] == "v9.0.0 is available." and len(installed) == 1, "a check only looks")
check(sum(j["kind"] == "update" for j in server.state["jobs"]) == 1, "the list keeps only the latest update job")
c.post("/api/t2i", json={"prompt": "slow b", "models": ["klein"]}); r = c.post("/api/update/now"); c.post(f"/api/jobs/{r.json()['job']}/cancel")
check(wait(r.json()["job"])["status"] == "cancelled" and len(installed) == 1, "a waiting update can be cancelled")
r = c.post("/api/update/now"); jid = r.json()["job"]
while updater.status["phase"] != "downloading": time.sleep(0.02)
c.post(f"/api/jobs/{jid}/cancel"); check(wait(jid)["status"] == "cancelled" and len(installed) == 1 and len(restarts) == 1, "stopping a running update installs nothing")
def broken(ch, br=""): raise updater.UpdateError("can't reach GitHub")
updater.find_latest = broken; jid = c.post("/api/update/now").json()["job"]; j = wait(jid)
check(j["status"] == "failed" and "GitHub" in j["error"] and c.get("/api/update").json()["error"], "a failed update says why, in the list and in Settings")

# ---- where updates come from
updater.find_latest = real_find; asked = []; tip = {"main": "b" * 40, "feature/x": "c" * 40, "v9": "d" * 40}
def api(path):
    asked.append(path)
    if path.startswith("branches"): return [{"name": n} for n in ("v9", "feature/x", "main")]
    if path == "releases/latest": return {"tag_name": "v9", "body": "", "published_at": "2026-01-01"}
    if path.startswith("git/trees/"): return {"tree": [{"path": p, "sha": path[-1] + p} for p in updater.PARTS]}
    ref = path[len("commits/"):].replace("%2F", "/"); name = ref.removeprefix("heads/")
    if name not in tip: raise updater.urllib.error.HTTPError(path, 422, "", {}, None)
    sha = tip[name] if ref != name else "e" * 40            # a tag may have a branch's name
    return {"sha": sha, "commit": {"message": "m", "tree": {"sha": sha}, "committer": {"date": "2026-01-01"}}}
updater._api = api
put = lambda **kw: c.put("/api/update", json={"auto": False, **kw})
look = lambda: (wait(c.post("/api/update/check").json()["job"]), c.get("/api/update").json())
check(c.get("/api/update/branches").json()["branches"] == ["main", "feature/x", "v9"], "the branches are listed, main first")
check(put(channel="branch", branch="nope").status_code == 400 and put(channel="branch").status_code == 400 and put(channel="x").status_code == 400, "a branch that isn't there is refused")
u = put(channel="branch", branch="feature/x").json(); check((u["channel"], u["branch"], u["latest"]) == ("branch", "feature/x", None), "a branch can be followed")
j, u = look(); check(j["result"] == "feature/x ccccccc is available." and u["compare"] == "newer" and u["latest"]["sha"] == "c" * 40, f"its newest commit is offered: {j['result']}")
u = put(channel="branch", branch="v9").json(); check(u["latest"] is None, "another branch forgets what the last one offered")
j, u = look(); check(u["latest"]["sha"] == "d" * 40, "a branch named like a tag is the branch")
put(channel="stable"); j, u = look(); check(u["latest"]["sha"] == "e" * 40 and u["latest"]["name"] == "v9", "releases: the tag")
put(channel="nightly"); j, u = look(); check(u["latest"]["sha"] == "b" * 40 and "main" in u["latest"]["name"], "nightly: main")
n = len(installed); r = put(auto=True, channel="branch", branch="feature/x"); up = next(j for j in server.state["jobs"] if j["kind"] == "update"); wait(up["id"])
check(installed[n:] == ["feature/x ccccccc"], "with automatic updates on, choosing a branch queues its install")
while updater.ready.is_set() or updater.status["phase"] != "idle": time.sleep(0.02)      # the restart after an install comes just after its job is done
put(channel="branch", branch="feature/x"); del tip["feature/x"]; j = wait(c.post("/api/update/now").json()["job"])
check(j["status"] == "failed" and "choose another" in j["error"], "a deleted branch says so"); jid = j["id"]
can = server.auth.can; server.auth.can = lambda p: p != "system" and can(p)
check(c.post(f"/api/jobs/{jid}/retry").status_code == 403 and c.post("/api/update/now").status_code == c.get("/api/update/branches").status_code == put(channel="stable").status_code == 403, "only a System administrator can start or retry one")
print("FAILED" if fails else "all good", flush=True); os._exit(bool(fails))
