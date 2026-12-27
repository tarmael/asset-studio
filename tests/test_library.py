"""Projects, folders and assets (app/library.py) against the real API, in a temporary studio. No GPU or models needed.
Run: python tests/test_library.py   (needs the app's Python packages and httpx)"""
import json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp()
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=os.path.join(HERE, "..", "config", "config.json"), GPU_SYSFS="/nonexistent")
os.makedirs(T + "/system"); sys.path.insert(0, os.path.join(HERE, "..", "app"))
from PIL import Image
from fastapi.testclient import TestClient
import server as S, library, auth
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5))
fails = []
def check(ok, what):
    print("ok  " if ok else "FAIL", what); fails.extend([] if ok else [what])
def post(url, body=None, code=200, **k):
    r = c.post(url, json=body, **k) if body is not None else c.post(url, **k)
    if r.status_code != code: check(False, f"{url} {body} -> {r.status_code} {r.text[:200]}")
    return r.json()
def result(name, kind="t2i", folder=None, ext=".png", **out):
    """A finished job with one file, put in the library the way the worker does it."""
    jn, d = S.new_project(kind, name); f = os.path.join(d, jn + ext); Image.new("RGB", (64, 64), "red").save(f, "PNG")
    j = S.add_job(kind, jn, {"prompt": "p"}, {"image": f}, folder=d, place=folder); j["user"] = "studio"
    j["outputs"].append({"type": "image", "path": f, **out}); S.finish_project(j, "done", None); j["status"] = "done"
    return j
