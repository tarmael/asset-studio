"""What takes up the disk, and clearing out working folders nothing uses any more.

Every job leaves its working folder in jobs/<kind>/done or failed. As long as a result is in the library, or in the bin, or the job is
on the list, that folder is needed (repainting, history, retry). Once all three are gone it is only taking up space.
"""
import os, shutil

import plat, trash

S = None                       # server.py

def size(d):
    n = 0
    for r, _, fs in os.walk(d):
        for f in fs:
            try: n += os.lstat(os.path.join(r, f)).st_size
            except OSError: pass
    return n

def used_paths():
    """Every path in the job list and the bin, whatever it is for."""
    out, todo = set(), [S.state["jobs"], S.state["folders"], [e["outs"] for e in trash.ENTRIES.values()]]
    while todo:
        x = todo.pop()
        if isinstance(x, dict): todo += x.values()
        elif isinstance(x, list): todo += x
        elif isinstance(x, str) and os.path.isabs(x): out.add(os.path.realpath(x))
    return out

def leftovers():
    """Working folders in done/ and failed/ that nothing in the job list points into."""
    with S.lock:                                           # (a job that ends meanwhile moves its folder)
        used = used_paths(); out = []
        for kind in dict.fromkeys(S.STAGE):
            for sub in ("done", "failed"):
                top = S.sdir(kind, sub)
                for n in sorted(os.listdir(top)) if os.path.isdir(top) else []:
                    d = os.path.join(top, n); r = os.path.realpath(d)
                    if os.path.islink(d) or not os.path.isdir(d) or any(plat.under(u, r) for u in used): continue
                    out.append(d)
    return list(dict.fromkeys(out))

def mount(app, server):
    global S; S = server

    @app.get("/api/storage")
    def storage():
        S.require("system"); left = leftovers()
        return S.disk_stats() | {"folders": {n: size(os.path.join(S.ROOT, n)) for n in ("library", "jobs", "boards", "inbox", "bin")},
                                 "leftover_bytes": sum(map(size, left)), "leftovers": [os.path.relpath(d, S.ROOT) for d in left]}

    @app.post("/api/storage/clean")
    def clean():
        """Deletes the leftover working folders for good. Nothing in the library or on the job list is touched."""
        S.require("system"); n = freed = 0
        for d in leftovers():
            with S.lock:                                   # (someone may have retried a job meanwhile)
                r = os.path.realpath(d)
                if any(plat.under(u, r) for u in used_paths()): continue
                b = size(d); shutil.rmtree(d, ignore_errors=True)
            if not os.path.exists(d): n += 1; freed += b
        S.log(f"storage: {n} leftover working folders deleted, {freed / 2**30:.1f} GB")
        return {"deleted": n, "freed_bytes": freed} | S.disk_stats()
