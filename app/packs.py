"""Asset packs: finished files from the library as one .zip a game project can use, with names, thumbnails, a manifest
and the licence of every model that had a hand in them. Also the job that gives a character bones (rig.py).

    <Pack>.zip / <Pack>/  Models/SM_Chest/      the .glb, LODs, collision, .fbx and textures (package3d.py); SK_ = has bones
                          Images/, Audio/A_*    pictures and sounds
                          Materials/MAT_Moss/   T_Moss_BaseColor.png, _Normal...
                          Thumbnails/           one .png for every model, picture and material map
                          manifest.json         every asset: files, sizes, checksums, faces, prompt, licence
                          LICENCES.txt          the same licences in words

server.py calls mount() once and hands over itself.
"""
import hashlib, json, os, re, shutil, zipfile
from fastapi import HTTPException
from pydantic import BaseModel
import auth, catalog, library
from engines import ENGINES

S = None                       # server.py
RANK = {"yes": 0, "limited": 1, "unknown": 2, "no": 3}
SAYS = {"yes": "may be sold", "limited": "may be sold, with limits", "unknown": "licence not known", "no": "not for commercial use"}
MAPS = {"basecolor": "BaseColor", "color": "BaseColor", "albedo": "BaseColor", "normal": "Normal", "roughness": "Roughness", "height": "Height", "ao": "AO"}

# ---------------------------------------------------------------- where an asset came from
def origins(job, out, jobs, seen=()):
    """({(section, profile)}, {notes}): every model used for a finished file, back to the first prompt or picture."""
    if made := out.get("made_with"): return {tuple(x) for x in made["models"]}, set(made["notes"])      # written down when it was finished
    if job["id"] in seen or len(seen) > 30: return set(), set()
    seen = (*seen, job["id"]); use, notes, k = set(), set(), job["kind"]
    if k in ("t2i", "material", "rip") and out.get("model"): use.add(("t2i", out["model"]))
    if k == "audio" and out.get("model"): use.add(("audio", out["model"]))
    if out.get("shape"): use.add(("i2m", out["shape"]))
    if out.get("method"): use.add(("m2t", out["method"]))
    if k in ("t2i", "material", "audio") and not job["params"].get("edit") and not job["params"].get("extend") and not job["params"].get("photo"): return use, notes
    if k == "rip": return use, {"cut out of a picture someone supplied: make sure you may use it"}
    if out.get("method") and not out.get("shape") and k in ("3d", "3dmv"):            # the shape it was painted on, in the same job
        use |= {("i2m", o["shape"]) for o in job["outputs"] if o.get("shape")} | {("i2m", x) for x in job["params"].get("shape") or []} or {("?", "a removed shape")}
    if len(job["inputs"]) > 1 and job["params"].get("edit"): notes.add("other pictures were used as references: make sure you may use them")
    if job.get("copy") and (first := next((j for j in jobs if j["id"] == job.get("parent")), None)):   # a duplicate: go on from the original
        u, n = origins(first, {}, jobs, seen); return use | u, notes | n
    src = job.get("source") or ""; pid = job.get("parent") or (src.split(":", 1)[1] if src.startswith("pipeline:") else None)
    if job.get("board"): return use, notes | {"made from a picture on an asset ripping board: make sure you may use it"}
    parent = next((j for j in jobs if j["id"] == pid), None)
    if not parent:
        if pid: notes.add("the job it was made from is gone: its licence can't be checked"); use.add(("?", "a removed job"))
        else: notes.add("made from a picture or model someone supplied: make sure you may use it")
        return use, notes
    want = "model" if k in ("texture", "rig", "remesh") else "image"
    outs = [o for o in parent["outputs"] if o.get("type") == want]
    if k in ("rig", "remesh") and job["params"].get("from"): outs = [o for o in outs if o.get("path") == job["params"]["from"] or o.get("work") == job["params"]["from"]] or outs
    stem = job["name"]; same = [o for o in outs if stem.startswith(S.safe_name(os.path.splitext(os.path.basename(o["path"]))[0]))]
    if not outs: notes.add("the file it was made from is gone: its licence can't be checked"); use.add(("?", "a removed file"))
    for o in same or outs:                                           # not sure which one: count them all
        u, n = origins(parent, o, jobs, seen); use |= u; notes |= n
    return use, notes

