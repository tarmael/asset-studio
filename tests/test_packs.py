"""Asset packs, LODs, collision, FBX, rigging, styles, batches, download links and storage, in a temporary studio.
No GPU or AI models needed: the finished models are made here. Run: python tests/test_packs.py   (needs the app's
Python packages, httpx, pymeshlab)"""
import io, json, os, re, shutil, struct, sys, tempfile, threading, time, urllib.parse, zipfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp(); CFG = T + "/config.json"
shutil.copy(os.path.join(HERE, "..", "config", "config.json"), CFG)
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=CFG, GPU_SYSFS="/nonexistent", RETRY_WAIT_SECONDS="0", MODELS_ROOT=T + "/none",
                  PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
os.makedirs(T + "/system"); sys.path.insert(0, os.path.join(HERE, "..", "app"))
import numpy as np, trimesh
from PIL import Image
from fastapi.testclient import TestClient
import server as S, auth, library, packs, rig
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5)); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what, flush=True); fails.extend([] if ok else [what])
def post(url, body=None, code=200):
    r = c.post(url, json=body or {})
    if r.status_code != code: check(False, f"{url} -> {r.status_code} {r.text[:200]}")
    return r.json()
def wait(jid, secs=60):
    end = time.time() + secs
    while time.time() < end:
        j = S.find(jid)
        if j["status"] not in ("queued", "running"): return j
        time.sleep(0.05)
    return S.find(jid)

def man():
    """A simple character: UVs, a colour texture and a normal map."""
    tube = lambda a, b, r: trimesh.creation.cylinder(r, segment=[a, b], sections=24).subdivide()
    parts = [tube([0, .85, 0], [0, 1.42, 0], .17), trimesh.creation.icosphere(3, .15).apply_translation([0, 1.65, 0]), tube([0, 1.4, 0], [0, 1.55, 0], .06)]
    for s in (1, -1): parts += [tube([s * .12, 1.36, 0], [s * .55, .85, 0], .055), tube([s * .1, .02, 0], [s * .1, .9, 0], .075), tube([s * .1, .04, -.04], [s * .1, .04, .16], .045)]
    m = trimesh.util.concatenate(parts); m.merge_vertices(); uv = np.stack([np.arctan2(m.vertices[:, 0], m.vertices[:, 2]) / 2 / np.pi + .5, m.vertices[:, 1] / 1.8], 1)
    g = np.zeros((128, 128, 3), np.uint8); g[:64] = (200, 40, 40); g[64:] = (40, 40, 200)
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(g), normalTexture=Image.new("RGB", (32, 32), (128, 128, 255)))); return m
def finished(kind, name, outs, folder=None, parent=None, inputs=None, params=None, **more):
    """A finished job put in the library the way the worker does it. outs: [(file name, fn(path), output fields)]"""
    with S.lock:                                  # (before the worker takes it)
        jn, d = S.new_project(kind, name); j = S.add_job(kind, jn, params or {"prompt": "p"}, inputs, folder=d, place=folder, parent=parent); j["user"] = "studio"; j["status"] = "running"; j.update(more)
    for f, make, o in outs: p = os.path.join(d, f); make(p); j["outputs"].append({"path": p, "seconds": 1, **o})
    S.finish_project(j, "done", None); j["status"] = "done"; return j
red = lambda p: Image.new("RGB", (64, 64), "red").save(p)

