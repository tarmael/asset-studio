"""The library: projects and folders, and which finished files, boards and ripped pieces are in them.

    project  a folder at the top level
    folder   {id, name, parent, dir, user, created, cover}; `dir` is its own folder name on disk, so the library
             on disk looks like the one in the app: <studio>/library/<project>/<folder>/...
    asset    one finished file, an output of a job. output["folders"] lists where it shows (missing: the job's
             folder; empty: Unsorted). The file itself is in the first of them; sharing adds a folder to the
             list without copying the file, duplicating makes a file of its own.

Folders are kept with the job list (system/queue.json). Boards keep their own list of folders in board.json
(boards.py). server.py calls mount() once and hands over itself.
"""
import copy, os, re, secrets, shutil, time, uuid, zipfile
import plat
from fastapi import File, HTTPException, UploadFile
from PIL import Image, ImageOps
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import auth, boards

S = None                       # server.py
UNSORTED = "unsorted"          # what the page and the API call "in no folder"

def root(): return os.path.join(S.ROOT, "library")
def folders(): return S.state["folders"]
def get(fid): return next((f for f in folders() if f["id"] == fid), None)

def check(fid):
    """A folder id from a request: the id, or None for Unsorted."""
    if not fid or fid == UNSORTED: return None
    if not get(fid): raise HTTPException(404, "that folder is gone")
    return fid

def can_edit(f): return auth.can("queue") or (f.get("user") and f["user"] == auth.current.get())

def mine(fid):
    f = get(fid)
    if not f: raise HTTPException(404, "that folder is gone")
    if not can_edit(f): raise HTTPException(403, "not your folder (needs Queue manager)")
    return f

def chain(fid):
    """The folder and everything it is in, from the project down."""
    out = []
    while fid and (f := get(fid)): out.insert(0, f); fid = f.get("parent")
    return out

def under(fid):
    """The ids of a folder and all folders inside it."""
    out, todo = [fid], [fid]
    while todo: todo = [f["id"] for f in folders() if f.get("parent") in todo]; out += todo
    return out

# ---------------------------------------------------------------- on disk
def disk(fid):
    return os.path.join(root(), *(f["dir"] for f in chain(fid))) if fid else os.path.join(root(), "Unsorted")

def dir_name(name, parent):
    """A folder name that works on Linux, Windows and macOS shares and isn't taken yet in `parent`."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", name).strip(" .")[:80].rstrip(" .") or "Folder"
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", n, re.I): n = "_" + n
    base = disk(parent) if parent else root()
    taken = {x.lower() for x in (os.listdir(base) if os.path.isdir(base) else [])} | ({"unsorted"} if not parent else set())
    out, i = n, 2
    while out.lower() in taken: out, i = f"{n} ({i})", i + 1
    return out

def free(d, fname):
    """A path in folder `d` that isn't taken: name.png, name-2.png, ..."""
    os.makedirs(d, exist_ok=True)
    base, ext = os.path.splitext(fname); out, i = os.path.join(d, fname), 2
    while os.path.exists(out): out, i = os.path.join(d, f"{base}-{i}{ext}"), i + 1
    return out

def moved(old, new):
    """A file or folder in the library moved: update every path to it."""
    fix = lambda p: plat.rebase(p, old, new)
    for j in S.state["jobs"]:
        for o in j["outputs"]: o["path"] = fix(o["path"])
        if j["kind"] == "export": j["params"]["items"] = [fix(p) for p in j["params"].get("items", [])]
        if j["kind"] in ("rig", "remesh"): j["params"]["from"] = fix(j["params"].get("from"))
    for f in folders():
        if f.get("cover"): f["cover"] = fix(f["cover"])

# ---------------------------------------------------------------- assets
def places(j, o):
    return o["folders"] if "folders" in o else ([j["folder"]] if j.get("folder") else [])

def home(j, o):
    """The folder on disk a job's finished file belongs in."""
    return disk(next((f for f in places(j, o) if get(f)), None))

def covers(): return os.path.join(S.ROOT, "covers")

def set_cover(f, path):
    """A new cover; one made for this folder (cropped, or a snapshot) is deleted when it's no longer used."""
    old = f.get("cover"); f["cover"] = path; f["own_cover"] = bool(path) and plat.under(path, covers())
    if old and old != path and plat.under(old, covers()):
        try: os.remove(old)
        except OSError: pass

def find(path):
    """(job, output) of a finished file."""
    for j in S.state["jobs"]:
        for o in j["outputs"]:
            if o.get("path") == path: return j, o
    raise HTTPException(404, "that file isn't in the library any more")

def settle(j, o):
    """Move a finished file to where its folder is on disk. A job that is still running files its own results."""
    if j["status"] in ("queued", "running") or not os.path.isfile(o["path"]): return
    d = home(j, o)
    if os.path.dirname(o["path"]) == d: return
    new = free(d, os.path.basename(o["path"])); old = o["path"]
    shutil.move(old, new); moved(old, new); o["path"] = new
    S.journal(j.get("dir"), "FILE TRANSFER", ["what:  moved in the library", f"from:  {old}", f"to:    {new}"])

