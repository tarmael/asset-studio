"""Your own models in, clean topology, and one finished model out for an engine.

Uploading and exporting use the CPU for seconds, so they don't wait in the queue behind the graphics card. Clean topology is a job.
Exports are kept in system/cache/exports/ for a while, so asking for the same one again is instant.
"""
import hashlib, importlib.util, json, os, re, shutil, subprocess, sys, threading, uuid, zipfile
from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
import auth, library, packs
from engines import ENGINES

S = None                       # server.py
MOST = int(os.environ.get("UPLOAD_MB", "500")) << 20
KEEP = 20                      # exports kept
PREFS = {"export": "glb", "lods": 2, "collision": 1}
one = threading.Semaphore(1)   # one helper at a time: they use every core
VIEWS = ("front", "back", "left", "right")

def can_remesh(): return importlib.util.find_spec("pyinstantmeshes") is not None

def exports(): return {k: {"name": n, "description": d} for k, (n, d) in ENGINES.items()}

def prefs(name=None):
    """What a user chose under Settings -> My account, with the built-in values for the rest."""
    p = (auth.store()["users"].get(name or auth.current.get() or "") or {}).get("prefs") or {}; out = PREFS | {k: p[k] for k in PREFS if k in p}
    return out if out["export"] in ENGINES else out | {"export": PREFS["export"]}