def remember(job):
    """Write down what a finished job's files were made with: its parents, or their profiles, may be gone later. Call with the lock held."""
    for o in job["outputs"]:
        if o.get("type") in ("model", "image", "audio") and "made_with" not in o:
            use, notes = origins(job, o, S.state["jobs"]); o["made_with"] = {"models": sorted(map(list, use)), "notes": sorted(notes)}

def licence_of(job, out, jobs, cfg):
    """{"sell": yes|limited|unknown|no, "models": [...], "notes": [...]} for one finished file: the strictest model decides."""
    use, notes = origins(job, out, jobs); models = []
    for sec, name in sorted(use):
        l = catalog.UNKNOWN if sec == "?" else catalog.licence(sec, name, cfg); models.append({"model": name, "used_for": {"t2i": "picture", "i2m": "shape", "m2t": "texture", "audio": "audio"}.get(sec, sec)} | l)
    return {"sell": max((m["sell"] for m in models), key=RANK.get, default="unknown"), "models": models, "notes": sorted(notes)}

# ---------------------------------------------------------------- what goes in
class ExportReq(BaseModel):
    name: str = ""
    folder: str = ""                     # everything in this library folder...
    subfolders: bool = True              # ...and in the folders inside it
    paths: list[str] = []                # or these files
    fbx: bool = True
    engine: str = ""                     # unity | unreal | godot | fbx: only what that engine takes in, instead of everything
    lods: int = 2                        # extra levels of detail per model, 0-4
    collision: int = 1                   # collision shapes per model, 0-16
    textures: bool = True                # model textures as .png files too
    sellable_only: bool = False          # leave out what may not be sold, or whose licence isn't known
    front: bool = False
    place: str = ""                      # the library folder for the pack (default: the exported folder)

def picked(r):
    """[(job, output)] for a request, without packs and material previews."""
    with S.lock:
        if r.paths: got = [library.find(p) for p in dict.fromkeys(r.paths)]
        elif r.folder:
            f = library.check(r.folder); ids = library.under(f) if f and r.subfolders else [f]
            hit = lambda at: any(x in ids for x in at) if f else not [x for x in at if library.get(x)]
            got = [(j, o) for j in S.state["jobs"] for o in j["outputs"] if j["status"] not in ("queued", "running") and (j["kind"] != "rip" or j.get("copy")) and hit(library.places(j, o))]
        else: raise HTTPException(400, "give a folder or a list of files")
        got = [(j, o) for j, o in got if o.get("type") in ("model", "image", "audio") and not o.get("material") and os.path.isfile(o["path"]) and S.readable(o["path"])]
        if not got: raise HTTPException(400, "nothing to export there")
        return got

def checked(r):
    """(what goes in, what is left out), each [(job, output, licence)]."""
    got = picked(r); cfg = S.config()
    with S.lock: all_ = [(j, o, licence_of(j, o, S.state["jobs"], cfg)) for j, o in got]
    ok = lambda l: not r.sellable_only or RANK[l["sell"]] < RANK["unknown"]
    return [x for x in all_ if ok(x[2])], [x for x in all_ if not ok(x[2])]

def camel(stem, drop=()):
    """wooden-chest_klein_81234 -> WoodenChest"""
    first, *rest = stem.split("_")                                  # (the studio adds _model and _seed to its file names)
    words = [w for w in re.split(r"[^A-Za-z0-9]+", " ".join([first, *(x for x in rest if x.lower() not in drop and not re.fullmatch(r"\d{4,}|rigged", x))])) if w]
    out = "".join(w[0].upper() + w[1:] for w in words)[:48] or "Asset"
    return out if out[0].isalpha() else "A" + out