def where(fid, path):
    """The folder for something made from `path`: the one asked for, or the one `path` is in."""
    if fid: return check(fid)
    ref = boards.ref_of(path)
    with S.lock:
        if ref: at = boards.read(ref["board"]).get("folders") or []
        else:
            try: at = places(*find(path))
            except HTTPException: at = []
        return next((f for f in at if get(f)), None)

def relist(now, action, to, frm):
    """The new list of folders for something that is in the folders `now`."""
    if action == "share": out = now + [to]
    elif action == "remove": out = [f for f in now if f != frm]
    elif frm in now: out = [to if f == frm else f for f in now]
    else: out = [to]
    return list(dict.fromkeys(f for f in out if f))

def new_copy(kind, name, output, src_file, fid, **more):
    """A finished file of its own in the library: a copy of `src_file`, listed like the result of a job."""
    path = free(disk(fid), os.path.basename(src_file) if not output.get("as") else output.pop("as"))
    shutil.copy2(src_file, path)
    j = {"id": uuid.uuid4().hex[:10], "kind": kind, "name": name, "params": {}, "inputs": {}, "dir": None, **more,
         "status": "done", "source": "copy", "copy": True, "cleared": True, "created": S.now(), "finished": S.now(), "stage": None, "error": None, "log": [],
         "user": auth.current.get(), "folder": fid, "outputs": [{**output, "path": path, "folders": [fid] if fid else []}]}
    S.state["jobs"].append(j)
    return path

def duplicate(j, o, fid):
    if j["status"] in ("queued", "running") or not os.path.isfile(o["path"]): raise HTTPException(400, "wait until its job has finished")
    params = copy.deepcopy(j["params"])
    if o.get("type") == "model" and o.get("method"):           # repainting starts from the bare mesh
        mesh = S.bare_mesh(j, o)
        if mesh: params["mesh"] = mesh
    return new_copy(j["kind"], j["name"], {"made": j.get("finished")} | copy.deepcopy(o), o["path"], fid, params=params, inputs=dict(j["inputs"]), dir=j.get("dir"), parent=j["id"])

class FolderReq(BaseModel):
    name: str | None = None
    parent: str | None = None         # a folder id; "" = the top level (a project)
    cover: str | None = None          # the path of an image in the library; "" = the newest picture

class Item(BaseModel):                # one of: a finished file, a board, a photo or piece on a board
    path: str = ""
    board: str = ""
    item: str = ""

class PlaceReq(BaseModel):
    items: list[Item]
    action: str                       # move | share | duplicate | remove
    folder: str = ""                  # where to; "unsorted" = in no folder
    source: str = ""                  # move and remove: the folder it is being taken out of

def clean_name(n):
    n = " ".join((n or "").split())[:80]
    if not n: raise HTTPException(400, "give it a name")
    return n

def place(r):
    if r.action not in ("move", "share", "duplicate", "remove"): raise HTTPException(400, "action is move, share, duplicate or remove")
    with S.lock:
        to, frm, out = check(r.folder), r.source if r.source != UNSORTED else "", []
        if r.action == "share" and not to: raise HTTPException(400, "pick a folder to share it with")
        if r.action == "remove" and not frm: raise HTTPException(400, "which folder should it be taken out of?")
        try:
            for i in r.items:
                if i.board: out.append(boards.place(i.board, i.item, r.action, to, frm)); continue
                j, o = find(i.path)
                if r.action == "duplicate": out.append({"path": duplicate(j, o, to)}); continue
                if not S.may_touch(j): raise HTTPException(403, "not your file (needs Queue manager)")
                o["folders"] = relist([f for f in places(j, o) if get(f)], r.action, to, frm); settle(j, o); out.append({"path": o["path"]})
        finally: S.save()
    return {"items": out}

# ---------------------------------------------------------------- several files as one .zip
ZIPS = {}                             # token -> (until, who, files, name): made while it downloads, nothing is stored

class Pipe:
    """Something zipfile can write to; what it wrote is taken out again piece by piece."""
    def __init__(self): self.buf = bytearray()
    def write(self, b): self.buf += b; return len(b)
    def flush(self): pass
    def take(self): b = bytes(self.buf); self.buf.clear(); return b

def zipped(files):
    out, taken = Pipe(), set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for f in files:
            if not os.path.isfile(f): continue                     # deleted meanwhile
            base, ext = os.path.splitext(os.path.basename(f)); n, i = base + ext, 2
            while n.lower() in taken: n, i = f"{base}-{i}{ext}", i + 1
            taken.add(n.lower()); info = zipfile.ZipInfo.from_file(f, n, strict_timestamps=False)
            with open(f, "rb") as src, z.open(info, "w") as dst:
                while chunk := src.read(1 << 20): dst.write(chunk); yield out.take()
            yield out.take()
    yield out.take()

