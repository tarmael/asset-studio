"""Uploading models, clean topology, engine exports and the export settings, in a temporary studio. No GPU or AI models needed.
Run: python tests/test_meshes.py   (needs tests/requirements.txt)"""
import io, json, os, re, shutil, subprocess, sys, tempfile, threading, time, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); T = tempfile.mkdtemp(); CFG = T + "/config.json"
shutil.copy(os.path.join(HERE, "..", "config", "config.json"), CFG)
os.environ.update(STUDIO=T, DATA=T + "/system", CONFIG=CFG, GPU_SYSFS="/nonexistent", RETRY_WAIT_SECONDS="0", MODELS_ROOT=T + "/none", PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
os.makedirs(T + "/system"); sys.path.insert(0, os.path.join(HERE, "..", "app"))
import numpy as np, trimesh
from PIL import Image
from fastapi.testclient import TestClient
import server as S, auth, fbx, library, meshes, package3d, remesh, rig, skinned
auth.store(); c = TestClient(S.app, base_url="http://127.0.0.1:8190", client=("127.0.0.1", 5)); fails = []
def check(ok, what): print("ok  " if ok else "FAIL", what, flush=True); fails.extend([] if ok else [what])
def send(method, url, code=200, **kw):
    r = c.request(method, url, **kw)
    if r.status_code != code: check(False, f"{url} -> {r.status_code} {r.text[:300]}")
    return r.json()
post = lambda url, body=None, code=200: send("POST", url, code, json=body or {})
def upload(name, data, code=200, refs=(), **form): return send("POST", "/api/import", code, data=form, files=[("file", (name, data))] + [("refs", r) for r in refs])
def wait(jid, secs=120):
    end = time.time() + secs
    while time.time() < end and S.find(jid)["status"] in ("queued", "running"): time.sleep(0.05)
    return S.find(jid)
def png(col=(200, 40, 40), size=64): b = io.BytesIO(); Image.new("RGB", (size, size), col).save(b, "PNG"); return b.getvalue()

def fbx_nodes(b):
    """[(name, properties, children)] of a binary FBX."""
    import struct, zlib
    def prop(at):
        t = b[at:at + 1]; at += 1; one = {b"C": "?", b"I": "i", b"D": "d", b"L": "q", b"F": "f", b"Y": "h"}
        if t in one: f = "<" + one[t]; return struct.unpack_from(f, b, at)[0], at + struct.calcsize(f)
        if t in b"SR": n = struct.unpack_from("<I", b, at)[0]; return b[at + 4:at + 4 + n], at + 4 + n
        n, enc, size = struct.unpack_from("<III", b, at); raw = b[at + 12:at + 12 + size]; return np.frombuffer(zlib.decompress(raw) if enc else raw, {b"d": "<f8", b"i": "<i4", b"f": "<f4", b"l": "<i8"}[t]), at + 12 + size
    def nodes(at, end):
        out = []
        while at < end:
            stop, n, size = struct.unpack_from("<III", b, at)
            if not stop: break
            ln = b[at + 12]; name = b[at + 13:at + 13 + ln].decode(); q = at + 13 + ln; ps = []
            for _ in range(n): v, q = prop(q); ps.append(v)
            out.append((name, ps, nodes(q, stop) if q < stop else [])); at = stop
        return out
    return nodes(27, len(b) - 160)
def objects(b):
    o = next(n for n in fbx_nodes(b) if n[0] == "Objects")[2]; of = lambda k: [n for n in o if n[0] == k]
    return of, [n[1][1].split(b"\0")[0].decode() for n in of("Model") if n[1][2] == b"Mesh"]
kid = lambda n, k: next(x for x in n[2] if x[0] == k)

def man():
    tube = lambda a, b, r: trimesh.creation.cylinder(r, segment=[a, b], sections=24).subdivide()
    parts = [tube([0, .85, 0], [0, 1.42, 0], .17), trimesh.creation.icosphere(3, .15).apply_translation([0, 1.65, 0]), tube([0, 1.4, 0], [0, 1.55, 0], .06)]
    for s in (1, -1): parts += [tube([s * .12, 1.36, 0], [s * .55, .85, 0], .055), tube([s * .1, .02, 0], [s * .1, .9, 0], .075), tube([s * .1, .04, -.04], [s * .1, .04, .16], .045)]
    return paint(trimesh.util.concatenate(parts))
def paint(m):
    """Red below half its height, blue above, and a little rough."""
    m.merge_vertices(); h = np.ptp(m.bounds, 0)[1]; uv = np.stack([np.arctan2(m.vertices[:, 0], m.vertices[:, 2]) / 2 / np.pi + .5, (m.vertices[:, 1] - m.bounds[0][1]) / h], 1)
    g = np.zeros((128, 128, 3), np.uint8); g[:64] = (40, 40, 200); g[64:] = (200, 40, 40); n = np.zeros((32, 32, 3), np.uint8) + np.array([128, 200, 230], np.uint8)
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(g), normalTexture=Image.fromarray(n), metallicRoughnessTexture=Image.new("RGB", (32, 32), (9, 60, 120)), roughnessFactor=1.0, metallicFactor=1.0)); return m
glb = lambda m: m.export(file_type="glb")
box = lambda: trimesh.creation.box((1, 2, 3))                      # x, y, z

