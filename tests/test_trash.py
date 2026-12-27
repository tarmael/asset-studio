"""The bin (app/trash.py) and doing things to several assets at once, against the real API. No GPU or models needed.
Run: python tests/test_trash.py   (needs the app's Python packages and httpx)"""
import io, json, os, shutil, sys, tempfile, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp()
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=os.path.join(HERE, "..", "config", "config.json"), GPU_SYSFS="/nonexistent")
os.makedirs(T + "/system"); sys.path.insert(0, os.path.join(HERE, "..", "app"))
from PIL import Image
from fastapi.testclient import TestClient
import server as S, boards, trash, auth
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5)); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what); fails.extend([] if ok else [what])
def post(url, body=None, code=200, **k):
    r = c.post(url, json=body, **k) if body is not None else c.post(url, **k)
    if r.status_code != code: check(False, f"{url} {body} -> {r.status_code} {r.text[:200]}")
    return r.json()
def result(name, folder=None, n=1):
    jn, d = S.new_project("t2i", name); j = S.add_job("t2i", jn, {"prompt": "p"}, folder=d, place=folder); j["user"] = "studio"
    for i in range(n):
        f = os.path.join(d, f"{jn}_{i}.png"); Image.new("RGB", (64, 64), "red").save(f); j["outputs"].append({"type": "image", "path": f, "seed": i})
    S.finish_project(j, "done", None); j["status"] = "done"; return j