def helper(*cmd, tag, secs=600):
    """Runs one of the app's CPU scripts and returns what it said after `tag`; what it refuses comes back as a 400."""
    with one:
        p = subprocess.Popen([sys.executable, *map(str, cmd)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", start_new_session=True)
        try: out, _ = p.communicate(timeout=secs)
        except subprocess.TimeoutExpired: S.plat.kill_tree(p, force=True); p.wait(); raise HTTPException(400, f"this took longer than {secs // 60} minutes and was stopped")
    lines = [l for l in out.splitlines() if l.strip() and not l.startswith("@@")]
    if p.returncode == S.REFUSED: raise HTTPException(400, lines[-1] if lines else "this file can't be used")
    if p.returncode: S.log(f"{os.path.basename(str(cmd[0]))} failed ({p.returncode}): " + " | ".join(lines[-6:])); raise HTTPException(500, f"{os.path.basename(str(cmd[0]))} failed: {lines[-1][:200] if lines else p.returncode}")
    return next((json.loads(l[len(tag):]) for l in lines if l.startswith(tag)), {})

def save_pictures(d, name, refs, views):
    """Reference pictures next to a model: {view: path}."""
    vs = [v.strip().lower() for v in views.split(",")] if views.strip() else []; out = {}; refs = [f for f in refs if f.filename]
    for i, f in enumerate(refs):
        v = vs[i] if i < len(vs) and vs[i] else S.view_of(f.filename or "")[1] or ("front" if len(refs) == 1 else None); ext = os.path.splitext(f.filename or "")[1].lower()
        if v not in VIEWS: raise HTTPException(400, f"{f.filename}: say which side it shows (front, back, left or right)")
        if v in out: raise HTTPException(400, f"two pictures for the {v}")
        if ext not in S.IMG_EXT: raise HTTPException(400, f"{f.filename}: not a picture the studio knows")
        out[v] = os.path.join(d, f"{name}_{v}{ext}")
        with open(out[v], "wb") as o: shutil.copyfileobj(f.file, o)
        try:
            from PIL import Image
            with Image.open(out[v]) as im: im.verify()
        except Exception: raise HTTPException(400, f"{f.filename} can't be read as a picture")
    if out and "front" not in out: raise HTTPException(400, "the front picture is needed; the others are optional")
    return out

def filed(kind, name, d, params, inputs, output, place):
    """A job that is already done, with its file in the library."""
    with S.lock:                                               # (before the worker can take it)
        j = S.add_job(kind, name, params, inputs, folder=d, place=place); j.update(status="running", started=S.now()); j["outputs"].append(output)
        S.finish_project(j, "done", None); j.update(status="done", finished=S.now()); S.save()
    return j

class RemeshReq(BaseModel):
    path: str                            # a finished model without bones
    quads: int = 10000
    front: bool = False
    folder: str = ""

class ModelExport(BaseModel):
    path: str
    to: str = ""                         # glb | fbx | unity | unreal | godot; empty: the user's default
    lods: int | None = None              # extra levels of detail, 0-4
    collision: int | None = None         # collision shapes, 0-16

class PrefsReq(BaseModel):
    export: str | None = None
    lods: int | None = None
    collision: int | None = None

def in_range(lods, collision):
    if not 0 <= lods <= 4 or not 0 <= collision <= 16: raise HTTPException(400, "lods goes from 0 to 4, collision from 0 to 16")

def run_remesh(job):
    import time
    p = job["params"]; out = os.path.join(job["dir"], job["name"] + ".glb"); lf = os.path.join(job["dir"], job["name"] + ".log"); t0 = time.time()
    S.set_stage(job, "clean topology"); rc = S.run_logged(job, ["python", S.here("remesh.py"), p["source"], out, "--quads", str(p["quads"])], lf)
    if job.get("cancel"): return
    if rc: raise RuntimeError(job["log"][-1] if rc == S.REFUSED and job["log"] else f"clean topology failed (exit {rc})")
    with open(lf, encoding="utf-8") as f: info = next((json.loads(l[7:]) for l in f if l.startswith("REMESH {")), {})
    p["mesh"] = os.path.splitext(out)[0] + "_bare.glb"           # what texturing it again starts from
    o = {"type": "model", "path": out, "quads": info.get("quads"), "notes": info.get("notes") or [], "seconds": round(time.time() - t0)} | p.get("was", {})
    with S.lock: job["outputs"].append(o); S.save()

def mount(app, server):
    global S; S = server

    @app.post("/api/import")
    def import_model(file: UploadFile = File(...), refs: list[UploadFile] = File([]), views: str = Form(""), name: str = Form(""),
                     up: str = Form("y"), front: str = Form("+z"), height: str = Form(""), folder: str = Form("")):
        """Your own model into the library: .glb, .gltf, .obj, .stl, .ply, .off, .3mf, or a .zip with one and its textures.
        refs: pictures of it, for texturing (views: which side each shows, comma separated). up: y or z. front: +z, -z, +x or -x.
        height: metres, empty = as it is."""
        S.require("gen.3d.mesh"); place = library.check(folder)
        if up not in ("y", "z") or front not in ("+z", "-z", "+x", "-x"): raise HTTPException(400, "up is y or z; front is +z, -z, +x or -x")
        try: h = float(height) if height.strip() else 0.0
        except ValueError: raise HTTPException(400, "height is a number of metres")
        if not 0 <= h <= 10000: raise HTTPException(400, "height is a number of metres")
        fn = S.safe_name(file.filename or "model.glb", "model.glb"); stem, ext = os.path.splitext(fn); ext = ext.lower(); jn, d = S.new_project("import", name.strip() or stem)
        try:
            src = os.path.join(d, "upload" + re.sub(r"[^.a-z0-9]", "", ext)); n = 0
            with open(src, "wb") as o:
                while b := file.file.read(1 << 20):
                    n += len(b)
                    if n > MOST: raise HTTPException(413, f"that file is over {MOST >> 20} MB")
                    o.write(b)
            if not n: raise HTTPException(400, "that file is empty")
            pics = save_pictures(d, jn, refs, views); out = os.path.join(d, jn + ".glb")
            info = helper(S.here("importmesh.py"), src, out, "--up", up, f"--front={front}", "--height", h, tag="IMPORT "); os.remove(src)
        except BaseException: shutil.rmtree(d, ignore_errors=True); raise
        o = {"type": "model", "path": out, "uploaded": True, "faces": info.get("faces"), "textured": info.get("textured"), "notes": info.get("notes") or []} | ({"rigged": True, "clips": info.get("clips") or []} if info.get("rigged") else {})
        return filed("import", jn, d, {"file": file.filename}, pics, o, place)

    @app.post("/api/import/refs")
    def import_refs(path: str = Form(...), refs: list[UploadFile] = File(...), views: str = Form("")):
        """Pictures for texturing a model you uploaded. They replace the ones it had."""
        with S.lock: j, _ = library.find(path)
        if j["kind"] not in ("import", "remesh"): raise HTTPException(400, "only for models you uploaded: others have the pictures they were made from")
        if not S.may_touch(j): raise HTTPException(403, "not your model (needs Queue manager)")
        if not j.get("dir") or not os.path.isdir(j["dir"]): raise HTTPException(400, "this model's working folder is gone: upload it again")
        got = save_pictures(j["dir"], f"{j['name']}_{uuid.uuid4().hex[:6]}", refs, views)
        with S.lock: j["inputs"] = got; S.save()
        return {"path": path, "views": sorted(got)}

    @app.post("/api/remesh")
    def remesh(r: RemeshReq):
        """Clean topology: the model again as an even grid of quads, with its texture carried over. A new model, the old one is kept."""
        S.require("gen.3d.mesh")
        if not can_remesh(): raise HTTPException(409, "clean topology needs a part this install doesn't have yet: rebuild the image, or run the installer again")
        if not 200 <= r.quads <= 50000: raise HTTPException(400, "quads goes from 200 to 50000")
        if not S.readable(r.path) or not r.path.endswith(".glb") or not os.path.isfile(r.path): raise HTTPException(400, "not a finished model")
        with S.lock: j, o = library.find(r.path)
        if o.get("material"): raise HTTPException(400, "that is a material preview, not a model")
        if o.get("rigged"): raise HTTPException(400, "this model has bones: clean up the one it was made from, then add bones to that")
        place = library.where(r.folder, r.path); jn, d = S.new_project("remesh", os.path.splitext(os.path.basename(r.path))[0] + "_quads")
        mesh = S.transfer(r.path, os.path.join(d, jn + "_source.glb"), why="model to clean up")
        try: pics = {v: f for v, f in S.refs_for(j).items() if os.path.isfile(f)}
        except KeyError: pics = {}
        pics = {v: S.transfer(f, os.path.join(d, f"{jn}_{v}{os.path.splitext(f)[1]}"), why=f"{v} reference picture") for v, f in pics.items()}
        was = {k: o[k] for k in ("method", "shape", "uploaded", "textured") if o.get(k)}
        return S.add_job("remesh", jn, {"source": mesh, "from": r.path, "quads": r.quads, "was": was}, pics, front=r.front and auth.can("queue"), parent=j["id"], folder=d, place=place)

    root = lambda: os.path.join(S.DATA, "cache", "exports")
    code = hashlib.sha256(b"".join(open(S.here(f), "rb").read() for f in ("package3d.py", "fbx.py", "skinned.py", "rig.py"))).hexdigest()

    @app.post("/api/export/model")
    def export_model(r: ModelExport):
        """One finished model, ready for an engine. Returns the address to download it from: a .zip, or a single .glb or .stl."""
        mine = prefs(); to = r.to or mine["export"]; lods, coll = (mine[k] if x is None else x for k, x in (("lods", r.lods), ("collision", r.collision)))
        if to not in ENGINES: raise HTTPException(400, f"no export type named {to} (have: {', '.join(ENGINES)})")
        in_range(lods, coll)
        if not S.readable(r.path) or not r.path.endswith(".glb") or not os.path.isfile(r.path): raise HTTPException(400, "not a finished model")
        with S.lock: j, o = library.find(r.path); lic = packs.licence_of(j, o, S.state["jobs"], S.config())
        answer = {"to": to, "sell": lic["sell"], "notes": []}
        if to == "glb": return answer | {"url": "file?path=" + S.urllib.parse.quote(r.path), "name": os.path.basename(r.path), "bytes": os.path.getsize(r.path)}
        st = os.stat(r.path); full = packs.full_shape(j, o) if to == "stl" else None
        key = hashlib.sha256(json.dumps([r.path, st.st_mtime_ns, st.st_size, to, lods, coll, full, code]).encode()).hexdigest()[:32]; d = os.path.join(root(), key)
        if not os.path.exists(os.path.join(d, "export.json")):
            cfg = S.config(); drop = {S.safe_name(n).lower() for sec in ("t2i", "i2m", "m2t") for n in (cfg.get(sec) or {}).get("profiles") or {}}
            name = ("SK_" if o.get("rigged") else "SM_") + packs.camel(os.path.splitext(os.path.basename(r.path))[0], drop); tmp = f"{d}.{uuid.uuid4().hex[:6]}"; files = os.path.join(tmp, name); os.makedirs(files)
            try:
                info = helper(S.here("package3d.py"), r.path, files, "--name", name, "--engine", to, "--lods", lods, "--hulls", coll, *(["--high", full] if full else []), tag="PACKAGE "); os.remove(os.path.join(files, "info.json")); made = sorted(os.listdir(files))
                if len(made) == 1: fname = made[0]; os.replace(os.path.join(files, fname), os.path.join(tmp, fname + ".out"))
                else:
                    fname = f"{name}_{ENGINES[to][0]}.zip"
                    with zipfile.ZipFile(os.path.join(tmp, fname + ".out"), "w") as z:
                        for f in made: z.write(os.path.join(files, f), f"{name}/{f}", zipfile.ZIP_STORED if f.endswith(".png") else zipfile.ZIP_DEFLATED)
                shutil.rmtree(files)
                with open(os.path.join(tmp, "export.json"), "w", encoding="utf-8") as f: json.dump({"name": fname, "notes": info.get("notes") or [], "lods": info.get("lods"), "collision": info.get("collision")}, f)
                shutil.rmtree(d, ignore_errors=True); os.replace(tmp, d)
            finally: shutil.rmtree(tmp, ignore_errors=True)
        os.utime(d); info = json.load(open(os.path.join(d, "export.json"), encoding="utf-8"))
        for old in sorted((x.path for x in os.scandir(root()) if x.is_dir() and re.fullmatch(r"\w{32}", x.name)), key=os.path.getmtime)[:-KEEP]: shutil.rmtree(old, ignore_errors=True)
        return answer | {"url": f"api/export/model/{key}", "bytes": os.path.getsize(os.path.join(d, info["name"] + ".out"))} | info

    @app.get("/api/export/model/{key}")
    def export_file(key: str):
        d = os.path.join(root(), key)
        if not re.fullmatch(r"[0-9a-f]{32}", key) or not os.path.exists(os.path.join(d, "export.json")): raise HTTPException(404, "that export isn't kept any more: export it again")
        name = json.load(open(os.path.join(d, "export.json"), encoding="utf-8"))["name"]
        return FileResponse(os.path.join(d, name + ".out"), filename=name, media_type={".zip": "application/zip", ".stl": "model/stl"}.get(os.path.splitext(name)[1], "model/gltf-binary"))

    @app.put("/api/me/prefs")
    def my_prefs(r: PrefsReq):
        """What the Export button does for you: the engine, and how many levels of detail and collision shapes."""
        new = {k: v for k, v in r.model_dump().items() if v is not None}; both = prefs() | new
        if both["export"] not in ENGINES: raise HTTPException(400, f"no export type named {both['export']} (have: {', '.join(ENGINES)})")
        in_range(both["lods"], both["collision"])
        with auth.lock: auth.store()["users"][auth.current.get()].setdefault("prefs", {}).update(new); auth.save()
        return prefs()
