"""Boards: the Asset ripping tab. A board holds one or more photos and the pieces ripped out of them.

    board    sources (the photos, never changed), pieces, a cover
    piece    something ripped out of a source or out of another piece; has one or more takes, one of them picked
    take     one attempt at a piece: a transparent PNG, the same on white, the outline it was cut along, and the
             take of the parent it was cut from (so a later take of the parent changes nothing here).
             exact and clean takes are ripped from the parent; redraw, regenerate, focus and upscale takes are made from
             another take of the same piece ("from") and keep its outline, so it can still be ripped again

Each board is a folder, <studio>/boards/<id>/, with board.json next to its images: nothing here depends on the
job list. Find assets (app/find.py, a job) outlines what is in a photo or piece; what it found waits in found_<item>.json until
the user picks what to rip. A board lists the library folders it is in ("folders"), and so does a photo or piece that is shared
with one. An Exact rip runs straight away on the CPU (app/rip.py); everything else is a job in the queue, because
it needs the graphics card. server.py calls mount() once and hands over itself for the queue and the helpers.
"""
import json, os, re, shutil, subprocess, sys, threading, time, uuid
from fastapi import File, Form, HTTPException, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel
import auth, library, trash

S = None                       # server.py
PERM = "gen.3d.rip"
MAX_PIXELS = 100_000_000
cutting = threading.Semaphore(1)
# a redraw gets the original's colours back, unless its note asks for other ones
RECOLOUR = re.compile(r"\b(colou?r\w*|recolou?r\w*|repaint\w*|(light|dark|bright|pal)er|red|orange|yellow|gold(en)?|green|cyan|turquoise|teal|blue|purple|violet|pink|magenta|brown|beige|black|white|gr[ea]y|silver)\b", re.I)

DEFAULT_RIP = {
    "_help": "Asset ripping. model: the t2i profile Clean up starts with. clean_prompt: how it redraws a ripped piece ({name} and {note} are filled in). whole_prompt: the same when it also finishes cut-off and hidden parts. left_prompt: how it paints the gap in \"what's left\". redraw_prompt, regenerate_prompt, focus_prompt: the wording of those three buttons. redraw_small_prompt: Redraw for a small piece.",
    "model": "klein",
    # no "photo" or "studio" in these: either word turns a painting into a photograph
    "clean_prompt": "Image 1 shows {name}, roughly cut out of a larger picture; parts of it may be missing or hidden, and bits of its surroundings may still be attached. "
                    "Draw exactly this one object again, complete and clean, in the same medium and art style as image 1: the same line work, brushwork and surface texture, "
                    "the same design, shapes, proportions, colours, materials, wear and camera angle. "
                    "Finish the missing parts so they fit the rest, and leave out everything that isn't part of the object. {note} "
                    "Centred on a plain pure white background, even lighting, no shadow, no ground, no text, no other objects.",
    "whole_prompt": "Image 1 is part of a larger picture. The {name} in full colour is the object; everything around it and in front of it is faded. "
                    "Draw only that {name}, the whole object, complete and bare: the picture may cut it off at an edge, and other things may stand in front of it and hide parts of it. "
                    "Draw those hidden parts too, continuing its shape and surface naturally until it ends in its own outline. No sliced edge, no notches, no holes where something stood in front of it. "
                    "The same medium and art style as image 1: the same line work, brushwork, surface texture, colours, materials and camera angle. {note} "
                    "Take away everything that stands in front of it, on it or beside it: nothing but the {name} itself. "
                    "Centred on a plain pure white background, even lighting, no shadow, no ground, no text, no other objects.",
    "left_prompt": "Fill in the missing area so it continues what is around it: what would be behind the part that was taken away. "
                   "The same materials, colours, lighting and style as the rest of the picture. Add no new objects.",
    # "clean", "sharp" and "finished" in here make klein ink thick black outlines
    # and "this one object", "no other objects" make it leave out the lamp on a desk
    "redraw_prompt": "Image 1 shows {name}. Draw this whole picture again in the same medium and art style as image 1: every part of it, with everything that stands on it, hangs on it or lies around it in the same place. "
                     "Nothing is left out and nothing is added. The same design, shapes, proportions, materials and camera angle. "
                     "Every line keeps the thickness, softness and colour it has in image 1, and every colour keeps the same lightness and strength. The same brushwork and surface texture. "
                     "Tidy ragged edges, blur and smudged detail. {note} "
                     "Centred on a plain pure white background, even lighting, no shadow, no ground.",
    # a tiny piece is blurred by enlarging it: with the wording above the blur stays
    "redraw_small_prompt": "Restore image 1, a picture of {name}. Keep the picture as it is: the same drawing, the same soft or hard lines in the same line colours, the same light and dark values, "
                           "the same colours, brushwork and surface texture. Only repair ragged edges, blur and smudged detail. {note} "
                           "Centred on a plain pure white background, even lighting, no shadow, no ground. Every part of image 1 stays in its place; nothing is added.",
    "regenerate_prompt": "Image 1 shows {name}. Design a new version of it: the same kind of object with the same purpose, medium, art style and overall colours, "
                         "but with its own shapes and details rather than a copy. {note} "
                         "Centred on a plain pure white background, even lighting, no shadow, no ground, no text, no other objects.",
    "focus_prompt": "This is a close-up of part of {name}, which image 1 shows whole. Repaint this part: {note} "
                    "Keep the camera angle, lighting, colours and style of the rest, and join up with what is around it. Plain white background where there is no object."}
SMALL = 8        # a piece enlarged more than this for the image model is redrawn with redraw_small_prompt
MADE = {"clean": "clean up", "redraw": "redraw", "regenerate": "regenerate", "focus": "focus", "upscale": "upscale"}     # takes made by a job

def cfg(): return {**DEFAULT_RIP, **S.config().get("rip", {})}
def root(): return os.path.join(S.ROOT, "boards")
def new_id(): return uuid.uuid4().hex[:10]
def user(): return auth.current.get()
def found_file(bid, iid): return os.path.join(bdir(bid), f"found_{iid}.json")

def finders():
    """What Find assets can do with the models that are here."""
    here = S.catalog.here
    look = not S.plat.NO_3D and here("find-outlines")
    return {"all": look, "names": look and here("find-names"), "why": "" if look else "Finding assets needs PyTorch for a graphics card, which this install doesn't have: outline them by hand" if S.plat.NO_3D else f"Finding assets needs a model that isn't downloaded: get it under Settings → Models, or run  {S.catalog.GET} find-outlines find-names"}