rel = lambda p: os.path.relpath(p, T).replace(os.sep, "/")
place = lambda action, path, folder="", source="", code=200: post("/api/assets/place", {"items": [{"path": path}], "action": action, "folder": folder, "source": source}, code)
new = lambda name, parent="": post("/api/folders", {"name": name, "parent": parent})
try:
    gob = new("Goblin: game?"); props = new("Props", gob["id"]); other = new("Other")
    check(os.path.isdir(T + "/library/Goblin- game-/Props"), "folders on disk look like the ones in the app")
    check(new("props", gob["id"])["dir"] == "props (2)" and new("Unsorted")["dir"] != "Unsorted" and new("../../x")["dir"].count("/") == 0, "names that clash or can't be a folder name")
    j = result("claw", folder=props["id"]); o = j["outputs"][0]
    check(rel(o["path"]) == "library/Goblin- game-/Props/claw.png" and "/jobs/images/done/claw/" in o["work"].replace(os.sep, "/"), f"a result lands in its folder: {rel(o['path'])}")
    r = c.get("/api/thumb", params={"path": o["path"]}); check(r.status_code == 200 and r.headers["content-type"] == "image/webp", "a small picture for lists")
    check(c.get("/api/thumb", params={"path": T + "/system/auth.json"}).status_code == 404 and c.get("/api/thumb", params={"path": "/etc/passwd"}).status_code == 404, "but not of files outside the library")
    u = result("loose"); check(rel(u["outputs"][0]["path"]) == "library/Unsorted/loose.png", "no folder: Unsorted")

    place("share", o["path"], other["id"]); check(library.places(j, o) == [props["id"], other["id"]] and "Props" in o["path"], "share: in both folders, one file")
    first = o["path"]; place("move", o["path"], gob["id"], props["id"])
    check(library.places(j, o) == [gob["id"], other["id"]] and rel(o["path"]) == "library/Goblin- game-/claw.png" and not os.path.exists(first), "move: the file moves, the share stays")
    d = place("duplicate", o["path"], other["id"])["items"][0]["path"]; dj, do = library.find(d)
    check(rel(d) == "library/Other/claw.png" and dj["id"] != j["id"] and dj["inputs"] == j["inputs"], "duplicate: a file of its own that keeps its history")
    d2 = place("duplicate", o["path"], other["id"])["items"][0]["path"]; check(rel(d2) == "library/Other/claw-2.png", "a second duplicate gets another name")
    r = post("/api/send3d", {"path": d, "shape": ["triposg"]}); check(r["folder"] == other["id"], "made from an asset: goes to that asset's folder")
    r = post("/api/send3d", {"path": d, "shape": ["triposg"], "folder": "unsorted"}); check("folder" not in r, "or to the one asked for")
    place("remove", o["path"], "", other["id"]); check(library.places(j, o) == [gob["id"]], "taken out of one folder")

    post(f"/api/folders/{gob['id']}", {"cover": o["path"]}); old = o["path"]
    post(f"/api/folders/{gob['id']}", {"name": "Goblins"})
    check(rel(o["path"]) == "library/Goblins/claw.png" and os.path.isfile(o["path"]) and library.get(gob["id"])["cover"] == o["path"], "renaming a project moves its files along")
    post(f"/api/folders/{gob['id']}", {"parent": props["id"]}, 400); check(True, "a folder can't go inside itself")
    k = result("sub", folder=props["id"]); post(f"/api/folders/{props['id']}", {"parent": other["id"]})
    check(rel(k["outputs"][0]["path"]) == "library/Other/Props/sub.png" and os.path.isfile(k["outputs"][0]["path"]), "a folder moves with what is in it")

    # a file from before there was a library
    os.makedirs(T + "/t2i/output"); shutil.copy(o["path"], T + "/t2i/output/old.png"); lj = result("old"); lj["outputs"][0]["path"] = T + "/t2i/output/old.png"
    place("move", T + "/t2i/output/old.png", other["id"]); check(rel(lj["outputs"][0]["path"]) == "library/Other/old.png", "results in the old folders can be moved in")

    # boards
    b = post("/api/boards", data={"path": o["path"], "folder": gob["id"]}); check(b["folders"] == [gob["id"]] and b["name"] == "claw", "a board from an image in the library")
    src = b["sources"][0]["id"]; at = lambda action, item="", folder="", source="", code=200: post("/api/assets/place", {"items": [{"board": b["id"], "item": item}], "action": action, "folder": folder, "source": source}, code)
    at("share", src, other["id"]); at("move", src, gob["id"], code=400); at("share", "", other["id"])
    s = c.get("/api/boards").json()[0]; check(s["folders"] == [gob["id"], other["id"]] and s["shared"][0]["folders"] == [other["id"]], "boards and their pictures can be shared with folders")
    n = at("duplicate", "", other["id"])["items"][0]["board"]; q = c.get(f"/api/boards/{n}").json()
    check(q["id"] != b["id"] and q["folders"] == [other["id"]] and os.path.isfile(q["sources"][0]["path"]) and b["id"] not in q["sources"][0]["path"], "a duplicated board has its own pictures")
    e = at("duplicate", src, props["id"])["items"][0]["path"]; check(rel(e) == "library/Other/Props/claw.png", "a picture duplicated off a board is an asset")

    # deleting folders never deletes what is in them
    files = [x["path"] for jj in S.state["jobs"] for x in jj["outputs"]]; open(T + "/library/Other/mine.txt", "w").close()
    place("share", o["path"], other["id"]); r = c.delete(f"/api/folders/{props['id']}").json()
    check(r["folder"] == other["id"] and rel(k["outputs"][0]["path"]) == "library/Other/sub.png", "deleting a folder: its files move up")
    c.delete(f"/api/folders/{other['id']}")
    outs = [x["path"] for jj in S.state["jobs"] for x in jj["outputs"]]
    check(len(outs) == len(files) and all(map(os.path.isfile, outs)) and rel(k["outputs"][0]["path"]) == "library/Unsorted/sub.png", "deleting a project: its files go to Unsorted")
    check(library.places(j, o) == [gob["id"]] and os.path.exists(T + "/library/Other/mine.txt"), "shared ones stay where else they are; other people's files are left alone")
    check(c.get(f"/api/boards/{n}").json()["folders"] == [] and c.get(f"/api/boards/{b['id']}").json()["folders"] == [gob["id"]], "boards too")

    f = lj["outputs"][0]["path"]; post("/api/delete-output", {"path": f}); check(not os.path.exists(f), "deleting a file")
    post("/api/delete-output", {"path": b["sources"][0]["path"]}, 400); post("/api/delete-output", {"path": T + "/system/queue.json"}, 400); place("move", "/etc/passwd", gob["id"], code=404)
    check(True, "nothing else can be deleted or moved")
    json.load(open(T + "/system/queue.json")); check(True, "saved state is readable")
finally: shutil.rmtree(T, ignore_errors=True)
sys.exit(bool(fails))
