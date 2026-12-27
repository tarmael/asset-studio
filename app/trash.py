"""The bin: what is deleted in the app waits here before it is gone for good, and can be put back.

Each deletion is a folder, <studio>/bin/<id>/, with entry.json next to the files that were moved into it:

    asset   one finished file, with what its job knew about it (prompt, seed, how to retexture it)
    board   a whole asset ripping board
    items   a photo or piece of a board, with every piece ripped out of it
    take    one take of a piece

entry["outs"] are the job results that pointed at those files: they leave the job list and come back with the file. The
working folders of those jobs are kept as long as the entry is (storage.py). Entries older than system.bin_days (30)
are deleted for good; 0 keeps them until someone empties the bin. server.py calls mount() once.
"""
import copy, json, os, re, shutil, threading, time, uuid
from datetime import datetime, timedelta
from fastapi import HTTPException
from pydantic import BaseModel
import auth, boards, library

S = None                       # server.py
ENTRIES = {}                   # id -> entry, as on disk

def root(): return os.path.join(S.ROOT, "bin")
def at(eid, *more): return os.path.join(root(), eid, *more)
def days():
    try: return max(0, int(S.system_cfg()["bin_days"]))
    except Exception: return S.DEFAULT_SYSTEM["bin_days"]             # config.json is being edited

def load():
    ENTRIES.clear()
    for n in os.listdir(root()) if os.path.isdir(root()) else []:
        try: ENTRIES[n] = json.load(open(at(n, "entry.json"), encoding="utf-8"))
        except (OSError, ValueError): continue

def may(e): return auth.can("queue") or auth.current.get() in (e.get("user"), e.get("by"))
def mine(): return [e for e in ENTRIES.values() if may(e)]

# ---------------------------------------------------------------- job results
def detach(gone):
    """Take the results at these paths off the job list; what is needed to put them back. Call with the lock held."""
    outs = []
    for j in S.state["jobs"]:
        for i, o in enumerate(j["outputs"]):
            if o.get("path") in gone: outs.append({"job": copy.deepcopy({k: v for k, v in j.items() if k not in ("outputs", "log")}), "i": i, "output": copy.deepcopy(o)})
        j["outputs"] = [o for o in j["outputs"] if o.get("path") not in gone]
    S.state["jobs"] = [j for j in S.state["jobs"] if j["outputs"] or not j.get("cleared")]       # nothing left to keep it for
    return outs

def attach(outs):
    """Put results back on their jobs. A job that is off the list by now comes back as a hidden one."""
    done = []
    for x in outs:
        j = next((j for j in S.state["jobs"] if j["id"] == x["job"]["id"]), None)
        if not j or j["status"] in ("queued", "running"):
            j = x["job"] | {"outputs": [], "log": [], "cleared": True} | ({"id": uuid.uuid4().hex[:10], "status": "done"} if j else {})
            S.state["jobs"].append(j)
        j["outputs"].insert(min(x["i"], len(j["outputs"])), x["output"]); done.append((j, x["output"]))
    return done

# ---------------------------------------------------------------- into the bin
def add(kind, name, files, outs, **more):
    """Move files into a new entry: {path now: name in the bin}. Call with the lock held."""
    eid = uuid.uuid4().hex[:10]; os.makedirs(at(eid)); moved = []
    e = {"id": eid, "kind": kind, "name": name, "by": auth.current.get(), "at": S.now(), "t": time.time(), "outs": outs, **more}
    try:
        for src, n in files.items():
            if os.path.exists(src): shutil.move(src, at(eid, n)); moved.append((src, n))
        e["bytes"] = S.storage.size(at(eid)); save(e)
    except OSError:
        for src, n in moved: shutil.move(at(eid, n), src)              # all of it or nothing
        shutil.rmtree(at(eid), ignore_errors=True); raise
    ENTRIES[eid] = e; S.log(f"bin: {kind} '{name}' ({eid}), deleted by {e['by']}")
    return e

def save(e):
    with open(at(e["id"], "entry.json"), "w", encoding="utf-8") as f: json.dump(e, f, ensure_ascii=False)

def put_asset(path):
    """One finished file, out of the library and out of every folder it is shared with."""
    with S.lock:
        owner = next((j for j in S.state["jobs"] if any(o.get("path") == path for o in j["outputs"])), None)
        known = owner and (owner["kind"] != "rip" or owner.get("copy"))
        if not S.readable(path) or not os.path.isfile(path) or not (known or S.inside(path, [library.root()])): raise HTTPException(400, "not a file in the library")
        if owner and owner["status"] in ("queued", "running"): raise HTTPException(400, "its job is still running")
        if not (auth.can("queue") or (owner and S.may_touch(owner))): raise HTTPException(403, "not your file (needs Queue manager)")
        o = next((o for o in owner["outputs"] if o["path"] == path), {}) if owner else {}
        n = "file" + os.path.splitext(path)[1].lower(); at_ = [f for f in library.places(owner, o) if library.get(f)] if owner else []
        where = " / ".join(f["name"] for f in library.chain(at_[0])) if at_ else "Unsorted"
        outs = detach({path})
        try: e = add("asset", os.path.basename(path), {path: n}, outs, user=owner and owner.get("user"), type=o.get("type"), path=path, file=n, show=n, where=where)
        except OSError as x: attach(outs); raise HTTPException(500, f"couldn't move it to the bin: {x.strerror or x}")
        S.save()
    return e

