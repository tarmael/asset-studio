"""Tags (app/tags.py) against the real API, in a temporary studio. No GPU or models needed.
Run: python tests/test_tags.py   (needs the app's Python packages and httpx)"""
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
new = lambda name, parent="": post("/api/folders", {"name": name, "parent": parent})
tag = lambda items, add=(), remove=(), code=200: post("/api/assets/tag", {"items": items, "add": list(add), "remove": list(remove)}, code)
tags = lambda **k: c.get("/api/tags", params=k).json()
names = lambda **k: sorted(i["name"] for i in tags(**k)["items"])
try:
    ice = new("Ice"); props = new("Props", ice["id"]); deep = new("Deep", props["id"]); mud = new("Mud")
    a, b, d, u = result("lamp", folder=ice["id"]), result("post", folder=deep["id"]), result("rock", folder=mud["id"]), result("loose")
    P = lambda j: {"path": j["outputs"][0]["path"]}
    r = tag([P(a), P(b), P(d), P(u)], ["  Street   lamp ", "#snow", ""]); check(r == {"changed": 4, "tags": ["snow", "Street lamp"]} and a["outputs"][0]["tags"] == ["snow", "Street lamp"], "tags are tidied up")
    check(tag([P(a)], ["SNOW"])["tags"] == ["snow"] and len(a["outputs"][0]["tags"]) == 2, "capitals make no second tag")
    check(names(folder=ice["id"], tag="Snow") == ["lamp", "post"] == names(folder=deep["id"], tag="snow"), "a project's tag finds things in every folder of it, asked from any of them")
    check(names(folder="unsorted", tag="snow") == ["loose"] and len(names(tag="snow")) == 4 and tags(folder=mud["id"])["tags"] == [{"name": "snow", "count": 1}, {"name": "Street lamp", "count": 1}], "Unsorted, everywhere, and counts")

    bd = post("/api/boards", data={"path": a["outputs"][0]["path"], "folder": props["id"]}); src = bd["sources"][0]["id"]
    tag([{"board": bd["id"]}, {"board": bd["id"], "item": src}], ["snow"]); s = c.get("/api/boards").json()[0]; v = c.get(f"/api/boards/{bd['id']}").json()
    check(s["tags"] == ["snow"] and [x["id"] for x in s["tagged"]] == [src] and not s["shared"] and v["sources"][0]["tags"] == ["snow"], "boards and their pictures can have tags")
    check(len(names(folder=ice["id"], tag="snow")) == 4, "and are found with the rest")
    tag([{"path": v["sources"][0]["path"]}], ["by path"]); check("by path" in c.get(f"/api/boards/{bd['id']}").json()["sources"][0]["tags"], "a board picture by its path, as agents name it")

    post("/api/assets/place", {"items": [P(b)], "action": "move", "folder": mud["id"], "source": deep["id"]}); check(names(folder=mud["id"], tag="snow") == ["post", "rock"], "tags move along")
    e = post("/api/assets/place", {"items": [P(b)], "action": "duplicate", "folder": ice["id"]})["items"][0]["path"]; check("snow" in library.find(e)[1]["tags"], "a duplicate has them too")
    tag([{"path": e}], (), ["snow"]); check("snow" in b["outputs"][0]["tags"], "but as its own")
    e2 = post("/api/assets/place", {"items": [{"board": bd["id"], "item": src}], "action": "duplicate", "folder": mud["id"]})["items"][0]["path"]; check("by path" in library.find(e2)[1]["tags"], "a piece copied off its board keeps them")
    x = post("/api/assets/delete", {"items": [P(a)]})["bin"]; there = lambda: P(a)["path"] in [i.get("path") for i in tags(folder=ice["id"], tag="snow")["items"]] if a["outputs"] else False
    gone = not there(); post("/api/bin/restore", {"ids": x}); check(gone and there(), "through the bin and back")

    tag([P(d)], ["Snow"], ["snow"]); check("Snow" in d["outputs"][0]["tags"] and "snow" not in d["outputs"][0]["tags"], "renaming can change only the capitals")
    tag([P(u)], (), ["snow", "street LAMP"]); check("tags" not in u["outputs"][0], "taking them off")
    before = json.dumps(d["outputs"]); tag([P(d), {"path": "/etc/passwd"}], ["no"], code=404); check(json.dumps(d["outputs"]) == before, "all or nothing")
    tag([P(d)], code=400); tag([P(d)], ["x" * 41], code=400); tag([P(d)], [f"t{i}" for i in range(31)], code=400); tag([{"board": bd["id"], "item": "0" * 10}], ["x"], code=404); check(True, "bad requests")
    d["status"] = "running"; tag([P(d)], ["x"], code=400); d["status"] = "done"; check(True, "not while its job is running")
    can, S.auth.can = S.auth.can, lambda *x: False; d["user"] = "someone"; tag([P(d)], ["x"], code=403); tag([{"board": bd["id"]}], ["x"], code=403); S.auth.can = can; check("x" not in d["outputs"][0]["tags"], "not on other people's things")
    check("Snow" in [t for j in json.load(open(T + "/system/queue.json"))["jobs"] for o in j["outputs"] for t in o.get("tags", [])], "saved")
finally: shutil.rmtree(T, ignore_errors=True)
sys.exit(bool(fails))