# ---------------------------------------------------------------- storage
def bdir(bid):
    if not re.fullmatch(r"[0-9a-f]{10}", bid or ""): raise HTTPException(404, "no such board")
    return os.path.join(root(), bid)

def read(bid):
    try: return json.load(open(os.path.join(bdir(bid), "board.json"), encoding="utf-8"))
    except FileNotFoundError: raise HTTPException(404, "no such board")

def write(b):
    b["updated"] = S.now(); p = os.path.join(bdir(b["id"]), "board.json")
    with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(b, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)

def can_edit(b): return auth.can(PERM) and (auth.can("queue") or (b.get("user") and b["user"] == user()))

def mine(bid):
    """The board, for changing it. Call with the lock held."""
    S.require(PERM); b = read(bid)
    if not can_edit(b): raise HTTPException(403, "not your board (needs Queue manager)")
    return b

def item(b, i):
    x = next((x for x in b["sources"] + b["pieces"] if x["id"] == i), None)
    if not x: raise HTTPException(404, "that picture is no longer on the board")
    return x

def take_of(piece, tid): return next((t for t in piece["takes"] if t["id"] == tid), None)

def picked(piece):
    """The take in use: the picked one, or the newest that is finished."""
    t = take_of(piece, piece.get("pick"))
    return t if t and t.get("file") else next((t for t in reversed(piece["takes"]) if t.get("file")), None)

def picture(b, i, tid=None):
    """(file name, take id) of a source, or of a piece's take (the one in use when `tid` is empty)."""
    x = item(b, i)
    if "takes" not in x: return x["file"], None
    t = take_of(x, tid) if tid else picked(x)
    if not t or not t.get("file"): raise HTTPException(400, f"{x['name']}: that take has no picture")
    return t["file"], t["id"]

def under(b, i):
    """The ids of every piece ripped out of item `i`, at any depth."""
    out, todo = [], [i]
    while todo:
        kids = [p["id"] for p in b["pieces"] if p["parent"] in todo]; out += kids; todo = kids
    return out

def thumb_name(f): return f"thumb_{os.path.splitext(f)[0]}.webp"

def make_thumb(d, f):
    im = Image.open(os.path.join(d, f)); im.thumbnail((480, 480)); im.save(os.path.join(d, thumb_name(f)), quality=85)

def drop_file(d, f):
    if not f: return
    for n in (f, os.path.splitext(f)[0] + "_white.png", thumb_name(f)):
        try: os.remove(os.path.join(d, n))
        except FileNotFoundError: pass

def save_upload(d, up, prefix):
    """Check an uploaded picture and store it upright. An ordinary JPEG is kept byte for byte."""
    raw = os.path.join(d, f"up_{new_id()}")
    try:
        with open(raw, "wb") as o: shutil.copyfileobj(up.file, o)
        try:
            im = Image.open(raw)
            if im.width * im.height > MAX_PIXELS: raise HTTPException(400, f"{up.filename}: over {MAX_PIXELS // 10**6} megapixels")
            im.load()
        except HTTPException: raise
        except Exception: raise HTTPException(400, f"{up.filename}: not a picture the studio can read (use JPEG, PNG or WebP)")
        if min(im.size) < 16: raise HTTPException(400, f"{up.filename}: too small")
        jpeg = im.format == "JPEG"; f = f"{prefix}_{new_id()}" + (".jpg" if jpeg else ".png")
        if jpeg and im.mode == "RGB" and im.getexif().get(274, 1) == 1: os.replace(raw, os.path.join(d, f))
        else:
            im = ImageOps.exif_transpose(im)
            im = im.convert("RGB" if jpeg or not (im.mode in ("RGBA", "LA") or "transparency" in im.info) else "RGBA")
            im.save(os.path.join(d, f), **({"quality": 97, "subsampling": 0} if jpeg else {}))
        make_thumb(d, f)
        return f, im.size
    finally:
        if os.path.exists(raw): os.remove(raw)

def cover_file(b):
    """The cover, or the first photo when the cover's picture is gone."""
    c = b.get("cover")
    if c and os.path.isfile(os.path.join(bdir(b["id"]), c)): return c
    return b["sources"][0]["file"] if b["sources"] else None

# ---------------------------------------------------------------- what the page gets
def view(b):
    d = bdir(b["id"]); path = lambda f: os.path.join(d, f)
    pics = lambda f: {"path": path(f), "thumb": path(thumb_name(f))}
    with S.lock: jobs = {j["id"]: (j["status"], j.get("error")) for j in S.state["jobs"]}
    cov = cover_file(b); out = {k: b.get(k) for k in ("id", "name", "user", "created", "updated")}
    def found(x):
        f = x.get("found")
        if not f: return {}
        st, err = ("done", None) if f.get("count") is not None else jobs.get(f["job"], ("failed", "its job was removed from the list"))
        return {"found": f | {"status": "failed" if st == "done" and f.get("count") is None else st, "error": err}}
    out |= {"folders": b.get("folders") or [], "tags": b.get("tags") or [], "can_edit": bool(can_edit(b)), "cover": path(thumb_name(cov)) if cov else None, "cover_path": path(cov) if cov else None,
            "sources": [{k: s[k] for k in ("id", "name", "w", "h")} | {"folders": s.get("folders") or [], "tags": s.get("tags") or []} | found(s) | pics(s["file"]) for s in b["sources"]], "pieces": []}
    use = {p["id"]: (picked(p) or {}).get("id") for p in b["pieces"]}
    for p in b["pieces"]:
        takes = []
        for t in p["takes"]:
            v = {k: t[k] for k in ("id", "mode", "edge", "note", "remark", "model", "seed", "loops", "parent_take", "from", "focus", "strength", "whole", "job", "created", "w", "h", "cut") if t.get(k) is not None}
            if t.get("file"): v |= {"status": "done", "white": path(os.path.splitext(t["file"])[0] + "_white.png")} | pics(t["file"])
            else:
                st, err = jobs.get(t.get("job"), ("failed", "its job was removed from the list"))
                v |= {"status": "running" if st == "done" else st, "error": err}
            takes.append(v)
        now = take_of(p, use[p["id"]])
        out["pieces"].append({k: p.get(k) for k in ("id", "name", "parent", "left_of", "created")} | found(p) | {"folders": p.get("folders") or [], "tags": p.get("tags") or [], "takes": takes, "pick": use[p["id"]],
            "older": bool(now and p["parent"] in use and now.get("parent_take") != use[p["parent"]])})
    return out

