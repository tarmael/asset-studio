"""Tags: words of your own on anything in the library, to find it again whatever folder it is in.

They are kept with the thing itself, so they move, are duplicated and come back from the bin with it: output["tags"] of a
finished file, board["tags"], and ["tags"] of a photo or piece on a board. There is no separate list of tags: one exists as
long as something has it. Capitals make no difference; the first spelling used is kept. server.py calls mount() once.
"""
import os
from fastapi import HTTPException
from pydantic import BaseModel
import boards, library

S = None                       # server.py
LONGEST, MOST = 40, 30         # characters in a tag, tags on one thing

def clean(t):
    t = " ".join(t.replace(",", " ").split()).lstrip("#").strip()
    if len(t) > LONGEST: raise HTTPException(400, f"a tag can be up to {LONGEST} characters: {t[:LONGEST]}…")
    return t

def every():
    """Everything that can have a tag: (thing, the folders it shows in, how to name it). Call with the lock held."""
    for j in S.state["jobs"]:
        if j["kind"] == "rip" and not j.get("copy"): continue            # pieces are listed with their board
        for o in j["outputs"]: yield o, library.places(j, o), {"name": j["name"], "type": o.get("type"), "path": o["path"]}
    for b in boards.every():
        at = b.get("folders") or []
        yield b, at, {"name": b["name"], "type": "board", "board": b["id"]}
        for x in b["sources"] + b["pieces"]:
            f = x["file"] if "file" in x else (boards.picked(x) or {}).get("file")
            yield x, at + (x.get("folders") or []), {"name": x["name"], "type": "photo" if "file" in x else "piece", "board": b["id"], "item": x["id"],
                                                     "path": os.path.join(boards.bdir(b["id"]), f) if f else None}

def change(items, add, remove):
    """Add and remove tags on all of `items`, or on none of them when one isn't allowed."""
    add, gone = [t for t in map(clean, add) if t], {clean(t).lower() for t in remove}
    if not add and not gone: raise HTTPException(400, "which tag?")
    with S.lock:
        spelled = {}
        if add:                       # as it is written already; a tag being replaced ("snow" by "Snow") may change
            for x, _, _ in every():
                for t in x.get("tags") or []: spelled.setdefault(t.lower(), t)
        add = {t.lower(): t if t.lower() in gone else spelled.get(t.lower(), t) for t in add}
        open_, things, files = {}, [], False
        for i in items:
            ref = {"board": i.board, "item": i.item} if i.board else boards.ref_of(i.path)
            if ref:
                b = open_.get(ref["board"]) or open_.setdefault(ref["board"], boards.mine(ref["board"]))
                things.append(boards.item(b, ref["item"]) if ref["item"] else b); continue
            j, o = library.find(i.path); files = True
            if not S.may_touch(j): raise HTTPException(403, "not your file (needs Queue manager)")
            if j["status"] in ("queued", "running"): raise HTTPException(400, "wait until its job has finished")
            things.append(o)
        new = [[t for t in x.get("tags") or [] if t.lower() not in gone and t.lower() not in add] + list(add.values()) for x in things]
        if any(len(l) > MOST for l in new): raise HTTPException(400, f"up to {MOST} tags on one thing")
        for x, l in zip(things, new):
            if l: x["tags"] = sorted(l, key=str.lower)
            else: x.pop("tags", None)
        for b in open_.values(): boards.write(b)
        if files: S.save()
    return {"changed": len(things), "tags": sorted(add.values(), key=str.lower)}

def look(folder, tag):
    """The tags used in the project `folder` is in (everywhere when empty), and what has `tag`."""
    with S.lock:
        ids = None
        if folder and folder != library.UNSORTED: ids = set(library.under(library.chain(library.check(folder))[0]["id"]))
        n, spelled, out = {}, {}, []
        for x, at, what in every():
            at = [f for f in at if library.get(f)]
            if folder and (not ids & set(at) if ids else at): continue
            for t in x.get("tags") or []: k = t.lower(); n[k] = n.get(k, 0) + 1; spelled.setdefault(k, t)
            if tag and clean(tag).lower() in [t.lower() for t in x.get("tags") or []]:
                out.append(what | {"tags": x["tags"], "folders": [" / ".join(f["name"] for f in library.chain(i)) for i in at] or ["Unsorted"]})
    return {"tags": [{"name": spelled[k], "count": n[k]} for k in sorted(n)]} | ({"items": out} if tag else {})

class TagReq(BaseModel):
    items: list[library.Item]
    add: list[str] = []
    remove: list[str] = []

def mount(app, server):
    global S; S = server

    @app.post("/api/assets/tag")
    def assets_tag(r: TagReq): return change(r.items, r.add, r.remove)

    @app.get("/api/tags")
    def tag_list(folder: str = "", tag: str = ""): return look(folder, tag)