def fbx_tree(b):
    """Reads a binary FBX back: [(name, properties, children)]"""
    def prop(at):
        t = b[at:at + 1]; at += 1
        if t in b"CIDLFY": n = {b"C": 1, b"I": 4, b"D": 8, b"L": 8, b"F": 4, b"Y": 2}[t]; return struct.unpack("<" + {b"C": "?", b"I": "i", b"D": "d", b"L": "q", b"F": "f", b"Y": "h"}[t], b[at:at + n])[0], at + n
        if t in b"SR": n = struct.unpack("<I", b[at:at + 4])[0]; return b[at + 4:at + 4 + n], at + 4 + n
        n, enc, size = struct.unpack("<III", b[at:at + 12]); raw = b[at + 12:at + 12 + size]; return np.frombuffer(zlib.decompress(raw) if enc else raw, {b"d": "<f8", b"i": "<i4"}[t]), at + 12 + size
    def nodes(at, end):
        out = []
        while at < end:
            stop, n, size = struct.unpack("<III", b[at:at + 12])
            if not stop: break
            ln = b[at + 12]; name = b[at + 13:at + 13 + ln].decode(); q = at + 13 + ln; first = q; ps = []
            for _ in range(n): v, q = prop(q); ps.append(v)
            assert q - first == size; out.append((name, ps, nodes(q, stop) if q < stop else [])); at = stop
        return out
    assert b.startswith(b"Kaydara FBX Binary"); return nodes(27, len(b) - 160)

for k in S.STAGE:
    for sub in S.SUBS: os.makedirs(S.sdir(k, sub), exist_ok=True)