def summary(b):
    c = cover_file(b); d = bdir(b["id"]); shared, tagged = [], []
    for x in b["sources"] + b["pieces"]:         # photos and pieces that are shown in library folders themselves, or have tags
        f = (x.get("folders") or x.get("tags")) and (x["file"] if "file" in x else (picked(x) or {}).get("file"))
        v = {"id": x["id"], "name": x["name"], "folders": x.get("folders") or [], "tags": x.get("tags") or []} | ({"path": os.path.join(d, f), "thumb": os.path.join(d, thumb_name(f))} if f else {})
        if f and v["folders"]: shared.append(v)
        if v["tags"]: tagged.append(v)
    return {k: b.get(k) for k in ("id", "name", "user", "created", "updated")} | {"photos": len(b["sources"]), "pieces": len(b["pieces"]),
            "folders": b.get("folders") or [], "tags": b.get("tags") or [], "shared": shared, "tagged": tagged,
            "can_edit": bool(can_edit(b)), "cover": os.path.join(d, thumb_name(c)) if c else None}

# ---------------------------------------------------------------- in the library
def every():
    for n in (os.listdir(root()) if os.path.isdir(root()) else []):
        try: yield read(n)
        except (HTTPException, ValueError): continue

def place(bid, iid, action, to, frm):
    """Move, share, duplicate or take out a board, or one photo or piece of it. Call with the lock held."""
    if iid:
        b = read(bid) if action == "duplicate" else mine(bid); x = item(b, iid)
        if action == "duplicate":                # a picture of its own, no longer tied to the board
            f, _ = picture(b, iid); ext = os.path.splitext(f)[1]
            return {"path": library.new_copy("rip", x["name"], {"type": "image", "as": S.safe_name(x["name"], "piece") + ext} | ({"tags": x["tags"]} if x.get("tags") else {}), os.path.join(bdir(bid), f), to)}
        now = x.get("folders") or []
        if action == "move" and frm not in now: raise HTTPException(400, "a piece stays on its board: share it with a folder, or duplicate it there")
        x["folders"] = library.relist(now, action, to, frm); write(b)
        return {"board": bid, "item": iid}
    if action == "duplicate":
        S.require(PERM); b = read(bid); src = bdir(bid); b["id"] = new_id()
        shutil.copytree(src, bdir(b["id"]), ignore=shutil.ignore_patterns("work_*", "up_*", "board.json*"))
        for p in b["pieces"]: p["takes"] = [t for t in p["takes"] if t.get("file")]       # nothing that is still being made
        b["pieces"] = [p for p in b["pieces"] if p["takes"]]
        for x in b["sources"] + b["pieces"]: x.pop("folders", None); (x.get("found") or {"count": 1}).get("count") is None and x.pop("found")
        b.update(name=f"{b['name']} copy"[:80], user=user(), created=S.now(), folders=[to] if to else []); write(b)
        return {"board": b["id"]}
    b = mine(bid); b["folders"] = library.relist([f for f in b.get("folders") or [] if library.get(f)], action, to, frm); write(b)
    return {"board": bid}

def folders_gone(gone, left):
    """Library folders were deleted: `left` gives a board's new list. Pieces were only shared there."""
    for b in every():
        hit = set(b.get("folders") or []) & set(gone)
        if hit: b["folders"] = left(b["folders"])
        for x in b["sources"] + b["pieces"]:
            if set(x.get("folders") or []) & set(gone): hit = True; x["folders"] = [f for f in x["folders"] if f not in gone]
        if hit: write(b)

def ref_of(path):
    """Which board, item and take a picture belongs to, for a job made from it. None for any other file."""
    d, f = os.path.split(os.path.realpath(path))
    if os.path.dirname(d) != os.path.realpath(root()): return None
    try: b = read(os.path.basename(d))
    except (HTTPException, ValueError): return None
    for s in b["sources"]:
        if s["file"] == f: return {"board": b["id"], "item": s["id"], "name": s["name"]}
    for p in b["pieces"]:
        for t in p["takes"]:
            if t.get("file") and f in (t["file"], os.path.splitext(t["file"])[0] + "_white.png"):
                return {"board": b["id"], "item": p["id"], "take": t["id"], "name": p["name"]}
    return None

# ---------------------------------------------------------------- ripping
def helper(*args): return [sys.executable, S.here("rip.py"), *args]

def result(text):
    line = next((l for l in reversed(text.splitlines()) if l.startswith("@@")), "@@{}")
    return json.loads(line[2:])