# ---------------------------------------------------------------- and back
def put_back(e):
    """Call with the lock held."""
    if e["kind"] == "asset":
        src = at(e["id"], e["file"])
        if not os.path.isfile(src): raise HTTPException(404, f"{e['name']}: its file is gone from the bin")
        first = e["outs"][0] if e["outs"] else None
        to = library.home(first["job"], first["output"]) if first else os.path.dirname(e["path"])
        new = library.free(to, os.path.basename(e["path"])); shutil.move(src, new)
        if new != e["path"] and not os.path.exists(e["path"]): library.moved(e["path"], new)
        for x in e["outs"]: x["output"]["path"] = new
        attach(e["outs"]); S.save(); where = {"path": new}
    else: where = boards.put_back(e)
    shutil.rmtree(at(e["id"]), ignore_errors=True); ENTRIES.pop(e["id"], None)
    S.log(f"bin: '{e['name']}' ({e['id']}) put back by {auth.current.get()}")
    return where

def purge(e):
    """Delete for good. Call with the lock held."""
    shutil.rmtree(at(e["id"]), ignore_errors=True)
    if os.path.exists(at(e["id"], "entry.json")): raise HTTPException(500, f"{e['name']} couldn't be deleted")
    ENTRIES.pop(e["id"], None)

def expires(e): return datetime.fromisoformat(e["at"]) + timedelta(days=days()) if days() else None

def expire():
    with S.lock:
        for e in list(ENTRIES.values()):
            if (x := expires(e)) and x < datetime.now():
                try: purge(e); S.log(f"bin: '{e['name']}' was there for {days()} days and is deleted for good")
                except HTTPException as err: S.log(f"bin: {err.detail}")

def start():
    def loop():
        while True:
            try: expire()
            except Exception as e: S.log(f"bin: {e}")
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name="bin").start()

def view(e):
    x = expires(e)
    return {k: e.get(k) for k in ("id", "kind", "name", "type", "at", "by", "bytes", "where", "count")} | {"expires": x and x.isoformat(timespec="seconds"), "show": at(e["id"], e["show"]) if e.get("show") else None}

class Items(BaseModel):
    items: list[library.Item]

class Ids(BaseModel):
    ids: list[str] = []
    all: bool = False                 # everything in the bin you may touch

def delete_items(items):
    """Several things at once, each its own entry. What can't be deleted is reported, the rest is."""
    out, failed = [], []
    with S.lock:
        inside = set()                   # pieces that go along with the piece or photo they were ripped out of
        for bid in {i.board for i in items if i.board}:
            try: b = boards.read(bid)
            except HTTPException: continue
            inside |= {(bid, k) for i in items if i.board == bid for k in (boards.under(b, i.item) if i.item else [x["id"] for x in b["sources"] + b["pieces"]])}
        for i in items:
            if (i.board, i.item) in inside: continue
            try: out.append(boards.put_item(i.board, i.item) if i.item else boards.put_board(i.board) if i.board else put_asset(i.path))
            except HTTPException as e: failed.append({"item": i.model_dump(), "error": e.detail})
    return {"bin": [e["id"] for e in out], "failed": failed}

def mount(app, server):
    global S; S = server; load()

    @app.post("/api/assets/delete")
    def assets_delete(r: Items): return delete_items(r.items)

    @app.get("/api/bin")
    def bin_list():
        expire()
        with S.lock: got = sorted(mine(), key=lambda e: e["t"], reverse=True)
        return {"days": days(), "bytes": sum(e["bytes"] for e in got), "items": [view(e) for e in got]}

    def chosen(r):
        if r.all: return mine()
        got = [ENTRIES.get(i) for i in r.ids]
        if not r.ids or None in got: raise HTTPException(404, "that isn't in the bin any more")
        if not all(map(may, got)): raise HTTPException(403, "not yours (needs Queue manager)")
        return got

    @app.post("/api/bin/restore")
    def bin_restore(r: Ids):
        out, failed = [], []
        with S.lock:                     # last deleted first: a piece may need the board or piece that was deleted after it
            for e in sorted(chosen(r), key=lambda e: e["t"], reverse=True):
                try: out.append(put_back(e))
                except HTTPException as x: failed.append({"id": e["id"], "name": e["name"], "error": x.detail})
                except OSError as x: failed.append({"id": e["id"], "name": e["name"], "error": str(x.strerror or x)})
        return {"items": out, "failed": failed}

    @app.post("/api/bin/delete")
    def bin_delete(r: Ids):
        """For good."""
        with S.lock:
            got = chosen(r); freed = sum(e["bytes"] for e in got)
            for e in got: purge(e)
        S.log(f"bin: {len(got)} deleted for good by {auth.current.get()}")
        return {"deleted": len(got), "freed_bytes": freed}
