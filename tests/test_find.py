"""Finding assets: which outlines are kept (app/find.py), cutting many at once (rip.py) and the board's side of it (boards.py).

  python tests/test_find.py        # needs fastapi, httpx, numpy, opencv, pillow; no GPU and no models (the finder is a stand-in)
"""
import io, json, os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(HERE, "..", "app"); T = tempfile.mkdtemp()
os.environ.update(DATA=T + "/data", STUDIO=T + "/studio", CONFIG=os.path.join(HERE, "..", "config", "config.json"), GPU_SYSFS=T + "/nogpu", MODELS_ROOT=T + "/models"); os.makedirs(T + "/data"); os.makedirs(T + "/models")
sys.path.insert(0, APP)
import numpy as np
from PIL import Image, ImageDraw
import find, server
from fastapi.testclient import TestClient
fails = 0
def check(ok, msg):
    global fails
    fails += not ok; print("ok  " if ok else "FAIL", msg, flush=True)

# ---- which masks become things
H, W = 100, 200
def box(x0, y0, x1, y1): m = np.full((H, W), -5.0); m[y0:y1, x0:x1] = 5.0; return m
page, ground = box(0, 0, W, H), box(0, 50, W, H)
got = find.choose([(page, .99), (ground, .9), (box(20, 20, 60, 90), .95), (box(21, 20, 60, 90), .8), (box(30, 60, 50, 80), .9), (box(120, 60, 140, 80), .9), (box(5, 5, 6, 6), .9)], False, .0004, .75)
check(len(got) == 4, f"the plain page, a double and a speck are left out ({len(got)} kept)")
by = {round(float(t[3]), 3): t for t in got}; tree, flower, part, floor = by[.14], [t for t in got if t[3] == .02], None, by[.5]
check(floor[5] and not tree[5], "the ground is a backdrop, the thing standing on it isn't")
check(got[1][6] is None and [t[6] for t in flower] in ([1, None], [None, 1]), "a thing on the ground is a thing, one inside another is its part")
ring = box(20, 20, 80, 80) > 0; ring[40:60, 40:60] = False; loops = find.loops_of(ring, W, H)
check([l["erase"] for l in loops] == [False, True], "a hole erases")
sh = Image.new("RGB", (600, 400), (20, 22, 40)); d = ImageDraw.Draw(sh); boxes = [(30 + 140 * i, 40, 130 + 140 * i, 140) for i in range(4)]; [d.rectangle(b, fill=(150, 90, 40 + 30 * i)) for i, b in enumerate(boxes)]
d.rectangle((60, 143, 66, 147), fill=(150, 90, 40)); d.rectangle((60, 70, 90, 100), fill=(20, 22, 40)); sh.save(T + "/sheet.png"); ms = find.sheet(T + "/sheet.png")
check(len(ms) == 4 and all(abs(int(m.sum()) - 101 * 101) < 250 for m in ms), f"an asset sheet: a thing each, dark paint is no hole, a crumb goes with its neighbour ({[int(m.sum()) for m in ms]})")
cl = Image.new("RGBA", (600, 400)); d = ImageDraw.Draw(cl); [d.rectangle(b, fill=(150, 90, 40, 255)) for b in boxes]; d.rectangle((60, 70, 90, 100), fill=(0, 0, 0, 0)); cl.save(T + "/clear.png"); ms = find.sheet(T + "/clear.png")
check(len(ms) == 4 and min(int(m.sum()) for m in ms) < 101 * 101 - 900, "on a see-through page a hole is a hole")
noise = Image.fromarray(np.random.default_rng(1).integers(0, 255, (400, 600, 3), np.uint8)); noise.save(T + "/scene.png"); check(find.sheet(T + "/scene.png") == [], "an ordinary picture is not a sheet")
half = [(np.pad(np.ones((h, w), bool), ((40, 400 - 40 - h), (x, 600 - x - w)))[::4, ::4], .9, "", 0, None, False, None) for h, w, x in ((101, 101, 30), (28, 28, 96), (101, 260, 30))]
check(find.sort_in(ms, half) == {1: [i for i, m in enumerate(ms) if m[45, 35]][0]}, "of a sheet's thing only the parts are added, not itself or two at once")

# ---- the board
im = Image.new("RGB", (400, 300), (128, 128, 128)); d = ImageDraw.Draw(im); d.rectangle((50, 50, 149, 149), fill=(200, 40, 40)); d.ellipse((250, 100, 349, 199), fill=(40, 40, 200))
raw = io.BytesIO(); im.save(raw, "PNG")
for kind in server.STAGE:
    for sub in server.SUBS: os.makedirs(server.sdir(kind, sub), exist_ok=True)
