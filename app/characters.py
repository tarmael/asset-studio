"""Saved characters: a name, 1 to 4 pictures and what must stay the same, to draw the same one again in new pictures.

Optional, and only for FLUX.2 klein 4B and 9B, which take the pictures as references. ROOT/characters/<id>/ has
character.json and the pictures. A job gets its own copies, so changing or deleting a character never breaks one.
A consistency LoRA (models.json: lora_for) can be added where there is one for the model; it needs pictures to work from.
"""
import json, os, re, shutil, uuid
from fastapi import File, Form, HTTPException, UploadFile

import auth, catalog

S = None                       # server.py
MODELS = ("klein", "klein9b")  # names in models.json, so copied and renamed profiles count too
MOST = 4                       # pictures; each one needs more memory

def root(): return os.path.join(S.ROOT, "characters")
def cdir(cid):
    if not re.fullmatch(r"[0-9a-f]{10}", cid or ""): raise HTTPException(404, "no such character")
    return os.path.join(root(), cid)

def every():
    out = []
    for n in sorted(os.listdir(root())) if os.path.isdir(root()) else []:
        try:
            with open(os.path.join(root(), n, "character.json"), encoding="utf-8") as f: c = json.load(f)
        except (OSError, ValueError): continue
        out.append(c | {"pictures": [os.path.join(root(), n, p) for p in c["pictures"]]})
    return sorted(out, key=lambda c: c["name"].lower())

def find(who):
    """By name or id."""
    c = next((c for c in every() if who.strip().lower() in (c["id"], c["name"].lower())), None)
    if not c: raise HTTPException(404, f"no character named {who[:60]}")
    return c

def models(cfg=None):
    """The image profiles that can draw a saved character."""
    cfg = cfg or S.config()
    return [k for k, v in cfg["t2i"]["profiles"].items() if v.get("edit", True) and catalog.model_of("t2i", k, cfg) in MODELS]

def can_use(): return any(auth.can(f"gen.3d.t2i.{m}") for m in models())
def can_change(c): return auth.can("queue") or bool(c.get("user") and c["user"] == auth.current.get())
def view(c): return {k: c[k] for k in ("id", "name", "notes", "pictures")} | {"can_change": can_change(c)}

def words(c, prompt):
    """The prompt for a picture drawn from a character's pictures."""
    n = "image" if c["count"] == 1 else "images"
    keep = f" Always keep: {c['notes'].rstrip('.')}." if c["notes"] else ""
    return f"The exact same character as in the reference {n}: same face, hair, body, proportions, outfit and colours.{keep} New picture: {prompt}"

# ---------------------------------------------------------------- consistency LoRA
def lora(profile, cfg=None):
    """(name in models.json, file) of the LoRA made for a profile's model, or None."""
    m = catalog.model_of("t2i", profile, cfg or S.config())
    return next(((n, x["files"][0]) for n, x in catalog.MODELS.items() if m and x.get("lora_for") == m), None)

def lora_models(cfg=None):
    """The profiles whose LoRA is downloaded."""
    cfg = cfg or S.config()
    return [k for k in cfg["t2i"]["profiles"] if (x := lora(k, cfg)) and not catalog._gone(x[1])]

def check_lora(chosen):
    """Refuse a consistency LoRA none of the models can use. Models without one are drawn as usual."""
    cfg = S.config(); have = [x for m in chosen if (x := lora(m, cfg))]
    if not have: raise HTTPException(400, "there is a consistency LoRA for FLUX.2 klein 9B only")
    if not any(m in lora_models(cfg) for m in chosen): raise HTTPException(409, f"the consistency LoRA isn't downloaded: get {have[0][0]} in Settings -> Models, or run  {catalog.GET} {have[0][0]}")

def with_lora(p, profile, prompt, refs):
    """(prompt, extra sd-cli flags) for one picture."""
    x = lora(profile) if p.get("consistency") and refs else None
    if not x: return prompt, []
    d, f = os.path.split(x[1])
    return f"{prompt}<lora:{os.path.splitext(f)[0]}:1>", ["--lora-model-dir", "/models/" + d]

# ---------------------------------------------------------------- API
def mount(app, server):
    global S; S = server

    def use():
        if not can_use(): raise HTTPException(403, "characters need permission for FLUX.2 klein 4B or 9B")

    @app.get("/api/characters")
    def characters():
        use(); return [view(c) for c in every()]

    @app.post("/api/characters")
    def character_new(name: str = Form(...), notes: str = Form(""), files: list[UploadFile] = File([]), paths: str = Form("")):
        """Save a character from 1 to 4 pictures. `paths`: like POST /api/edit, a JSON list with a studio path per picture,
        or "" for the next uploaded file (left out = just the files). notes: what must stay the same."""
        use(); name, notes = " ".join(name.split()), " ".join(notes.split())
        if not 1 <= len(name) <= 60: raise HTTPException(400, "a character needs a name of up to 60 letters")
        if len(notes) > 500: raise HTTPException(400, "what must stay the same: at most 500 letters")
        try: order = json.loads(paths) if paths.strip() else [""] * len(files)
        except json.JSONDecodeError: raise HTTPException(400, "paths must be JSON")
        if not isinstance(order, list) or not all(isinstance(x, str) for x in order): raise HTTPException(400, "paths must be a list of texts")
        if order.count("") != len(files): raise HTTPException(400, 'paths needs one "" for each uploaded file')
        if not 1 <= len(order) <= MOST: raise HTTPException(400, f"a character takes 1 to {MOST} pictures")
        for x in order:
            if x and not (S.readable(x) and os.path.isfile(x)): raise HTTPException(400, "one of those images is gone")
        cid = uuid.uuid4().hex[:10]; d = cdir(cid); os.makedirs(d)
        try:
            up, pics = iter(files), []
            for i, x in enumerate(order, 1):
                f = None if x else next(up); pics.append(f"{i}.png")
                S.edit_picture(x or f.file, os.path.join(d, pics[-1]), os.path.basename(x) if x else f.filename, None, False)
            c = {"id": cid, "name": name, "notes": notes, "pictures": pics, "user": auth.current.get(), "created": S.now()}
            with S.lock:                                   # (two with one name could not be told apart)
                if any(name.lower() == o["name"].lower() for o in every()): raise HTTPException(409, f"there is a character named {name} already")
                with open(os.path.join(d, "character.json"), "w", encoding="utf-8") as f: json.dump(c, f, ensure_ascii=False, indent=1)
        except Exception: shutil.rmtree(d, ignore_errors=True); raise
        return view(find(cid))

    @app.post("/api/characters/{cid}/delete")
    def character_delete(cid: str):
        """Pictures already made with it stay, and so do jobs that are waiting."""
        use(); cdir(cid); c = find(cid)
        if not can_change(c): raise HTTPException(403, "not your character (needs Queue manager)")
        shutil.rmtree(cdir(cid)); return {"ok": True}