# ---------------------------------------------------------------- making it
def digest(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def licences_text(pack, assets, left_out):
    used = {}
    for a in assets:
        for m in a["licence"]["models"]: used.setdefault((m["model"], m["name"], m["sell"], m.get("note") or ""), []).append(a["name"])
    out = [f"Licences for the asset pack {pack}", "", "What the licences of the AI models say about the files they make. A summary, not legal advice: read the licence itself before you sell.", ""]
    for (m, n, sell, note), names in sorted(used.items(), key=lambda x: -RANK[x[0][2]]):
        out += [f"{m}: {n} ({SAYS[sell]})"] + ([f"  {note}"] if note else []) + [f"  used for: {', '.join(sorted(set(names)))}", ""]
    notes = [f"  {a['name']}: {x}" for a in assets for x in a["licence"]["notes"]]
    if notes: out += ["Please check:", *notes, ""]
    if left_out: out += ["Left out because they may not be sold or their licence isn't known:", *(f"  {n}" for n in left_out), ""]
    return "\n".join(out)

def run_export(job):
    from PIL import Image, ImageOps
    p = job["params"]; cfg = S.config(); pack = p["pack"]; top = os.path.join(job["dir"], "pack", pack); shutil.rmtree(os.path.dirname(top), ignore_errors=True)
    drop = {S.safe_name(n).lower() for sec in ("t2i", "i2m", "m2t", "audio") for n in (cfg.get(sec) or {}).get("profiles") or {}}
    taken, assets, failed, moods = set(), [], [], {}
    def name(prefix, stem):
        base = camel(stem, drop); n, i = prefix + base, 2
        while n.lower() in taken: n, i = f"{prefix}{base}_{i:02}", i + 1
        taken.add(n.lower()); return n
    def put(*parts):
        f = os.path.join(top, *parts); os.makedirs(os.path.dirname(f), exist_ok=True); return f
    inzip = lambda f: os.path.relpath(f, top).replace(os.sep, "/")            # as the zip names it, on Windows too
    def thumb(src, n):
        with Image.open(src) as im: im = ImageOps.exif_transpose(im).convert("RGBA"); im.thumbnail((512, 512)); im.save(put("Thumbnails", n + ".png"))
    for i, path in enumerate(p["items"]):
        if job.get("cancel"): return
        S.set_stage(job, f"{os.path.basename(path)} ({i + 1}/{len(p['items'])})")
        try:
            with S.lock: j, o = library.find(path); lic = licence_of(j, o, S.state["jobs"], cfg)
            stem, ext = os.path.splitext(os.path.basename(path)); stem = stem.removesuffix(f"_{o.get('seed')}"); extra = {}; kind = o["type"]
            if kind == "model":
                sys_name = name("SK_" if o.get("rigged") else "SM_", stem); d = os.path.join(top, "Models", sys_name)
                cmd = ["python", S.here("package3d.py"), path, d, "--name", sys_name, "--thumb", put("Thumbnails", sys_name + ".png")]
                if p["lods"]: cmd += ["--lods", str(p["lods"])]
                if p["collision"]: cmd += ["--hulls", str(p["collision"])]
                if p.get("engine"): cmd += ["--engine", p["engine"]]
                if p.get("engine") == "stl" and (full := full_shape(j, o)): cmd += ["--high", full]
                cmd += [f for f, on in (("--fbx", p["fbx"]), ("--textures", p["textures"])) if on]
                rc = S.run_logged(job, cmd, os.path.join(job["dir"], sys_name + ".log"))
                if job.get("cancel"): return
                if rc: shutil.rmtree(d, ignore_errors=True); raise RuntimeError(f"exit code {rc}, see {sys_name}.log")
                info = os.path.join(d, "info.json"); extra = json.load(open(info)); os.remove(info); files = [os.path.join(d, f) for f in sorted(os.listdir(d))]
            elif o.get("map"):                                        # the maps of one material stay together
                key = (j["id"], o.get("model")); mat = moods.get(key) or moods.setdefault(key, name("MAT_", j["name"])); m = o["map"].lower()
                sys_name = f"T_{mat[4:]}_{MAPS.get(m, o['map'][:1].upper() + o['map'][1:])}"; f = put("Materials", mat, sys_name + ext); shutil.copyfile(path, f); files = [f]; thumb(path, sys_name); extra = {"material": mat}; kind = "material map"
            else:
                sys_name = name("A_" if kind == "audio" else "", stem); f = put("Audio" if kind == "audio" else "Images", sys_name + ext); shutil.copyfile(path, f); files = [f]
                if kind == "image": thumb(path, sys_name)
            meta = o.get("meta") or {}; t = os.path.join(top, "Thumbnails", sys_name + ".png")
            assets.append({"name": sys_name, "type": kind, **extra, "prompt": meta.get("prompt") or j["params"].get("prompt"), "seed": o.get("seed"), "source_file": os.path.basename(path), "licence": lic,
                           "thumbnail": inzip(t) if os.path.exists(t) else None, "files": [{"path": inzip(f), "bytes": os.path.getsize(f), "sha256": digest(f)} for f in files]})
        except (HTTPException, RuntimeError, OSError, ValueError) as e: failed.append(f"{os.path.basename(path)}: {getattr(e, 'detail', None) or e}")
    if not assets: raise RuntimeError("nothing could be exported: " + "; ".join(failed))
    S.set_stage(job, "zipping")
    worst = max((a["licence"]["sell"] for a in assets), key=RANK.get)
    man = {"pack": pack, "created": S.now(), "made_with": f"Asset Studio {S.updater.file_version()}", "format": 1, "units": "metres, Y up, front +Z (.fbx: centimetres; .stl: Z up, 100 mm at its longest)", "licence": worst, "left_out": p["left_out"], "failed": failed, "assets": assets}
    with open(os.path.join(top, "manifest.json"), "w", encoding="utf-8") as f: json.dump(man, f, indent=1, ensure_ascii=False)
    with open(os.path.join(top, "LICENCES.txt"), "w", encoding="utf-8") as f: f.write(licences_text(pack, assets, p["left_out"]))
    out = os.path.join(job["dir"], pack + ".zip")
    with zipfile.ZipFile(out, "w") as z:
        for d, _, fs in sorted(os.walk(top)):
            for f in sorted(fs):
                if job.get("cancel"): return
                a = os.path.join(d, f); z.write(a, os.path.relpath(a, os.path.dirname(top)), zipfile.ZIP_STORED if f.endswith((".png", ".jpg", ".webp", ".mp3", ".ogg", ".flac")) else zipfile.ZIP_DEFLATED)
    shutil.rmtree(os.path.dirname(top))                                # the zip has it all
    with S.lock: job["outputs"].append({"type": "pack", "path": out, "assets": len(assets), "bytes": os.path.getsize(out), "licence": worst, "left_out": len(p["left_out"])}); S.save()
    if failed: raise RuntimeError("the pack was made without: " + "; ".join(failed))

# ---------------------------------------------------------------- bones
class RigReq(BaseModel):
    path: str                            # a finished model
    joints: dict[str, list[float]] = {}  # corrections: {"LeftLowerArm": [x, y, z]} in the model's own coordinates
    front: bool = False
    folder: str = ""

def run_rig(job):
    import time
    p = job["params"]; out = os.path.join(job["dir"], job["name"] + ".glb"); pic = os.path.join(job["dir"], job["name"] + "_preview.png"); lf = os.path.join(job["dir"], job["name"] + ".log")
    S.set_stage(job, "bones and animation"); t0 = time.time()
    rc = S.run_logged(job, ["python", S.here("rig.py"), p["mesh"], out, "--preview", pic] + (["--joints", json.dumps(p["joints"])] if p.get("joints") else []), lf)
    if job.get("cancel"): return
    if rc: raise RuntimeError(job["log"][-1] if rc == S.REFUSED and job["log"] else f"rigging failed (exit {rc})")
    with open(lf, encoding="utf-8") as f: info = next((json.loads(l[4:]) for l in f if l.startswith("RIG {")), {})
    with S.lock: job["outputs"].append({"type": "model", "path": out, "rigged": True, "preview": pic, "clips": list(info.get("clips") or {}), "joints": info.get("joints"), "notes": info.get("notes") or [], "seconds": round(time.time() - t0)}); S.save()

def full_shape(j, o):
    """The shape of model `o` as it was before it was reduced to fewer faces, if the studio still has it."""
    if o.get("rigged") or not o.get("high") and (j["kind"] in ("remesh", "import") or j["params"].get("keep_mesh")): return None      # (a remesh keeps the old shape)
    f = o.get("high") or os.path.splitext(S.bare_mesh(j, o) or o.get("work") or o["path"])[0] + "_high.glb"
    return f if os.path.isfile(f) else None

def mount(app, server):
    global S; S = server

    @app.post("/api/export/check")
    def export_check(r: ExportReq):
        """What a pack would hold and what may be done with it, without making it."""
        ok, out = checked(r); say = lambda l: [{"path": o["path"], "type": o["type"], "sell": x["sell"], "models": [f"{m['model']}: {m['name']}" for m in x["models"]],
                                               "why": [m["note"] for m in x["models"] if m["sell"] != "yes" and m.get("note")] + x["notes"]} for _, o, x in l]
        return {"assets": say(ok), "left_out": say(out), "sell": max((x["sell"] for *_, x in ok), key=RANK.get, default=None), "bytes": sum(os.path.getsize(o["path"]) for _, o, _ in ok)}

    @app.post("/api/export")
    def export(r: ExportReq):
        if not 0 <= r.lods <= 4 or not 0 <= r.collision <= 16: raise HTTPException(400, "lods goes from 0 to 4, collision from 0 to 16")
        if r.engine and (r.engine not in ENGINES or r.engine == "glb"): raise HTTPException(400, f"no engine named {r.engine} (have: {', '.join(e for e in ENGINES if e != 'glb')})")
        ok, out = checked(r)
        if not ok: raise HTTPException(400, "nothing left to export: none of it may be sold, or the licences aren't known")
        src = library.check(r.folder) if r.folder else None; place = library.check(r.place) if r.place else src
        name = S.safe_name(r.name or (library.get(src)["name"] if src else "Assets"), "Assets"); jn, d = S.new_project("export", name)
        return S.add_job("export", jn, {"pack": name, "items": [o["path"] for _, o, _ in ok], "left_out": [os.path.basename(o["path"]) for _, o, _ in out], "engine": r.engine, "lods": r.lods, "collision": r.collision, "fbx": r.fbx, "textures": r.textures},
                         front=r.front and auth.can("queue"), folder=d, place=place)

    @app.post("/api/rig")
    def rig(r: RigReq):
        """Bones and basic clips for a standing two-legged character: a new .glb, the model itself is kept."""
        S.require("gen.3d.rig")
        if not S.readable(r.path) or not r.path.endswith(".glb") or not os.path.isfile(r.path): raise HTTPException(400, "not a finished model")
        if any(len(v) != 3 for v in r.joints.values()): raise HTTPException(400, "a joint is [x, y, z]")
        with S.lock: j, o = library.find(r.path)
        if o.get("rigged") and not r.joints: raise HTTPException(400, "this model already has bones")
        src = r.path
        if o.get("rigged"):                                       # corrected joints: start again from the model without bones
            src = j["params"]["mesh"]
            if not os.path.isfile(src): raise HTTPException(400, "the model it was made from is gone")
        place = library.where(r.folder, r.path); jn, d = S.new_project("rig", os.path.splitext(os.path.basename(r.path))[0].removesuffix("_rigged") + "_rigged")
        mesh = S.transfer(src, os.path.join(d, jn + "_model.glb"), why="model to rig")
        return S.add_job("rig", jn, {"mesh": mesh, "from": j["params"].get("from") if o.get("rigged") else r.path} | ({"joints": r.joints} if r.joints else {}),
                         front=r.front and auth.can("queue"), parent=j.get("parent") if o.get("rigged") else j["id"], folder=d, place=place)