for k in S.STAGE:
    for sub in S.SUBS: os.makedirs(S.sdir(k, sub), exist_ok=True)
threading.Thread(target=S.worker, daemon=True).start()
try:
    f = post("/api/folders", {"name": "Goblin Market"})["id"]; M = man()

    # your own model
    data = glb(M); j = upload("my man.glb", data, folder=f, refs=[("man_front.png", png()), ("b.png", png())], views=",back"); o = j["outputs"][0]
    check(j["status"] == "done" and os.path.dirname(o["path"]) == library.disk(f) and open(o["path"], "rb").read() == data, "a .glb goes in as it is, into the open folder")
    check(o["textured"] and not o.get("rigged") and set(S.refs_for(S.find(j["id"]))) == {"front", "back"} and all(os.path.isfile(p) for p in S.find(j["id"])["inputs"].values()), "with the pictures to texture it from")
    size = lambda r: [round(x, 2) for x in np.ptp(trimesh.load(r["outputs"][0]["path"], force="mesh").bounds, 0)]
    check(size(upload("a.stl", box().export(file_type="stl"), up="z")) == [1, 3, 2], "an .stl with Z up is stood up")
    check(size(upload("a.obj", box().export(file_type="obj"), front="+x")) == [3, 2, 1] and size(upload("a.ply", box().export(file_type="ply"), height="1")) == [0.5, 1, 1.5], "turned to the front, and scaled to a height")
    tri = lambda d: trimesh.Trimesh([[0, 0, 0], [0, .1, 0], [0, .05, 2], [.1, 0, 0]], [[0, 1, 2], [0, 3, 1], [1, 3, 2], [0, 2, 3]], process=False).apply_transform(trimesh.transformations.rotation_matrix(np.radians(d), [0, 1, 0])).export(file_type="stl")
    tip = lambda front, d: (lambda v: v[np.abs(v).max(1).argmax()])(trimesh.load(upload("n.stl", tri(d), front=front)["outputs"][0]["path"], force="mesh").vertices)
    check(all(tip(fr, d)[2] > 1.9 for fr, d in (("+z", 0), ("+x", 90), ("-x", -90), ("-z", 180))), "whichever way it faced, its front ends up at +Z")
    z = io.BytesIO(); obj = trimesh.exchange.obj.export_obj(M, include_texture=True, return_texture=True, mtl_name="m.mtl")
    with zipfile.ZipFile(z, "w") as zf: zf.writestr("man/m.obj", obj[0]); [zf.writestr("man/" + n, d) for n, d in obj[1].items()]
    u = upload("pack.zip", z.getvalue())["outputs"][0]; check(u["textured"], "a .zip with an .obj keeps its texture")
    secret = os.path.join(T, "secret.png"); open(secret, "wb").write(png((1, 2, 3))); evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as zf: zf.writestr("../../out.png", png()); zf.writestr("m.obj", "mtllib m.mtl\nusemtl a\nv 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n"); zf.writestr("m.mtl", f"newmtl a\nmap_Kd {secret}\n")
    r = upload("evil.zip", evil.getvalue())["outputs"][0]; check(not r["textured"] and b"secret" not in open(r["path"], "rb").read(), "a model can't pull in files from elsewhere on the disk")
    before = len(S.state["jobs"]); left = os.listdir(S.sdir("import", "processing"))
    for n, d, say in (("x.fbx", b"Kaydara", "Blender"), ("x.glb", b"nonsense", "can't be read"), ("x.exe", b"MZ", "not a 3D file"), ("x.glb", b"", "empty"), ("x.zip", b"PK", "can't be read")): r = upload(n, d, 400); check(say in r["detail"], f"{n} is refused in words: {r['detail'][:80]}")
    upload("a.stl", tri(0), 400, up="x"); upload("a.stl", tri(0), 400, height="tall"); upload("a.stl", tri(0), 400, refs=[("b.png", png())], views="back"); upload("a.stl", tri(0), 400, refs=[("b.png", b"no")], views="front")
    check(len(S.state["jobs"]) == before and os.listdir(S.sdir("import", "processing")) == left, "and leaves nothing behind")
    chk = post("/api/export/check", {"paths": [o["path"]]})["assets"][0]; check("supplied" in " ".join(chk["why"]), "its licence is yours to check")

    # texturing it
    asked = []; S.run_texture_job, real = (lambda job: asked.append(job)), S.run_texture_job
    bare = upload("bare.stl", tri(0)); p = bare["outputs"][0]["path"]; r = post("/api/texture", {"path": p, "texture": ["project"]}, 400); check("picture" in r["detail"], f"texturing without pictures says what is missing: {r['detail']}")
    send("POST", "/api/import/refs", 200, data={"path": p, "views": "front"}, files=[("refs", ("x.png", png()))]); t = post("/api/texture", {"path": p, "texture": ["project"]}); wait(t["id"])
    check(list(t["inputs"]) == ["front"] and os.path.isfile(S.find(t["id"])["params"]["mesh"]), "with a picture it can be textured")

    # clean topology
    j = wait(post("/api/remesh", {"path": o["path"], "quads": 3000})["id"]); q = (j["outputs"] or [{}])[0]; check(j["status"] == "done", f"clean topology {j['error'] or ''}")
    m = trimesh.load(q["path"], force="mesh"); wv, wf = remesh.weld(m); check(abs(q["quads"] - 3000) < 600 and len(m.faces) == 2 * q["quads"], f"about as many quads as asked: {q['quads']}")
    _, inv = np.unique(np.asarray(m.vertices), axis=0, return_inverse=True); qs, ts = fbx.quads(np.asarray(m.faces), inv.reshape(-1)); check(len(qs) > 0.9 * q["quads"], f"{len(qs)} of them survive the texture's seams")
    check(np.allclose(m.bounds, M.bounds, atol=0.03) and trimesh.Trimesh(wv, wf, process=False).is_winding_consistent, "same size, facing out")
    tex, uv = m.visual.material.baseColorTexture, np.asarray(m.visual.uv); col = remesh.look_up(tex.convert("RGB"), uv[m.faces].mean(1)); y = m.triangles_center[:, 1]; H = M.bounds[1][1] / 2
    check(((col[:, 0] > col[:, 2]) == (y < H))[np.abs(y - H) > 0.08].mean() > 0.98, "the colours are where they were")
    mr = np.asarray(m.visual.material.metallicRoughnessTexture).reshape(-1, 3); check(abs(np.median(mr[:, 1]) - 60) < 3 and abs(np.median(mr[:, 2]) - 120) < 3 and m.visual.material.normalTexture is not None, "so are roughness, metal and the normal map")
    # the points lie on the old surface, nothing is left open, and what the file doesn't say about metal stays as the standard has it
    blob = trimesh.creation.icosphere(4, 1.0); blob.vertices *= [1, .3, 2]; bv, bq, left = remesh.lay(blob, 1500); far = np.abs(np.linalg.norm(bv / [1, .3, 2], axis=1) - 1).max()
    check(far < 0.01 and left == 0 and remesh.count_open(bq) == 0, f"the new points lie on the old surface ({far:.4f}), without holes")
    vv, qq, _ = remesh.close(np.array([[x, y, 0.] for y in range(4) for x in range(4)]), np.array([[y * 4 + x, y * 4 + x + 1, y * 4 + x + 5, y * 4 + x + 4] for y in range(3) for x in range(3) if (x, y) != (1, 1)])); check(remesh.count_open(qq) in (0, 12), "a hole is closed")
    plain = M.copy(); plain.visual.material = trimesh.visual.material.PBRMaterial(baseColorTexture=M.visual.material.baseColorTexture, roughnessFactor=0.9); a_, b_ = os.path.join(T, "p.glb"), os.path.join(T, "p2.glb"); plain.export(a_)
    subprocess.run([sys.executable, S.here("remesh.py"), a_, b_, "--quads", "1000"], stdout=subprocess.DEVNULL, check=True); mt = rig.Glb(b_).j["materials"][0]["pbrMetallicRoughness"]; check(mt.get("metallicFactor", 1) == 1 and abs(mt["roughnessFactor"] - 0.9) < 1e-6, f"the material is as it was: {mt}")
    S.run_texture_job = lambda job: asked.append(job); t = post("/api/texture", {"path": q["path"], "texture": ["project"]}); wait(t["id"]); mesh = trimesh.load(S.find(t["id"])["params"]["mesh"], force="mesh")
    check(set(t["inputs"]) == {"front", "back"} and len(mesh.faces) == 2 * q["quads"] and t["params"]["keep_mesh"], "it can be textured again, from the same pictures")
    check(post("/api/export/check", {"paths": [q["path"]]})["assets"][0]["why"] == chk["why"], "and keeps its licence"); post("/api/remesh", {"path": q["path"], "quads": 5}, 400); post("/api/remesh", {"path": "/etc/passwd"}, 400)

    # one model for an engine
    def export(path, to, code=200, **kw):
        r = post("/api/export/model", {"path": path, "to": to, **kw}, code)
        if code != 200: return r
        b = c.get("/" + r["url"]); assert b.status_code == 200, b.text; return r, b.content if not r["name"].endswith(".zip") else {n.split("/", 1)[1]: zipfile.ZipFile(io.BytesIO(b.content)).read(n) for n in zipfile.ZipFile(io.BytesIO(b.content)).namelist()}
    im = lambda b: np.asarray(Image.open(io.BytesIO(b))).astype(int); src = o["path"]
    r, b = export(src, "glb"); check(b == data and r["name"].endswith(".glb"), "as .glb it is the file itself")
    r, un = export(src, "unity", collision=4); of, names = objects(un["SM_MyMan.fbx"]); check(names == ["SM_MyMan_LOD0", "SM_MyMan_LOD1", "SM_MyMan_LOD2"] and len(objects(un["SM_MyMan_Collision.fbx"])[1]) == 4, f"Unity: an LOD group and collision {names}")
    mask, ms = im(un["T_MyMan_MaskMap.png"]), im(un["T_MyMan_MetallicSmoothness.png"]); check(list(mask[0, 0]) == [120, 255, 0, 195] and list(ms[0, 0]) == [120, 120, 120, 195], f"its maps are packed the Unity way {mask[0, 0]} {ms[0, 0]}")
    r, ue = export(src, "unreal"); of, names = objects(ue["SM_MyMan.fbx"]); check(names == ["SM_MyMan", "UCX_SM_MyMan_00"] and {"SM_MyMan_LOD1.fbx", "SM_MyMan_LOD2.fbx"} <= set(ue), f"Unreal: UCX_ collision, LODs as files {names}")
    check(list(im(ue["T_MyMan_ORM.png"])[0, 0]) == [255, 60, 120] and im(ue["T_MyMan_Normal.png"])[0, 0, 1] == 255 - im(un["T_MyMan_Normal.png"])[0, 0, 1], "ORM, and green flipped in the normal map")
    r, gd = export(src, "godot", collision=2); G = trimesh.load(io.BytesIO(gd if isinstance(gd, bytes) else next(v for k, v in gd.items() if k.endswith(".glb"))), file_type="glb"); check(sum(n.endswith("-convcolonly") for n in G.graph.nodes_geometry) == 2, "Godot: collision it sets up by itself")
    r, fx = export(q["path"], "fbx"); of, names = objects(next(v for k, v in fx.items() if k.endswith(".fbx"))); idx = kid(of("Geometry")[0], "PolygonVertexIndex")[1][0]; ends = np.nonzero(idx < 0)[0]; n4 = (np.diff(np.r_[-1, ends]) == 4).sum()
    check(len(names) == 1 and n4 > 0.9 * q["quads"] and "README.txt" in fx, f"FBX: quads are quads ({n4})")
    # for a 3D printer: millimetres, Z up, standing on the bed, front towards you, closed, and from the full-detail shape when there is one
    r, b = export(src, "stl"); p = trimesh.load(io.BytesIO(b), file_type="stl"); e, x = M.extents, p.extents
    check(r["name"] == "SM_MyMan.stl" and abs(x.max() - 100) < 1e-3 and np.allclose(x / x.max(), e[[0, 2, 1]] / e.max(), atol=1e-3) and abs(p.bounds[0][2]) < 1e-3 and p.volume > 0, f"STL: 100 mm, Z up, on the bed, facing out {x.round(1)}")
    check(len(p.faces) > 0.95 * len(M.faces) and any("no colours" in n for n in r["notes"]), "it has the whole shape and says it has no colours")
    fine = trimesh.load(src, force="mesh").subdivide(); wrong = fine.copy(); wrong.vertices *= [1, 2, 1]; hi = os.path.join(T, "hi_high.glb"); import library; real = library.find(src)[1]; real["high"] = hi
    wrong.export(hi); check(len(trimesh.load(io.BytesIO(export(src, "stl")[1]), file_type="stl").faces) == len(p.faces), "another shape is not taken for its full detail")
    os.remove(hi); fine.export(os.path.join(T, "hi2_high.glb")); real["high"] = os.path.join(T, "hi2_high.glb"); check(len(trimesh.load(io.BytesIO(export(src, "stl")[1]), file_type="stl").faces) > 3 * len(p.faces), "the full detail is used"); del real["high"]
    t0 = time.time(); r2, _ = export(src, "unreal"); check(r2["url"] != r["url"] and time.time() - t0 < 1, "the same export again is ready at once")
    export(src, "maya", 400); export("/etc/passwd", "fbx", 400); export(src, "unity", 400, lods=9); check(c.get("/api/export/model/" + "0" * 32).status_code == 404 and c.get("/api/export/model/..%2f..").status_code == 404, "bad requests are refused")

    # a character
    j = wait(post("/api/rig", {"path": src})["id"]); check(j["status"] == "done", f"it gets bones {j['error'] or ''}"); k = j["outputs"][0]["path"]; g = skinned.read(k)
    p = trimesh.load(io.BytesIO(export(k, "stl")[1]), file_type="stl"); check(abs(p.extents[2] - 100) < 1e-3, f"a character with bones as .stl stands up too {p.extents.round(1)}")
    r, un = export(k, "unity"); of, names = objects(un["SK_MyMan.fbx" if "SK_MyMan.fbx" in un else next(n for n in un if n.endswith(".fbx"))]); bones = [n for n in of("Model") if n[1][2] == b"LimbNode"]
    check(len(names) == 3 and len(bones) == len(g["names"]) and len(of("AnimationStack")) == 4 and sum(d[1][2] == b"Skin" for d in of("Deformer")) == 3, f"its .fbx has bones, 4 clips and weights on every level ({len(bones)} bones)")
    first = [d for d in of("Deformer") if d[1][2] == b"Cluster"]; npts = len(kid(of("Geometry")[0], "Vertices")[1][0]) // 3; total = np.zeros(npts); seen = 0
    for d in first:
        i, w = kid(d, "Indexes")[1][0], kid(d, "Weights")[1][0]
        if seen and i.max(initial=0) >= npts: break
        if total.min() > 0.999: break
        total[i] += w; seen += 1
    check(np.allclose(total, 1, atol=1e-3), "every point is held by its bones")
    # what an engine computes: rest pose from the angles = the pose the weights were made in
    T_, E_, S_ = skinned.split(g["rest"]); R = lambda e: trimesh.transformations.euler_matrix(*np.radians(e), "sxyz"); W = []
    for i, up in enumerate(g["parent"]): L = R(E_[i]); L[:3, :3] *= S_[i]; L[:3, 3] = T_[i]; W.append(L if up is None else W[up] @ L)
    check(np.allclose(W, g["bind"], atol=1e-4), "the angles in it put every bone where it was")
    back = upload("rigged.glb", open(k, "rb").read())["outputs"][0]; check(back["rigged"] and back["clips"] == ["idle", "walk", "run", "wave"], "a rigged .glb keeps its bones and clips when uploaded"); upload("rigged.glb", open(k, "rb").read(), 400, height="2")
    r = post("/api/remesh", {"path": k}, 400); check("bones" in r["detail"], "clean topology after bones is refused, and says why")
    e = wait(post("/api/export", {"paths": [src, k], "engine": "unreal"})["id"]); en = zipfile.ZipFile(e["outputs"][0]["path"]).namelist() if e["outputs"] else []
    check(any(n.endswith("T_MyMan_ORM.png") for n in en) and not any(n.endswith(".glb") for n in en), f"a whole pack for one engine {e['error'] or ''}"); post("/api/export", {"paths": [src], "engine": "cry"}, 400)

    # a texture the model painted all by itself: pale where your picture is dark, and as glossy as glass
    pale, dark = np.array([[118, 90, 158], [120, 215, 245]], np.uint8), np.array([[62, 44, 88], [60, 190, 235]], np.uint8); rows = lambda two: np.repeat(np.repeat(two, [96, 32], 0)[:, None], 128, 1)
    noise = np.random.default_rng(0).integers(-6, 7, (128, 128, 1)); tex = (rows(pale) + noise).clip(0, 255).astype(np.uint8); d_ = os.path.join(T, "m"); os.makedirs(d_)
    cut_ = np.zeros((160, 160, 4), np.uint8); cut_[16:144, 16:144, :3] = (rows(dark) + noise).clip(0, 255); cut_[16:144, 16:144, 3] = 255; Image.fromarray(cut_).save(d_ + "/front.png")
    flat = trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2], [0, 2, 3]], process=False); flat.visual = trimesh.visual.TextureVisuals(uv=[[0, 0], [1, 0], [1, 1], [0, 1]], material=trimesh.visual.material.PBRMaterial(
        baseColorTexture=Image.fromarray(tex), metallicRoughnessTexture=Image.new("RGB", (32, 32), (255, 15, 90)))); flat.export(d_ + "/flat.glb"); open(d_ + "/r.glb", "wb").write(open(d_ + "/flat.glb", "rb").read())
    def finished(texture, tune=None):
        job = {"id": "x", "name": "flat", "log": [], "status": "running", "stage": "", "progress": None, "dir": d_, "kind": "3d", "inputs": {"image": d_ + "/front.png"}, "params": {"tune": tune or {}}, "outputs": [{"type": "model", "path": d_ + "/flat.glb", "method": texture}]}
        S.finish_models(job); z = trimesh.load(job["outputs"][0]["final"], force="mesh").visual.material; b = np.asarray(z.baseColorTexture.convert("RGB")).astype(int)
        return b[10:86].mean((0, 1)), b[104:].mean((0, 1)), np.asarray(z.metallicRoughnessTexture)[0, 0]
    a_, b_, mr = finished("hunyuan21-own"); check(np.abs(a_ - dark[0]).max() < 14 and np.abs(b_ - dark[1]).max() < 14, f"a texture painted by the model alone gets your picture's darks and colours {a_.round()} {b_.round()}")
    check(mr[1] == 89 and mr[2] == 90, f"and isn't glossier than allowed; its metal stays {mr}")
    a_, _, mr = finished("hunyuan21-own", {"m2t": {"hunyuan21-own": {"color_match": False}}, "finish": {"least_roughness": 0}}); check(np.abs(a_ - pale[0]).max() < 4 and mr[1] == 15, f"both can be switched off {a_.round()} {mr}")
    check(np.abs(finished("hunyuan21")[0] - pale[0]).max() < 4, "a texture that already has your picture in it is left alone")

    # the page finds every script it asks for
    check(all(c.get("/" + x).status_code == 200 for x in re.findall(r'<script src="([\w.]+)"', c.get("/").text)), "every script of the page is served")

    # your default
    me = c.get("/api/me").json(); check(me["prefs"] == {"export": "glb", "lods": 2, "collision": 1} and list(me["exports"]) == ["glb", "fbx", "unity", "unreal", "godot", "stl"], "out of the box Export gives the .glb")
    send("PUT", "/api/me/prefs", json={"export": "unreal"}); send("PUT", "/api/me/prefs", json={"lods": 1}); r, ue = export(src, ""); check(r["to"] == "unreal" and "SM_MyMan_LOD2.fbx" not in ue and "SM_MyMan_LOD1.fbx" in ue, "a changed default is what Export makes")
    send("PUT", "/api/me/prefs", 400, json={"export": "cry"}); send("PUT", "/api/me/prefs", 400, json={"lods": 9})
    check(json.load(open(os.path.join(T, "system", "auth.json")))["users"]["studio"]["prefs"] == {"export": "unreal", "lods": 1} and c.get("/api/state").json()["me"]["prefs"]["export"] == "unreal", "it is kept with the user")
finally: S.run_texture_job = locals().get("real", S.run_texture_job); shutil.rmtree(T, ignore_errors=True)
print(f"\n{len(fails)} failed" if fails else "\nall ok"); sys.exit(bool(fails))