for x in (server.T2I_IN, server.library.disk(None)): os.makedirs(x, exist_ok=True)
server.auth.store(); threading.Thread(target=server.worker, daemon=True).start()
c = TestClient(server.app, client=("127.0.0.1", 5000), base_url="http://localhost")
b = c.post("/api/boards", files=[("files", ("scene.png", raw.getvalue()))]).json(); src = b["sources"][0]["id"]; at = f"/api/boards/{b['id']}"
r = c.post(f"{at}/items/{src}/find", json={}); check(r.status_code == 400 and "find-outlines" in r.text and not server.boards.finders()["all"], "without the model it says how to get it")
gone = server.catalog.here; server.catalog.here = lambda m: m == "find-outlines"
r = c.post(f"{at}/items/{src}/find", json={"names": "barrel"}); check(r.status_code == 400 and "find-names" in r.text, "names need the second model")
server.catalog.here = gone; os.rmdir(T + "/models")               # (without a models folder nothing is checked)
server.catalog._seen.clear()
sq = lambda *v: [{"erase": False, "points": [[x / 400, y / 300] for x, y in ((v[0], v[1]), (v[2], v[1]), (v[2], v[3]), (v[0], v[3]))]}]
fake = {"found": [{"id": 0, "name": "", "loops": sq(50, 50, 150, 150)}], "w": 400, "h": 300}
def run(job, cmd, log, *a, **k):
    if "find.py" in cmd[1]: json.dump(fake, open(cmd[3], "w"))
    open(log, "a").write("@@{}\n"); return 0
real, server.run_logged = server.run_logged, run
b = c.post(f"{at}/items/{src}/find", json={}).json(); end = time.time() + 20
while time.time() < end and b["sources"][0]["found"]["status"] in ("queued", "running"): time.sleep(.05); b = c.get(at).json()
check(b["sources"][0]["found"]["status"] == "done" and b["sources"][0]["found"]["count"] == 1, f"what was found waits on the board {b['sources'][0]['found']}")
check(c.get(f"{at}/items/{src}/found").json()["found"] == fake["found"], "and can be read")
r = c.post(f"{at}/ripmany", json={"parent": src, "picks": [{"name": "crate", "loops": sq(50, 50, 150, 150)}, {"name": "crate", "loops": sq(248, 98, 352, 202)}, {"loops": sq(48, 48, 100, 152)}]}).json(); P = r["board"]["pieces"]
check(r["ripped"] == 3 and [p["name"] for p in P] == ["crate", "crate 2", "Piece 1"], f"three at once, each with its own name {[p['name'] for p in P]}")
t = P[0]["takes"][0]; a = np.asarray(Image.open(t["path"])); check(abs(t["w"] - 100) <= 8 and a[a.shape[0] // 2, a.shape[1] // 2].tolist() == [200, 40, 40, 255] and os.path.isfile(t["white"]), f"cut out with its own pixels {t['w']}x{t['h']}")
check(a[..., 3][:, :1].max() < 200 or t["w"] <= 104, "nothing of the background comes along")
j = c.post("/api/send3d", json={"path": t["path"], "shape": ["triposg"]}).json(); check(j.get("name") == "crate" and j["board"]["item"] == P[0]["id"], f"a 3D model gets the name of its piece {j.get('name')}")
r = c.post(f"{at}/ripmany", json={"parent": src, "mode": "clean", "model": "klein", "picks": [{"name": "urn", "loops": sq(48, 48, 152, 152)}]}); check(r.status_code == 200 and any(p["name"] == "urn" and p["takes"][0]["job"] for p in r.json()["board"]["pieces"]), f"clean up queues a job {r.text[:120] if r.status_code != 200 else ''}")
check(c.post(f"{at}/ripmany", json={"parent": src, "picks": []}).status_code == 400, "nothing picked is refused")
c.post(f"{at}/items/{P[0]['id']}/find", json={}); c.delete(f"{at}/items/{P[0]['id']}"); check(not os.path.exists(server.boards.found_file(b["id"], P[0]["id"])), "deleting a piece takes what was found with it")
def q(**k):
    jid = c.post(f"{at}/rip", json={"parent": src, "mode": "clean", "model": "klein", "loops": sq(48, 48, 152, 152), **k}).json()["board"]["pieces"][-1]["takes"][-1]["job"]
    return next(j for j in server.state["jobs"] if j["id"] == jid)["params"]
check(q(whole=True).get("whole") is True and "whole" not in q(), "finishing hidden parts is passed on to the job, only when asked for")
import boards; w = boards.wording
check((w("redraw", False, 5), w("redraw", False, 13), w("clean", False, 13), w("regenerate", False, 13), w("clean", True, 13)) == ("redraw_prompt", "redraw_small_prompt", "clean_prompt", "regenerate_prompt", "whole_prompt") and all(boards.DEFAULT_RIP[w(m, False, k)] for m in ("redraw", "clean", "regenerate") for k in (1, 13)), "a small piece is redrawn with its own wording")
says = lambda note: bool(boards.RECOLOUR.search(note))
check(not any(map(says, ("", "remove the rust", "Leave out the shadow on the ground.", "The dark patch round the light is only background.", "a bored, tired face"))) and all(map(says, ("make it red", "Darker, please", "in warmer colours", "a GREY roof"))), "a note keeps the original's colours unless it asks for others")
print(f"{fails} failed"); sys.stdout.flush(); os._exit(bool(fails))