paths = lambda j: [o["path"] for o in j["outputs"]]
bin_ = lambda: c.get("/api/bin").json()["items"]
back = lambda *ids: post("/api/bin/restore", {"ids": list(ids)})
delete = lambda *items: post("/api/assets/delete", {"items": list(items)})
snap = lambda: {os.path.relpath(os.path.join(a, x), T) for d in ("library", "boards") for a, _, b in os.walk(os.path.join(T, d)) for x in b}
try:
    gob = post("/api/folders", {"name": "Goblins"}); j = result("claw", gob["id"], 3); p = paths(j); before = json.dumps(j["outputs"]); files = snap()
    r = delete({"path": p[0]}, {"path": p[2]}, {"path": T + "/system/queue.json"})
    check(len(r["bin"]) == 2 and len(r["failed"]) == 1 and paths(j) == [p[1]] and not os.path.exists(p[0]), "several at once; what can't be deleted is reported and the rest is done")
    b = bin_(); check(len(b) == 2 and b[0]["where"] == "Goblins" and b[0]["type"] == "image" and b[0]["bytes"] > 0 and c.get("/api/state").json()["bin"] == 2, "the bin lists them")
    check(c.get("/api/thumb", params={"path": b[0]["show"], "big": 1}).status_code == 200, "with a picture")
    trash.load(); back(*r["bin"]); check(json.dumps(j["outputs"]) == before and snap() == files and not os.listdir(T + "/bin"), "put back (after a restart): the same results in the same order, nothing left in the bin")

    k = result("lone"); lp = paths(k)[0]; post("/api/clear-finished"); e = post("/api/delete-output", {"path": lp})["bin"]; check(k not in S.state["jobs"], "a hidden job goes with its last result")
    check(os.path.relpath(k["dir"], T) not in c.get("/api/storage").json()["leftovers"], "its working folder is kept while it is in the bin"); Image.new("RGB", (8, 8)).save(lp)
    q = back(e)["items"][0]["path"]; n = next(x for x in S.state["jobs"] if x["id"] == k["id"]); check(q != lp and paths(n) == [q] and n["params"]["prompt"] == "p" and n["cleared"], "put back with its prompt, under a free name")
    e = post("/api/delete-output", {"path": p[0]})["bin"]; c.delete(f"/api/folders/{gob['id']}"); q = back(e)["items"][0]["path"]; check("Unsorted" in q and os.path.isfile(q), "its folder is gone: Unsorted")

    # boards: P1 has a piece K of its own, P2 has two takes
    f = io.BytesIO(); Image.new("RGB", (200, 100), "green").save(f, "PNG"); bd = c.post("/api/boards", files=[("files", ("scene.png", f.getvalue(), "image/png"))]).json(); bid = bd["id"]; d = boards.bdir(bid)
    raw = boards.read(bid); src = raw["sources"][0]["id"]
    def take():
        t = boards.new_id(); n = f"x_{t}.png"; Image.new("RGBA", (20, 20), "blue").save(f"{d}/{n}"); Image.new("RGB", (20, 20)).save(f"{d}/x_{t}_white.png"); boards.make_thumb(d, n)
        return {"id": t, "mode": "exact", "loops": [], "file": n, "w": 20, "h": 20, "created": S.now()}
    def piece(name, parent, n=1): ts = [take() for _ in range(n)]; x = {"id": boards.new_id(), "name": name, "parent": parent, "created": S.now(), "takes": ts, "pick": ts[-1]["id"]}; raw["pieces"].append(x); return x
    P1 = piece("P1", src); K = piece("K", P1["id"]); P2 = piece("P2", src, 2); boards.write(raw); whole = c.get(f"/api/boards/{bid}").json()["pieces"]; files = snap()
    same = lambda: c.get(f"/api/boards/{bid}").json()["pieces"] == whole and snap() == files
    r = delete({"board": bid, "item": K["id"]}, {"board": bid, "item": P1["id"]}, {"board": bid, "item": P2["id"]})
    check(len(r["bin"]) == 2 and not r["failed"] and c.get(f"/api/boards/{bid}").json()["pieces"] == [] and not [x for x in os.listdir(d) if x.startswith("x_")], "a piece goes with the one it came from, and leaves no files")
    back(*r["bin"]); check(same(), "put back: the same pieces, takes and files")
    at = f"/api/boards/{bid}/items"; e = c.delete(f"{at}/{P2['id']}/takes/{P2['takes'][1]['id']}").json()["bin"]; check(len(boards.read(bid)["pieces"][2]["takes"]) == 1, "one take"); back(e); check(same(), "put back, and in use again")
    e1 = c.delete(f"{at}/{K['id']}").json()["bin"]; e2 = c.delete(f"{at}/{P1['id']}").json()["bin"]; e3 = c.delete(f"/api/boards/{bid}").json()["bin"]; check(not os.path.exists(d), "the board too")
    r = back(e1); check(r["failed"] and "in the bin too" in r["failed"][0]["error"] and len(bin_()) == 3, "a piece waits for its board"); back(e1, e2, e3); check(same(), "all three at once, in any order")
    e1 = c.delete(f"{at}/{K['id']}").json()["bin"]; e2 = c.delete(f"/api/boards/{bid}").json()["bin"]; post("/api/bin/delete", {"ids": [e2]}); q = back(e1)["items"][0]["path"]
    check(os.path.isfile(q) and "Unsorted" in q and any(q in paths(x) for x in S.state["jobs"]) and not bin_(), "its board is gone for good: the picture is kept as an asset")
    post("/api/bin/delete", {"ids": [e2]}, 404); post("/api/bin/restore", {"ids": ["../../system"]}, 404)

    # several files as one zip
    j = result("pair", n=2); z = post("/api/assets/zip", {"paths": paths(j), "name": "My set"}); r = c.get(z["url"]); zf = zipfile.ZipFile(io.BytesIO(r.content))
    check(z["name"] == "My-set.zip" and zf.testzip() is None and [zf.read(x) for x in zf.namelist()] == [open(x, "rb").read() for x in paths(j)], "a zip with the same files")
    post("/api/assets/zip", {"paths": [T + "/system/auth.json"]}, 404); check(c.get("/api/assets/zip/nope").status_code == 404, "but not of anything else")

    # days, and whose it is
    a, b = delete(*({"path": x} for x in paths(j)))["bin"]; trash.ENTRIES[a]["at"] = "2020-01-01T00:00:00"; check([x["id"] for x in bin_()] == [b], "gone for good after its days")
    real = trash.days; trash.days = lambda: 0; trash.ENTRIES[b]["at"] = "2020-01-01T00:00:00"; check(bin_()[0]["expires"] is None, "0 days keeps everything"); trash.days = real; trash.ENTRIES[b]["at"] = S.now()
    was = auth.can; auth.can = lambda perm: perm != "queue" and was(perm); trash.ENTRIES[b].update(user="someone", by="someone"); check(c.get("/api/bin").json()["items"] == [], "other people's things aren't listed"); post("/api/bin/restore", {"ids": [b]}, 403); post("/api/bin/delete", {"ids": [b]}, 403); auth.can = was
finally: shutil.rmtree(T, ignore_errors=True)
print("\nFAILED: " + "; ".join(fails) if fails else "\nall good"); sys.stdout.flush(); os._exit(bool(fails))