def run_now(*args):
    """rip.py outside the queue, one at a time."""
    with cutting:
        try: r = subprocess.run(helper(*args), capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired: raise HTTPException(500, "ripping took over 10 minutes and was stopped")
    if r.returncode:
        lines = (r.stderr.strip() or r.stdout.strip() or f"exit {r.returncode}").splitlines()
        S.log("rip failed: " + " | ".join(lines[-3:])); raise HTTPException(400 if len(lines) == 1 else 500, lines[-1][:300])
    return result(r.stdout)

def finish_take(bid, pid, tid, src, remark=""):
    """Put a finished picture (and its white copy) into the board as this take. False if the take was deleted meanwhile."""
    d = bdir(bid)
    with S.lock:
        try: b = read(bid); p = item(b, pid); t = take_of(p, tid)
        except HTTPException: return False
        if not t: return False
        f = f"{S.safe_name(p['name'], 'piece')}_{tid}.png"
        shutil.copyfile(src, os.path.join(d, f)); shutil.copyfile(os.path.splitext(src)[0] + "_white.png", os.path.join(d, os.path.splitext(f)[0] + "_white.png"))
        make_thumb(d, f)
        with Image.open(os.path.join(d, f)) as im: (t["w"], t["h"]), t["cut"] = im.size, im.getextrema()[-1][0] < 250     # cut: has a transparent background
        t["file"], p["pick"] = f, tid
        if remark: t["remark"] = remark
        write(b)
    return os.path.join(d, f)

def wording(mode, whole=False, scale=1):
    """Which prompt of config.json's `rip` a job uses. scale: how much the piece was enlarged for the image model."""
    return "whole_prompt" if whole else "redraw_small_prompt" if mode == "redraw" and scale > SMALL else mode + "_prompt"

def run_rip(job):
    """Clean up: an image model redraws the outlined part, then (optionally) paints the gap it leaves.
    Redraw and Regenerate do the same with a whole take. Focus repaints only the outlined part of a take. Upscale
    enlarges a take without an image model."""
    p, d = job["params"], job["dir"]; at = lambda n: os.path.join(d, n)
    cf = S.profiles(); model = p.get("model"); c = cfg()
    if p.get("mode") not in ("upscale", "find") and model not in cf["profiles"]: raise RuntimeError(f"no image model named {model} in config.json")
    src, outline, t0 = job["inputs"]["image"], at("outline.json"), [time.time()]
    def step(log, *args):
        with cutting: rc = S.run_logged(job, list(args), at(log + ".log"))
        if job.get("cancel"): raise InterruptedError
        if rc: raise RuntimeError(f"{log} failed: " + (job["log"][-1] if job["log"] else f"exit {rc}"))
        return result(open(at(log + ".log"), encoding="utf-8", errors="replace").read())
    def draw(log, prompt, size, out, refs=(), extra=()):
        prof, s, seed = S.t2i_settings(cf, model, {"seed": p["seed"], "width": size[0], "height": size[1]})
        step(log, *S.sd_cmd(prof, s, prompt, out, seed, refs, extra))
        if not os.path.isfile(out): raise RuntimeError(f"{log}: the model made no picture")
    def keep(target, f, remark=""):
        out = finish_take(p["board"], target["piece"], target["take"], f, remark)
        if out:
            with S.lock: job["outputs"].append({"type": "image", "path": out, "model": model, "seed": p["seed"], "seconds": round(time.time() - t0[0])}); S.save()
        t0[0] = time.time()
    mode = p.get("mode", "clean"); note = p.get("note", "").strip(); note = note and note.rstrip(".") + "."
    def words(key, note): return " ".join(c[key].replace("{name}", p.get("what") or ("object" if key == "whole_prompt" else "an object")).replace("{note}", note).split())
    try:
        S.set_stage(job, "finding assets" if mode == "find" else f"{model} {MADE[mode]}")
        with Image.open(src) as im: im.verify()
        if mode == "find":
            step("find", sys.executable, S.here("find.py"), src, at("found.json"), "--names", p.get("names", ""))
            got = json.load(open(at("found.json"), encoding="utf-8"))
            with S.lock:
                try: b = read(p["board"]); x = item(b, p["item"])
                except HTTPException: return                 # deleted meanwhile
                if (x.get("found") or {}).get("job") != job["id"]: return        # asked again since
                shutil.copyfile(at("found.json"), found_file(p["board"], p["item"])); x["found"]["count"] = len(got["found"]); write(b)
            return
        if mode == "upscale":
            got = step("upscale", *helper("upscale", src, at("piece.png"), "--factor", str(p["factor"])))
            return keep(p, at("piece.png"), got.get("note", ""))
        if mode == "focus":
            step("spot", *helper("spot", src, outline, at("init.png"), at("mask.png"), at("whole.png"), at("spot.json")))
            draw("repaint", words("focus_prompt", note or "make it clean, sharp and correct, matching the rest."), (1024, 1024), at("painted.png"), [at("whole.png")],
                 ["-i", at("init.png"), "--mask", at("mask.png"), "--strength", f"{p['strength']:g}"])
            S.set_stage(job, "join")
            got = step("join", *helper("patch", src, outline, at("spot.json"), at("painted.png"), at("piece.png"), *(["--shape"] if p.get("shape") else [])))
            return keep(p, at("piece.png"), got.get("note", ""))
        whole = mode == "clean" and p.get("whole")
        like = ["--shape"] if mode in ("clean", "redraw") and not whole else []       # a regenerated or finished piece has its own shape
        got = step("outline", *helper("ref", src, outline, at("ref.png"), *like, *([at("shape.png")] if like else []), *(["--whole"] if whole else [])))
        with Image.open(at("ref.png")) as im: size = im.size
        draw("redraw", words(wording(mode, whole, got.get("scale", 1)), note), size, at("drawn.png"), [at("ref.png")])
        S.set_stage(job, "background")
        made = step("background", *helper("key", at("drawn.png"), at("piece.png"), *like, *([at("shape.png"), "--was", at("ref.png")] if like else [])))
        if mode == "redraw" and not RECOLOUR.search(note): step("colours", *helper("tint", src, at("piece.png")))
        keep(p, at("piece.png"), made.get("note", ""))
        if p.get("left"):
            S.set_stage(job, "what's left")
            step("cut", *helper("cut", src, outline, at("cut.png"), "--edge", p["edge"], "--left", at("left.png")))
            z = step("gap", *helper("hole", src, at("left.png"), at("init.png"), at("mask.png"), at("gap.json")))
            draw("fill", c["left_prompt"], (1024, 1024), at("painted.png"), extra=["-i", at("init.png"), "--mask", at("mask.png"), "--strength", "1"])
            step("join", *helper("fill", at("left.png"), at("gap.json"), at("painted.png"), at("whole.png"), "--original", src))
            keep(p["left"], at("whole.png"))
    except InterruptedError: return

class RipReq(BaseModel):
    parent: str                       # the source or piece to rip from
    parent_take: str = ""             # which take of it (empty = the one in use)
    piece: str = ""                   # rip this piece again: a new take of it
    name: str = ""
    loops: list[dict]                 # [{"erase": false, "points": [[x, y], ...]}], x and y from 0 to 1
    mode: str = "exact"               # exact | clean
    edge: str = "auto"                # auto = find the object's edge inside the outline, line = cut along it
    whole: bool = False               # clean: also draw the parts that are cut off or hidden behind something
    left: bool = False                # also make what's left
    note: str = ""                    # clean: extra words for the image model
    model: str = ""                   # clean: a t2i profile
    seed: int = -1

class RemakeReq(BaseModel):
    mode: str                         # redraw = the same design drawn cleanly | regenerate = a new design like it | focus = only the outlined part | upscale = the same picture with more pixels
    take: str = ""                    # which take to start from (empty = the one in use)
    note: str = ""                    # what should be different
    loops: list[dict] = []            # focus: the outline of the part, as in a rip
    strength: float = 0.75            # focus: 1 = paint freely, lower keeps more of what is there
    shape: bool = False               # focus: the object's outer edge may change there
    factor: int = 4                   # upscale: 2 or 4
    model: str = ""
    seed: int = -1

class ItemReq(BaseModel):
    name: str | None = None
    pick: str | None = None

class BoardReq(BaseModel):
    name: str | None = None
    cover: str | None = None          # the path of any picture on this board; "" = back to the first photo

def clean_loops(loops):
    if len(loops) > 200: raise HTTPException(400, "too many loops in the outline")
    out = []
    for l in loops:
        try: pts = [[round(min(1.0, max(0.0, float(x))), 5), round(min(1.0, max(0.0, float(y))), 5)] for x, y in l["points"]]
        except (KeyError, TypeError, ValueError): raise HTTPException(400, "each loop needs points: [[x, y], ...] from 0 to 1")
        if len(pts) > 5000: raise HTTPException(400, "a loop has too many points")
        if len(pts) >= 3: out.append({"erase": bool(l.get("erase")), "points": pts})
    if not any(not l["erase"] for l in out): raise HTTPException(400, "draw a loop round something first")
    return out

def rip(bid, r):
    if r.mode not in ("exact", "clean") or r.edge not in ("auto", "line"): raise HTTPException(400, "mode is exact or clean, edge is auto or line")
    loops = clean_loops(r.loops); clean = r.mode == "clean"
    model = (r.model or cfg()["model"]) if clean else None
    if clean:
        if model not in S.profiles()["profiles"]: raise HTTPException(400, f"no image model named {model}")
        S.need_gen(t2i=[model])
    seed = r.seed if r.seed >= 0 else S.random.randrange(2**31)
    with S.lock:
        b = mine(bid); again = item(b, r.piece) if r.piece else None
        if again and ("takes" not in again or again["parent"] != r.parent): raise HTTPException(400, "that piece wasn't ripped from this picture")
        file, ptake = picture(b, r.parent, r.parent_take)
    d = bdir(bid); src = os.path.join(d, file)
    take = {"id": new_id(), "mode": r.mode, "edge": r.edge, "loops": loops, "parent_take": ptake, "created": S.now(), "seed": seed if clean else None,
            "model": model, "note": r.note.strip()[:500] or None}
    if clean and r.whole: take["whole"] = True
    pid = r.piece or new_id()
    names = {p["name"] for p in b["pieces"]}; n = len(b["pieces"]) + 1
    while f"Piece {n}" in names: n += 1
    name = " ".join(r.name.split())[:80] or (again["name"] if again else f"Piece {n}")
    left = {"id": new_id(), "mode": r.mode, "edge": r.edge, "loops": loops, "parent_take": ptake, "created": take["created"], "model": model} if r.left else None

    def record():
        """Add the takes to the board as it is now (it may have changed while the picture was being cut)."""
        b = mine(bid); parent = item(b, r.parent)
        p = next((p for p in b["pieces"] if p["id"] == pid), None)
        if not p:
            if r.piece: raise HTTPException(404, "that piece was deleted")
            p = {"id": pid, "name": name, "parent": r.parent, "created": S.now(), "takes": [], "pick": None}; b["pieces"].append(p)
        p["name"] = name; p["takes"].append(take); lp = None
        if left:
            lp = next((x for x in b["pieces"] if x.get("left_of") == pid and x["parent"] == r.parent), None)
            if not lp:
                lp = {"id": new_id(), "name": f"{parent['name']}, without {name}"[:120], "parent": r.parent, "left_of": pid, "created": S.now(), "takes": [], "pick": None}
                b["pieces"].append(lp)
            lp["takes"].append(left)
        write(b)
        return lp and lp["id"]

    if not clean:
        work = os.path.join(d, "work_" + take["id"]); os.makedirs(work)
        try:
            outline, out, rest = (os.path.join(work, n) for n in ("outline.json", "piece.png", "left.png"))
            json.dump({"loops": loops}, open(outline, "w"))
            got = run_now("cut", src, outline, out, "--edge", r.edge, *(["--left", rest] if left else []))
            with S.lock:
                lid = record(); finish_take(bid, pid, take["id"], out, got.get("note", ""))
                if left: finish_take(bid, lid, left["id"], rest)
        finally: shutil.rmtree(work, ignore_errors=True)
    else:
        pname, folder = S.new_project("rip", S.safe_name(name, "piece"))
        try:
            json.dump({"loops": loops}, open(os.path.join(folder, "outline.json"), "w"))
            # the job and its takes appear together: the worker can't finish it before the board knows the take
            with S.lock:
                params = {"board": bid, "piece": pid, "take": take["id"], "what": name if r.name.strip() or again else "", "model": model,
                          "seed": seed, "edge": r.edge, "note": r.note.strip()[:500]}
                lid = record()
                if r.whole: params["whole"] = True
                if left: params["left"] = {"piece": lid, "take": left["id"]}
                j = S.add_job("rip", pname, params, {"image": src}, parent=S.job_that_made(src), folder=folder, place=None)
                b = mine(bid)
                for p in b["pieces"]:
                    for t in p["takes"]:
                        if t["id"] in (take["id"], left and left["id"]): t["job"] = j["id"]
                write(b)
        except Exception: shutil.rmtree(folder, ignore_errors=True); raise
    return {"piece": pid, "take": take["id"], "board": view(read(bid))}

class FindReq(BaseModel):
    names: str = ""                   # "barrel, sword": only these; empty = everything
    take: str = ""                    # of a piece (empty = the one in use)

class Pick(BaseModel):
    name: str = ""
    loops: list[dict]

class RipManyReq(BaseModel):
    parent: str
    parent_take: str = ""
    picks: list[Pick]
    mode: str = "exact"               # exact | clean (a job for each)
    whole: bool = False               # clean: also draw the parts that are cut off or hidden
    note: str = ""
    model: str = ""

def find(bid, iid, r):
    """Queue a look for the assets in a photo or piece. Goes to the front: it takes seconds and someone is waiting."""
    can = finders(); names = ", ".join(n.strip() for n in r.names.split(",") if n.strip())[:300]
    if not can["all"]: raise HTTPException(400, can["why"])
    if names and not can["names"]: raise HTTPException(400, f"Finding by name needs one more model: get it under Settings → Models, or run  {S.catalog.GET} find-names")
    with S.lock:
        b = mine(bid); x = item(b, iid); file, tid = picture(b, iid, r.take); old = (x.get("found") or {}).get("job")
        pname, folder = S.new_project("rip", S.safe_name(f"Find-in-{x['name']}", "find"))
        try: j = S.add_job("rip", pname, {"board": bid, "item": iid, "mode": "find", "names": names}, {"image": os.path.join(bdir(bid), file)}, folder=folder, front=True, place=None)
        except Exception: shutil.rmtree(folder, ignore_errors=True); raise
        x["found"] = {"job": j["id"], "take": tid, "names": names}; write(b); stop_find(old)
    return view(read(bid))

def stop_find(jid):
    """Call with the lock held."""
    j = jid and next((j for j in S.state["jobs"] if j["id"] == jid), None)
    if j and j["status"] in ("queued", "running"):
        try: S.api_cancel(jid)
        except HTTPException: pass

def rip_many(bid, r):
    """Rip several outlined things out of one picture. Exact: all at once, now. Clean up: a job for each."""
    if r.mode not in ("exact", "clean"): raise HTTPException(400, "mode is exact or clean")
    if not 0 < len(r.picks) <= 150: raise HTTPException(400, "pick between 1 and 150 things")
    picks = [(" ".join(k.name.split())[:80], clean_loops(k.loops)) for k in r.picks]
    with S.lock:
        b = mine(bid); file, ptake = picture(b, r.parent, r.parent_take); taken = {p["name"] for p in b["pieces"]}; names = []; n = len(b["pieces"]) + 1
    for name, _ in picks:                               # flower, flower 2, ...
        base, k = name, 2
        if not name:
            while f"Piece {n}" in taken: n += 1
            name = f"Piece {n}"
        while name in taken: name = f"{base[:74]} {k}"; k += 1
        taken.add(name); names.append(name)
    if r.mode == "clean":
        for name, (given, loops) in zip(names, picks):
            rip(bid, RipReq(parent=r.parent, parent_take=ptake or "", name=name if given else "", loops=loops, mode="clean", edge="line", whole=r.whole, note=r.note, model=r.model))
        return {"ripped": len(picks), "missed": [], "board": view(read(bid))}
    d = bdir(bid); work = os.path.join(d, "work_" + new_id()); os.makedirs(work); missed = []
    try:
        json.dump([{"loops": l} for _, l in picks], open(os.path.join(work, "picks.json"), "w"))
        run_now("cutmany", os.path.join(d, file), os.path.join(work, "picks.json"), work); todo = []
        with S.lock:
            b = mine(bid); item(b, r.parent)
            for i, (name, (_, loops)) in enumerate(zip(names, picks)):
                if not os.path.isfile(os.path.join(work, f"{i}.png")): missed.append(name); continue
                pid, tid = new_id(), new_id(); todo.append((pid, tid, os.path.join(work, f"{i}.png")))
                b["pieces"].append({"id": pid, "name": name, "parent": r.parent, "created": S.now(), "pick": None,
                                    "takes": [{"id": tid, "mode": "exact", "edge": "line", "loops": loops, "parent_take": ptake, "created": S.now()}]})
            write(b)
            for t in todo: finish_take(bid, *t)
    finally: shutil.rmtree(work, ignore_errors=True)
    return {"ripped": len(todo), "missed": missed, "board": view(read(bid))}

def remake(bid, iid, r):
    """Queue a new take of a piece, made from one of its takes."""
    if r.mode not in ("redraw", "regenerate", "focus", "upscale"): raise HTTPException(400, "mode is redraw, regenerate, focus or upscale")
    focus, up = r.mode == "focus", r.mode == "upscale"
    if up and r.factor not in (2, 4): raise HTTPException(400, "factor is 2 or 4")
    loops = clean_loops(r.loops) if focus else [{"erase": False, "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}]
    model = "RealESRGAN" if up else r.model or cfg()["model"]
    if not up:
        if model not in S.profiles()["profiles"]: raise HTTPException(400, f"no image model named {model}")
        S.need_gen(t2i=[model])
    seed = None if up else r.seed if r.seed >= 0 else S.random.randrange(2**31); note = "" if up else r.note.strip()[:500]
    with S.lock:
        b = mine(bid); p = item(b, iid)
        if "takes" not in p: raise HTTPException(400, "photos are never changed: rip a piece out of it first")
        file, tid = picture(b, iid, r.take); old = take_of(p, tid); src = os.path.join(bdir(bid), file)
        take = {k: old[k] for k in ("edge", "loops", "parent_take") if k in old} | {"id": new_id(), "mode": r.mode, "from": tid, "created": S.now(),
                "seed": seed, "model": model, "note": note or None}
        named = not p.get("left_of") and not re.fullmatch(r"Piece \d+", p["name"])
        params = {"board": bid, "piece": iid, "take": take["id"], "mode": r.mode, "what": p["name"] if named else "", "model": model, "seed": seed, "note": note}
        if up:
            if max(old.get("w", 0), old.get("h", 0)) * 1.25 > 4096: raise HTTPException(400, f"already {old['w']} x {old['h']}: upscaling stops at 4096 pixels")
            params["factor"] = r.factor
        if focus: params |= {"strength": min(1.0, max(0.2, r.strength)), "shape": r.shape}; take |= {"focus": loops, "strength": params["strength"]}
        pname, folder = S.new_project("rip", S.safe_name(p["name"], "piece"))
        try:
            json.dump({"loops": loops}, open(os.path.join(folder, "outline.json"), "w"))
            take["job"] = S.add_job("rip", pname, params, {"image": src}, parent=S.job_that_made(src), folder=folder, place=None)["id"]
        except Exception: shutil.rmtree(folder, ignore_errors=True); raise
        p["takes"].append(take); write(b)
    return {"piece": iid, "take": take["id"], "board": view(read(bid))}

def stop(b, takes):
    """Stop any job still making these takes. Call with the lock held."""
    ids = {t["id"] for t in takes}
    for t in takes:
        j = next((j for j in S.state["jobs"] if j["id"] == t.get("job")), None)
        if j and j["status"] in ("queued", "running"):
            # a job also making "what's left" goes on if that is being kept
            wants = {j["params"]["take"], (j["params"].get("left") or {}).get("take")} - {None}
            if wants <= ids:
                try: S.api_cancel(j["id"])
                except HTTPException: pass

def files_of(b, takes=(), sources=(), items=()):
    """The files on disk of these takes, photos and things that were found: {path: name}"""
    d = bdir(b["id"]); f = [x["file"] for x in (*takes, *sources) if x.get("file")]
    names = [n for x in f for n in (x, os.path.splitext(x)[0] + "_white.png", thumb_name(x))] + [os.path.basename(found_file(b["id"], x["id"])) for x in items]
    return {os.path.join(d, n): n for n in names if os.path.exists(os.path.join(d, n))}

def shows(b, x):
    """The small picture that stands for a photo or piece."""
    f = x["file"] if "file" in x else (picked(x) or {}).get("file")
    return thumb_name(f) if f else None

def put_board(bid):
    with S.lock:
        b = mine(bid); stop(b, [t for p in b["pieces"] for t in p["takes"]]); [stop_find((x.get("found") or {}).get("job")) for x in b["sources"] + b["pieces"]]
        d = bdir(bid); c = cover_file(b); outs = trash.detach({os.path.join(d, t["file"]) for p in b["pieces"] for t in p["takes"] if t.get("file")})
        at = [f for f in b.get("folders") or [] if library.get(f)]
        try: return trash.add("board", b["name"], {d: "board"}, outs, user=b.get("user"), board=bid, count=len(b["pieces"]), show=c and "board/" + thumb_name(c),
                              where=" / ".join(f["name"] for f in library.chain(at[0])) if at else "Unsorted")
        except OSError as e: trash.attach(outs); raise HTTPException(500, f"couldn't move it to the bin: {e.strerror or e}")
        finally: S.save()

def put_item(bid, iid):
    """A photo or a piece, and every piece ripped out of it."""
    with S.lock:
        b = mine(bid); x = item(b, iid); photo = x in b["sources"]
        if photo and len(b["sources"]) == 1: raise HTTPException(400, "a board needs at least one photo: delete the board instead")
        ids = {iid, *under(b, iid)}; pieces = [(i, p) for i, p in enumerate(b["pieces"]) if p["id"] in ids]; takes = [t for _, p in pieces for t in p["takes"]]
        stop(b, takes); [stop_find((y.get("found") or {}).get("job")) for y in [x] + [p for _, p in pieces]]
        return put(b, "items", x["name"], takes, [x] if photo else [], [x] + [p for _, p in pieces], root=iid, type="photo" if photo else "piece", count=len(ids) - 1, show=shows(b, x),
                   source=[b["sources"].index(x), x] if photo else None, pieces=pieces)

def put(b, kind, name, takes, sources, items, **more):
    d = bdir(b["id"]); outs = trash.detach({os.path.join(d, t["file"]) for t in takes if t.get("file")})
    try: e = trash.add(kind, name, files_of(b, takes, sources, items), outs, user=b.get("user"), board=b["id"], where=f"the board {b['name']}", **more)
    except OSError as x: trash.attach(outs); raise HTTPException(500, f"couldn't move it to the bin: {x.strerror or x}")
    finally: S.save()
    if kind == "items":
        if more["source"]: b["sources"].remove(more["source"][1])
        gone = {p["id"] for _, p in more["pieces"]}; b["pieces"] = [p for p in b["pieces"] if p["id"] not in gone]
    else:
        p = item(b, more["piece"]); p["takes"].remove(more["take"][1])
        if more["picked"]: p["pick"] = None
    write(b)
    return e

def put_back(e):
    """Out of the bin again (trash.py). Call with the lock held."""
    bid = e["board"]; box = trash.at(e["id"])
    if e["kind"] == "board":
        if os.path.exists(bdir(bid)): raise HTTPException(409, "that board is there already")
        os.makedirs(root(), exist_ok=True); shutil.move(os.path.join(box, "board"), bdir(bid)); trash.attach(e["outs"]); S.save()
        return {"board": bid}
    need = e["piece"] if e["kind"] == "take" else None if e["source"] else next(p for _, p in e["pieces"] if p["id"] == e["root"])["parent"]
    waiting = next((x for x in trash.ENTRIES.values() if x is not e and x.get("board") == bid and (x["kind"] == "board" or x["kind"] == "items" and need and need in [p["id"] for _, p in x["pieces"]] + [x["root"]])), None)
    try: b = mine(bid)
    except HTTPException as x:
        if x.status_code != 404: raise
        b = None
    if not b or need and need not in [x["id"] for x in b["sources"] + b["pieces"]]:
        if waiting: raise HTTPException(409, f"it belongs to {waiting['name']}, which is in the bin too: put that back first")
        return {"path": loose(e, box)}
    for n in os.listdir(box):
        if n != "entry.json": shutil.move(os.path.join(box, n), os.path.join(bdir(bid), n))
    if e["kind"] == "take":
        p = item(b, need); p["takes"].insert(min(e["take"][0], len(p["takes"])), e["take"][1])
        if e["picked"]: p["pick"] = e["take"][1]["id"]
    else:
        if e["source"]: b["sources"].insert(min(e["source"][0], len(b["sources"])), e["source"][1])
        for i, p in e["pieces"]: b["pieces"].insert(min(i, len(b["pieces"])), p)
    trash.attach(e["outs"]); write(b); S.save()
    return {"board": bid, "item": e["piece"] if e["kind"] == "take" else e["root"]}

def loose(e, box):
    """Its board or the piece it came from is gone for good: the pictures become ordinary ones in Unsorted."""
    pics = [(e["name"], e["take"][1], None)] if e["kind"] == "take" else ([(e["source"][1]["name"], e["source"][1], e["source"][1].get("tags"))] if e["source"] else []) + [(p["name"], picked(p), p.get("tags")) for _, p in e["pieces"]]
    got = [library.new_copy("rip", n, {"type": "image", "as": S.safe_name(n, "piece") + os.path.splitext(t["file"])[1]} | ({"tags": g} if g else {}), os.path.join(box, t["file"]), None) for n, t, g in pics if t and os.path.isfile(os.path.join(box, t["file"]))]
    S.save()
    if not got: raise HTTPException(409, "its board is gone, and there is no finished picture of it to keep")
    return got[0]

# ---------------------------------------------------------------- API
def mount(app, server):
    global S; S = server

    @app.get("/api/boards")
    def boards():
        return sorted((summary(b) for b in every()), key=lambda b: b["updated"], reverse=True)

    def add_sources(b, files):
        d = bdir(b["id"]); saved = []
        try:
            for up in files:
                f, (w, h) = save_upload(d, up, "photo")
                n = " ".join(os.path.splitext(os.path.basename(up.filename or ""))[0].replace("_", " ").split())[:80]
                saved.append({"id": new_id(), "name": n or "Photo", "file": f, "w": w, "h": h})
        except Exception:
            for s in saved: drop_file(d, s["file"])
            raise
        return saved

    @app.post("/api/boards")
    def board_new(files: list[UploadFile] = File([]), name: str = Form(""), path: str = Form(""), folder: str = Form("")):
        """From uploaded photos, or from an image that is in the library already (`path`)."""
        S.require(PERM); at = library.check(folder) if folder or not path else library.where("", path)
        if path:
            if not S.readable(path) or not os.path.isfile(path): raise HTTPException(400, "that image is gone")
            files = [UploadFile(open(path, "rb"), filename=os.path.basename(path))]
        if not files: raise HTTPException(400, "a board needs at least one photo")
        b = {"id": new_id(), "name": "", "user": user(), "created": S.now(), "folders": [at] if at else [], "cover": None, "sources": [], "pieces": []}
        d = bdir(b["id"]); os.makedirs(d)
        try: b["sources"] = add_sources(b, files)
        except Exception: shutil.rmtree(d, ignore_errors=True); raise
        b["name"] = " ".join(name.split())[:80] or b["sources"][0]["name"]
        with S.lock: write(b)
        return view(b)

    @app.get("/api/boards/{bid}")
    def board_get(bid: str): return view(read(bid))

    @app.post("/api/boards/{bid}")
    def board_change(bid: str, r: BoardReq):
        with S.lock:
            b = mine(bid)
            if r.name is not None and r.name.strip(): b["name"] = " ".join(r.name.split())[:80]
            if r.cover is not None:
                f = os.path.basename(r.cover); old = b.get("cover")
                files = {s["file"] for s in b["sources"]} | {t["file"] for p in b["pieces"] for t in p["takes"] if t.get("file")}
                if f and f not in files: raise HTTPException(400, "that picture isn't on this board")
                b["cover"] = f or None
                if old and old.startswith("cover_"): drop_file(bdir(bid), old)
            write(b)
        return view(b)

    @app.post("/api/boards/{bid}/cover")
    def board_cover(bid: str, file: UploadFile = File(...)):
        with S.lock: mine(bid)
        f, _ = save_upload(bdir(bid), file, "cover")
        with S.lock:
            b = mine(bid); old = b.get("cover"); b["cover"] = f; write(b)
            if old and old.startswith("cover_"): drop_file(bdir(bid), old)
        return view(b)

    @app.post("/api/boards/{bid}/sources")
    def board_sources(bid: str, files: list[UploadFile] = File(...)):
        with S.lock: b = mine(bid)
        new = add_sources(b, files)
        with S.lock: b = mine(bid); b["sources"] += new; write(b)
        return view(b)

    @app.post("/api/boards/{bid}/rip")
    def board_rip(bid: str, r: RipReq): return rip(bid, r)

    @app.post("/api/boards/{bid}/ripmany")
    def board_rip_many(bid: str, r: RipManyReq): return rip_many(bid, r)

    @app.post("/api/boards/{bid}/items/{iid}/find")
    def item_find(bid: str, iid: str, r: FindReq): return find(bid, iid, r)

    @app.get("/api/boards/{bid}/items/{iid}/found")
    def item_found(bid: str, iid: str):
        x = item(read(bid), iid)
        if (x.get("found") or {}).get("count") is None: raise HTTPException(404, "nothing has been found here yet")
        return json.load(open(found_file(bid, iid), encoding="utf-8")) | {k: x["found"].get(k) for k in ("take", "names")}

    @app.post("/api/boards/{bid}/items/{iid}/remake")
    def item_remake(bid: str, iid: str, r: RemakeReq): return remake(bid, iid, r)

    @app.post("/api/boards/{bid}/items/{iid}")
    def item_change(bid: str, iid: str, r: ItemReq):
        with S.lock:
            b = mine(bid); x = item(b, iid)
            if r.name is not None and r.name.strip(): x["name"] = " ".join(r.name.split())[:80]
            if r.pick is not None: picture(b, iid, r.pick); x["pick"] = r.pick
            write(b)
        return view(b)

    # deleted things go to the bin (trash.py); "bin" in the answer is the entry, for Undo
    @app.delete("/api/boards/{bid}")
    def board_delete(bid: str): return {"ok": True, "bin": put_board(bid)["id"]}

    @app.delete("/api/boards/{bid}/items/{iid}")
    def item_delete(bid: str, iid: str):
        """Deletes a photo or a piece, and every piece ripped out of it."""
        e = put_item(bid, iid)
        return view(read(bid)) | {"bin": e["id"]}

    @app.delete("/api/boards/{bid}/items/{iid}/takes/{tid}")
    def take_delete(bid: str, iid: str, tid: str):
        with S.lock:
            b = mine(bid); p = item(b, iid); t = take_of(p, tid) if "takes" in p else None
            if not t: raise HTTPException(404, "no such take")
            used = [c["name"] for c in b["pieces"] if c["parent"] == iid and any(x.get("parent_take") == tid for x in c["takes"])]
            if used: raise HTTPException(400, f"{', '.join(used)} came from this take: delete {'it' if len(used) == 1 else 'them'} first")
            if len(p["takes"]) == 1: raise HTTPException(400, "this is the only take: delete the piece instead")
            n = p["takes"].index(t); stop(b, [t])
            if t.get("file"): e = put(b, "take", f"{p['name']}, take {n + 1}", [t], [], [], piece=iid, take=[n, t], picked=p.get("pick") == tid, show=thumb_name(t["file"]))
            else: e = {"id": None}; p["takes"].remove(t); write(b)         # nothing to keep
        return view(b) | {"bin": e["id"]}