class ZipReq(BaseModel):
    paths: list[str]
    name: str = "assets"

def mount(app, server):
    global S; S = server

    @app.get("/api/folders")
    def folder_list():
        with S.lock: return [f | {"path": " / ".join(x["name"] for x in chain(f["id"]))} for f in folders()]

    @app.post("/api/folders")
    def folder_new(r: FolderReq):
        with S.lock:
            parent, name = check(r.parent), clean_name(r.name)
            f = {"id": uuid.uuid4().hex[:10], "name": name, "parent": parent, "dir": dir_name(name, parent),
                 "user": auth.current.get(), "created": S.now(), "cover": None}
            os.makedirs(os.path.join(disk(parent) if parent else root(), f["dir"]))
            folders().append(f); S.save()
        return f

    @app.post("/api/folders/{fid}")
    def folder_change(fid: str, r: FolderReq):
        with S.lock:
            f = mine(fid); old = disk(fid)
            name = clean_name(r.name) if r.name is not None else f["name"]
            parent = check(r.parent) if r.parent is not None else f.get("parent")
            if parent in under(fid): raise HTTPException(400, "a folder can't go inside itself")
            if r.cover is not None:
                if r.cover and find(r.cover)[1].get("type") != "image": raise HTTPException(400, "the cover has to be an image")
                set_cover(f, r.cover or None)
            if (name, parent) != (f["name"], f.get("parent")):
                d = dir_name(name, parent); new = os.path.join(disk(parent) if parent else root(), d)
                if os.path.isdir(old): shutil.move(old, new)
                else: os.makedirs(new)
                f.update(name=name, parent=parent, dir=d); moved(old, new)
            S.save()
        return f

    @app.post("/api/folders/{fid}/cover")
    def folder_cover(fid: str, file: UploadFile = File(...)):
        """A picture made for the cover: a crop, or a snapshot of a model."""
        with S.lock: mine(fid)
        try:
            im = Image.open(file.file)
            if im.width * im.height > boards.MAX_PIXELS: raise ValueError
            im = ImageOps.exif_transpose(im).convert("RGB")
        except Exception: raise HTTPException(400, "not a picture the studio can read (use JPEG, PNG or WebP)")
        im.thumbnail((1600, 1600), Image.LANCZOS); os.makedirs(covers(), exist_ok=True)
        path = os.path.join(covers(), f"{fid}_{uuid.uuid4().hex[:8]}.png"); im.save(path)
        with S.lock:
            try: f = mine(fid)
            except HTTPException: os.remove(path); raise
            set_cover(f, path); S.save()
        return f

    @app.delete("/api/folders/{fid}")
    def folder_delete(fid: str):
        """Removes a folder and the folders in it. Nothing in them is deleted: it goes to the folder this one was in,
        or to Unsorted, unless it is in another folder too."""
        with S.lock:
            f = mine(fid); gone = under(fid); to = f.get("parent"); dirs = [disk(x) for x in reversed(gone)]
            def left(now):
                keep = [x for x in now if x not in gone]
                return keep or ([to] if to else [])
            for j in S.state["jobs"]:
                for o in j["outputs"]:
                    if set(places(j, o)) & set(gone): o["folders"] = left(places(j, o))
                if j.get("folder") in gone: j["folder"] = to
            for j in S.state["jobs"]:
                for o in j["outputs"]:
                    if any(plat.under(o["path"], d) for d in dirs): settle(j, o)
            boards.folders_gone(gone, left)
            for x in gone: set_cover(get(x), None)
            S.state["folders"] = [x for x in folders() if x["id"] not in gone]; S.save()
            for d in dirs:                       # files someone else put there keep their folder
                try: os.rmdir(d)
                except OSError: pass
        S.log(f"folder '{f['name']}' deleted by {auth.current.get()}")
        return {"ok": True, "folder": to or UNSORTED}

    @app.post("/api/assets/zip")
    def assets_zip(r: ZipReq):
        """A download address for several files as one .zip, for you, for an hour."""
        if not r.paths or not all(S.readable(p) and os.path.isfile(p) for p in r.paths): raise HTTPException(404, "one of those files isn't there any more")
        for k in [k for k, v in list(ZIPS.items()) if v[0] < time.time()]: ZIPS.pop(k, None)
        t = secrets.token_urlsafe(18); ZIPS[t] = (time.time() + 3600, auth.current.get(), list(dict.fromkeys(r.paths)), S.safe_name(r.name, "assets") + ".zip")
        return {"url": f"/api/assets/zip/{t}", "name": ZIPS[t][3]}

    @app.get("/api/assets/zip/{token}")
    def assets_zip_get(token: str):
        until, who, files, name = ZIPS.get(token, (0, None, [], ""))
        if until < time.time() or who != auth.current.get(): raise HTTPException(404, "this download has expired: ask for it again")
        return StreamingResponse(zipped(files), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/assets/place")
    def assets_place(r: PlaceReq): return place(r)