S.run_t2i = lambda job: None
threading.Thread(target=S.worker, daemon=True).start()
try:
    f = post("/api/folders", {"name": "Goblin Market"}); other = post("/api/folders", {"name": "Other"}); M = man()
    pic = finished("t2i", "tin-man", [("tin-man_klein_123456.png", red, {"type": "image", "model": "klein", "seed": 123456, "meta": {"prompt": "a tin man"}})], f["id"])
    own = finished("3d", "photo", [("photo.glb", M.export, {"type": "model", "shape": "triposg"})], f["id"], inputs={"image": "/x.png"})
    mdl = finished("3d", "tin-man_klein_123456", [("tin-man_klein_123456.glb", M.export, {"type": "model", "shape": "triposg"}), ("tin-man_klein_123456_hunyuan.glb", M.export, {"type": "model", "method": "hunyuan"})], f["id"], parent=pic["id"])
    finished("material", "mossy-stone", [(f"mossy-stone_klein_{m}.png", red, {"type": "image", "model": "klein", "map": m}) for m in ("basecolor", "normal")] +
             [("mossy-stone_klein_preview.glb", M.export, {"type": "model", "model": "klein", "material": True})], f["id"])
    snd = finished("audio", "growl", [("growl_7.wav", lambda p: open(p, "wb").write(b"RIFF" + b"\0" * 999), {"type": "audio", "model": "stable-audio", "seed": 7})], f["id"])
    nc = finished("t2i", "banner", [("banner_qwen_5.png", red, {"type": "image", "model": "qwen", "seed": 5})], f["id"])

    # licences
    r = post("/api/export/check", {"folder": f["id"]}); by = {os.path.basename(a["path"]): a for a in r["assets"]}
    check(by["tin-man_klein_123456.png"]["sell"] == "yes", "a klein picture may be sold")
    h = by["tin-man_klein_123456_hunyuan.glb"]; check(h["sell"] == "limited" and len(h["models"]) == 3 and h["why"], f"a textured model counts the picture, shape and texture models: {h['models']}")
    check(by["photo.glb"]["sell"] == "yes" and "supplied" in by["photo.glb"]["why"][-1], "a model from your own picture says to check that")
    check(by["banner_qwen_5.png"]["sell"] == "no" and r["sell"] == "no", "a Qwen picture may not, and that decides for the pack")
    check(not any("preview" in n for n in by) and len(by) == 8, f"material previews stay out: {len(by)}")
    dup = post("/api/assets/place", {"items": [{"path": mdl["outputs"][1]["path"]}], "action": "duplicate", "folder": other["id"]})["items"][0]["path"]
    r = post("/api/export/check", {"paths": [dup]})["assets"][0]; check(r["sell"] == "limited" and len(r["models"]) == 3, f"a duplicate keeps its licences: {r['models']}")
    tmp = finished("t2i", "gone", [("gone_qwen_1.png", red, {"type": "image", "model": "qwen", "seed": 1})]); kid = finished("3d", "gone_qwen_1", [("gone_qwen_1.glb", M.export, {"type": "model", "shape": "triposg"})], parent=tmp["id"])
    post("/api/delete-output", {"path": tmp["outputs"][0]["path"]}); check(post("/api/export/check", {"paths": [kid["outputs"][0]["path"]]})["assets"][0]["sell"] == "no", "deleting the picture doesn't clear the licence of the model made from it")

    # a pack
    t0 = time.time(); j = wait(post("/api/export", {"folder": f["id"], "name": "Goblin Pack", "lods": 2, "collision": 4, "sellable_only": True})["id"], 90)
    check(j["status"] == "done", f"the pack is made ({time.time() - t0:.0f}s) {j['error'] or ''}"); o = j["outputs"][0]
    check(o["type"] == "pack" and os.path.dirname(o["path"]) == library.disk(f["id"]) and not os.path.exists(j["dir"] + "/pack"), "it lands in the folder it was made from")
    z = zipfile.ZipFile(o["path"]); names = z.namelist(); mf = json.loads(z.read("Goblin-Pack/manifest.json"))
    for want in ("Models/SM_TinMan/SM_TinMan.glb", "Models/SM_TinMan/SM_TinMan_LOD1.glb", "Models/SM_TinMan/SM_TinMan_LOD2.glb", "Models/SM_TinMan/UCX_SM_TinMan.glb", "Models/SM_TinMan/SM_TinMan.fbx", "Models/SM_TinMan/T_TinMan_BaseColor.png",
                 "Models/SM_TinMan_02/SM_TinMan_02.glb", "Images/TinMan.png", "Materials/MAT_MossyStone/T_MossyStone_BaseColor.png", "Materials/MAT_MossyStone/T_MossyStone_Normal.png", "Audio/A_Growl.wav", "Thumbnails/SM_TinMan.png", "LICENCES.txt"):
        if "Goblin-Pack/" + want not in names: check(False, f"{want} is in the pack: {names}")
    check(o["left_out"] == 1 and mf["left_out"] == ["banner_qwen_5.png"] and mf["licence"] == "limited", "what may not be sold is left out, and said")
    import hashlib; check(all(hashlib.sha256(z.read("Goblin-Pack/" + x["path"])).hexdigest() == x["sha256"] for a in mf["assets"] for x in a["files"]), "the manifest's checksums are right")
    txt = z.read("Goblin-Pack/LICENCES.txt").decode(); check("banner_qwen_5.png" in txt and "hunyuan" in txt and "supplied" in txt, "LICENCES.txt names models, limits and what to check")
    a = next(a for a in mf["assets"] if a["name"] == "SM_TinMan"); check(a["faces"] == len(M.faces) and [round(x * 2 ** (i + 1) / a["faces"], 1) for i, x in enumerate(a["lods"])] == [1, 1] and len(a["collision"]) == 4 and max(a["collision"]) <= 64, f"half the faces per level, 4 collision shapes: {a['lods']} {a['collision']}")
    get = lambda n: trimesh.load(io.BytesIO(z.read("Goblin-Pack/Models/SM_TinMan/" + n)), file_type="glb", force="mesh")
    l2 = get("SM_TinMan_LOD2.glb"); check(np.allclose(l2.bounds, M.bounds, atol=0.02) and l2.visual.material.baseColorTexture is not None, "a level of detail keeps its size and texture")
    err = np.abs(l2.visual.uv[:, 1] - l2.vertices[:, 1] / 1.8); check(np.quantile(err, 0.95) < 0.03, f"and its texture stays in place ({np.quantile(err, 0.95):.3f})")
    check(all(h.is_convex for h in trimesh.load(io.BytesIO(z.read("Goblin-Pack/Models/SM_TinMan/UCX_SM_TinMan.glb")), file_type="glb").geometry.values()), "collision shapes are convex")
    tree = {n[0]: n for n in fbx_tree(z.read("Goblin-Pack/Models/SM_TinMan/SM_TinMan.fbx"))}; objs = tree["Objects"][2]; mods = [n[1][1].split(b"\0")[0].decode() for n in objs if n[0] == "Model"]
    check(mods[:3] == ["SM_TinMan_LOD0", "SM_TinMan_LOD1", "SM_TinMan_LOD2"] and mods[3] == "UCX_SM_TinMan_LOD0_00" and len(mods) == 7, f"the .fbx holds them all: {mods}")
    g = next(n for n in objs if n[0] == "Geometry"); v = next(k for k in g[2] if k[0] == "Vertices")[1][0].reshape(-1, 3); check(np.allclose(v.max(0) / 100, M.bounds[1], atol=1e-4) and sum(n[0] == "Video" for n in objs) == 2, "in centimetres, with its textures inside")
    r = post("/api/export", {"paths": [nc["outputs"][0]["path"]], "sellable_only": True}, 400); check("sold" in r["detail"], "a pack with nothing sellable is refused")
    post("/api/export", {"paths": ["/etc/passwd"]}, 404); post("/api/export", {"folder": f["id"], "lods": 9}, 400); post("/api/export", {}, 400); check(True, "bad requests are refused")

    # bones
    j = wait(post("/api/rig", {"path": mdl["outputs"][1]["path"]})["id"]); check(j["status"] == "done", f"a character gets bones {j['error'] or ''}"); o = j["outputs"][0]
    check(o["rigged"] and o["clips"] == ["idle", "walk", "run", "wave"] and os.path.isfile(o["preview"]) and "done" in o["preview"].split(os.sep), "with clips and a preview")
    G = rig.Glb(o["path"]); at = G.j["meshes"][0]["primitives"][0]["attributes"]; W = G.read(at["WEIGHTS_0"]); check(np.allclose(W.sum(1), 1, atol=1e-5) and G.read(at["JOINTS_0"]).max() < len(rig.NAMES) and len(G.j["skins"][0]["joints"]) == 21, "every point is fully weighted")
    P = G.read(at["POSITION"]); J, notes, H = rig.fit(np.asarray(M.vertices), np.asarray(M.faces)); C = rig.clips(J, H); k = G.read(at["JOINTS_0"]); d = lambda i, name="walk": rig.posed(P, k, W, J, C[name], i) - P
    foot = (P[:, 1] < 0.1) & (P[:, 0] > 0.03); check(d(6)[foot, 2].mean() * d(18)[foot, 2].mean() < 0 and np.abs(d(6)[foot, 2]).mean() > 0.1, "walking swings the legs forward and back")
    knee = J["LeftLowerLeg"]; check(abs(knee[1] - 0.45) < 0.1 and abs(J["LeftUpperArm"][1] - 1.3) < 0.1 and abs(J["LeftHand"][0] - 0.47) < 0.06, "joints are where they belong")
    check(G.j["materials"] and len(G.j["images"]) == 2, "textures are kept")
    r = post("/api/texture", {"path": o["path"], "texture": ["project"]}, 400); check("bones" in r["detail"], "texturing it afterwards is refused, and says why")
    r = post("/api/export/check", {"paths": [o["path"]]})["assets"][0]; check(r["sell"] == "limited" and len(r["models"]) == 3, "a rigged model keeps its licences")
    old = o["path"]; post("/api/assets/place", {"items": [{"path": mdl["outputs"][1]["path"]}], "action": "move", "folder": other["id"], "source": f["id"]}); check(j["params"]["from"] == mdl["outputs"][1]["path"], "moving the original doesn't break the link")
    e = wait(post("/api/export", {"paths": [o["path"]]})["id"]); en = zipfile.ZipFile(e["outputs"][0]["path"]).namelist() if e["outputs"] else []
    check(any(n.endswith("SK_TinMan/SK_TinMan.glb") for n in en) and any(n.endswith("SK_TinMan.fbx") for n in en) and any(n.endswith("SK_TinMan_LOD1.glb") for n in en), "in a pack it is SK_, with its .fbx and LODs")
    fix = wait(post("/api/rig", {"path": o["path"], "joints": {"LeftHand": [0.5, 0.92, 0.0]}})["id"]); check(fix["status"] == "done" and fix["outputs"][0]["joints"]["LeftHand"] == [0.5, 0.92, 0.0], f"a joint can be corrected {fix['error'] or ''}")
    egg = finished("3d", "egg", [("egg.glb", lambda p: shutil.copy(os.path.join(HERE, "models", "test_egg.glb"), p), {"type": "model", "shape": "triposg"})], f["id"])
    j = wait(post("/api/rig", {"path": egg["outputs"][0]["path"]})["id"]); check(j["status"] == "failed" and not j.get("retries") and "Traceback" not in j["error"], f"an egg is refused in words, once: {j['error']}")

    # links
    u = post("/api/link", {"path": pic["outputs"][0]["path"]})["url"]; out = TestClient(S.app, base_url="http://studio.example", client=("8.8.8.8", 5))
    check(out.get(u).status_code == 200 and out.head(u).status_code == 200, "a link works without signing in")
    check(out.get(re.sub("path=[^&]*", lambda m: "path=" + urllib.parse.quote(CFG), u)).status_code == 403 and out.get(re.sub(r"exp=\d+", "exp=99999999999", u)).status_code == 403 and out.get(u.split("&exp")[0]).status_code == 401, "but only for that file and time")
    check(not S.link_ok("/x", "1", S.link_sig("/x", "1")), "not after it has expired"); post("/api/link", {"path": T + "/system/auth.json"}, 404); check(out.post("/api/link", json={"path": "/x"}).status_code == 401, "and only for files you may read")

    # styles and batches
    s = c.get("/api/state").json()["styles"]; check({"low-poly", "hand-painted"} <= set(s), "style presets are listed")
    j = post("/api/t2i", {"prompt": "a wooden chest", "style": "low-poly"}); p = j["params"]; check(p["style"] == "low-poly" and p["prompt"].startswith("a wooden chest. Low-poly") and j["name"] == "a-wooden-chest", f"a style is added to the prompt: {p['prompt'][:60]}...")
    post("/api/t2i", {"prompt": "x", "style": "nope"}, 400); check(S.parse_prompt_file("style: toon\n---\na frog")["style"] == "toon", "also in a prompt file")
    b = post("/api/batch", {"prompts": ["a chest", {"prompt": "a barrel", "name": "Barrel", "seed": 9}, "  ", "a crate"], "style": "toon", "count": 2, "folder": f["id"]})["jobs"]
    check([x["name"] for x in b] == ["a-chest", "Barrel", "a-crate"] and all(x["params"]["style"] == "toon" and x["params"]["count"] == 2 and x["folder"] == f["id"] for x in b) and b[1]["params"]["seed"] == 9, "a batch makes one job per prompt")
    n = len(S.state["jobs"]); post("/api/batch", {"prompts": ["a", {"prompt": "b", "style": "nope"}]}, 400); check(len(S.state["jobs"]) == n, "a mistake in a batch queues nothing")
    cfg = json.load(open(CFG)); cfg["styles"] = {"profiles": {"x": {"prompt": 5}}}; check(any("styles.x" in e for e in S.check_config(cfg)), "a broken style is refused in Settings")

    # storage
    r = c.get("/api/storage").json(); check(r["leftovers"] == [], f"nothing in use counts as left over: {r['leftovers']}"); kept = snd["dir"]
    p = nc["outputs"][0]["path"]; post("/api/delete-output", {"path": p}); post("/api/clear-finished"); check(os.path.relpath(nc["dir"], T) not in c.get("/api/storage").json()["leftovers"], "a result in the bin keeps its working folder"); post("/api/bin/delete", {"all": True}); r = c.get("/api/storage").json(); check(os.path.relpath(nc["dir"], T) in r["leftovers"] and os.path.relpath(kept, T) not in r["leftovers"], f"a deleted result's working folder does: {r['leftovers']}")
    lib = {os.path.join(a, x) for a, _, b in os.walk(T + "/library") for x in b}; r = post("/api/storage/clean"); check(r["deleted"] >= 1 and not os.path.exists(nc["dir"]) and os.path.isdir(kept) and lib == {os.path.join(a, x) for a, _, b in os.walk(T + "/library") for x in b}, "cleaning removes it and nothing else")
finally: shutil.rmtree(T, ignore_errors=True)
print("\nFAILED: " + "; ".join(fails) if fails else "\nall good", flush=True); os._exit(bool(fails))
