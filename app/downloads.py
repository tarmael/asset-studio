"""Settings -> Models: download models from the page, in the size you pick, and set them up for this card.

The download itself is scripts/get_models.py in a process of its own, one at a time and next to the job queue (it needs no
graphics card). What is waiting is kept in DATA/downloads.json, so it goes on after a restart where it stopped. When a
model is complete its profile is added to config.json, or pointed at the new size, with the settings for this card.
"""
import json, os, subprocess, sys, threading, time

import catalog, plat
sys.path.insert(0, os.path.join(catalog.HERE, "..", "scripts"))
import get_models as gm, image_models as im

S = None                       # server.py
SCRIPT = os.path.join(catalog.HERE, "..", "scripts", "get_models.py")
LIST = []                      # {model, size, status: queued | downloading | failed | done, error, note}, one per model
wake, guard = threading.Event(), threading.RLock()
now_ = {"proc": None, "item": None, "since": None, "from": 0, "off": False}
path = lambda: os.path.join(S.DATA, "downloads.json")
size_of = lambda dests: sum(gm.FILES[d]["size"] for d in dests)

def card():
    """The card the sizes are chosen for: the profile picked under Graphics card, or else what the card reports."""
    g = S.gpu_cfg(); name, how, _ = S.active_gpu_profile(); prof = g["profiles"][name]; total = None
    try: total = S.gpu_stats().get("vram_total_gb")
    except Exception: pass
    chosen = g.get("profile", "auto") in g["profiles"]
    return {"gb": float(prof.get("vram_gb") or 8) if chosen or not total else float(total), "name": S.gpu.name, "found": bool(total), "profile": name,
            "profile_tested": bool(prof.get("verified")), "chosen": chosen, "amd": S.gpu.family.startswith("amd"), "ram_gb": ram_gb()}

def ram_gb():
    try: return round(plat.memory()[0] / 2**30, 1)
    except (OSError, KeyError, ValueError): return None

def writable(): return os.path.isdir(catalog.ROOT) and os.access(catalog.ROOT, os.W_OK)

def problem(name):
    """Why a model can't be downloaded from here, in words, or None."""
    if plat.NO_3D and gm.M[name]["kind"] in ("i2m", "m2t"): return plat.NO_3D_TEXT + "."
    if not os.path.isdir(catalog.ROOT): return "The studio has no models folder."
    if not writable(): return f"The studio may not write to {catalog.ROOT}." if plat.NATIVE else ("The studio may only read the models folder. In the compose file, take :ro off the line that ends in /models:ro (a git pull does it for the "
                               "shipped files), then run  docker compose -f <your compose file> up -d  once the queue is empty.")
    if gm.M[name].get("gated") and not gm.token() and gm.missing([name], 8): return "Accept its terms on Hugging Face and save an access token first."

def sizes(name, gb, cfg):
    """Every size of an image model, with what it needs on a card of gb. Estimates, unless `tested`."""
    m = gm.M[name]; best = im.choose(name, gb)[0]; tier = im.tier_of(gb); out = []
    use = catalog.inside(((((cfg.get("t2i") or {}).get("profiles") or {}).get(name) or {}).get("files") or {}).get("--diffusion-model"))
    for k, dit in m["sizes"].items():
        fs = list(dict.fromkeys(im.files_of(name, gb, k))); gone = [f for f in fs if not gm.here(f)]; vram, ram = im.need(name, gb, k)
        out.append({"size": k, "bytes": size_of(fs), "to_get": gm.still_to_get(gone), "vram_gb": round(vram, 1), "ram_gb": round(ram, 1), "encoder": im.choose(name, gb, k)[2],
                    "fits": vram <= gb + 0.6, "here": not gone, "in_use": dit == use, "recommended": dit == best, "tested": dit == best and tier in m.get("tested", []) and gb < tier + 2,
                    "over_4gib": gm.FILES[dit]["size"] > 4 * 2**30})
    return out

def item(name): return next((x for x in LIST if x["model"] == name), None)

def progress(x):
    gb = card()["gb"]; fs = list(dict.fromkeys(gm.files_of(x["model"], gb, x["size"]))); left = gm.still_to_get([f for f in fs if not gm.here(f)]); total = size_of(fs)
    out = {k: x.get(k) for k in ("model", "size", "status", "error", "note")} | {"bytes": total, "done": total - left}
    if x is now_["item"] and now_["since"]:
        t, n = time.time() - now_["since"], now_["from"] - left
        if t > 3 and n > 0: out["per_second"] = round(n / t); out["seconds_left"] = round(left / (n / t))
    return out

def info(cfg):
    """What GET /api/models adds to catalog.status()."""
    c = card()
    with guard: todo = [progress(x) for x in LIST]
    return {"card": c, "writable": writable(), "downloads": todo, "token": bool(gm.token()), "sizes": {n: sizes(n, c["gb"], cfg) for n, m in gm.M.items() if "sizes" in m},
            "problems": {n: p for n in gm.M if (p := problem(n))}, "terms": {n: f"{gm.HUB}/{gm.FILES[m['files'][0]]['repo']}" for n, m in gm.M.items() if m.get("gated")}}

def save():
    with guard:
        with open(path() + ".tmp", "w", encoding="utf-8") as f: json.dump([x for x in LIST if x["status"] != "done"], f)
        os.replace(path() + ".tmp", path())

def set_up(x):
    """Add the model to config.json, or change its size there."""
    with S.lock:
        c = S.config()
        before = json.dumps(c); note = im.set_up(c, x["model"], card()["gb"], x["size"], catalog.ROOT)
        if json.dumps(c) != before:
            if errs := S.check_config(c): raise ValueError("; ".join(errs))
            S.write_config(c, f"{note} (Settings -> Models)")
    catalog._seen.clear(); return note

def finish(x):
    try: x.update(status="done", error=None, note=set_up(x))
    except Exception as e: x.update(status="failed", error=f"It is downloaded, but config.json couldn't be changed: {e}")
    S.log(f"models: {x['model']}{' ' + x['size'] if x['size'] else ''}: {x['error'] or x['note'] or 'ready'}")

def download(x):
    gb = card()["gb"]; args = [sys.executable, "-u", SCRIPT, "get", x["model"], "--no-config", "--vram", str(gb)] + (["--size", x["size"]] if x["size"] else [])
    with guard:
        if now_["off"] or x not in LIST: return
        now_.update(item=x, since=time.time(), **{"from": gm.still_to_get(gm.missing([x["model"]], gb, x["size"]))}); x.update(status="downloading", error=None); save()
        p = now_["proc"] = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True,
                                            env={**os.environ, "MODELS_DIR": catalog.ROOT, "GPU_SYSFS": "/nonexistent"})
    S.log(f"models: downloading {x['model']} {x['size'] or ''}"); said = []
    with open(os.path.join(S.DATA, "downloads.log"), "w", encoding="utf-8") as f:
        for line in p.stdout: f.write(line); f.flush(); said = [*said, line.strip()][-20:]
    rc = p.wait()
    with guard:
        now_.update(proc=None, item=None, since=None)
        if now_["off"] or x not in LIST: return                  # restarting: it goes on afterwards. Or stopped
    if rc == 0 and not gm.missing([x["model"]], gb, x["size"]): finish(x)
    else: x.update(status="failed", error=next((l.split("FAILED: ", 1)[1] for l in reversed(said) if "FAILED: " in l), said[-1] if said else f"it ended with code {rc}"))
    save()

def worker():
    while not now_["off"]:
        with guard: x = next((x for x in LIST if x["status"] == "queued"), None)
        if not x: wake.wait(5); wake.clear(); continue
        try: download(x)
        except Exception as e:
            now_.update(proc=None, item=None); x.update(status="failed", error=str(e)); S.log(f"models: {x['model']} failed: {e!r}")

def kill():
    if p := now_["proc"]:
        plat.kill_tree(p)
        try: p.wait(10)
        except subprocess.TimeoutExpired: plat.kill_tree(p, force=True)

def halt():
    """Before the studio replaces its own process: stop, keep the list."""
    with guard: now_["off"] = True
    kill()

def start():
    try:
        with open(path(), encoding="utf-8") as f: old = json.load(f)
        LIST[:] = [x | {"status": "queued" if x["status"] == "downloading" else x["status"]} for x in old if x["model"] in gm.M and (not x["size"] or x["size"] in gm.M[x["model"]].get("sizes", {}))]
    except (OSError, ValueError, KeyError, TypeError): pass
    now_["off"] = False
    t = threading.Thread(target=worker, daemon=True, name="downloads"); t.start(); return t

def mount(app, server):
    global S; S = server; gm.ROOT = catalog.ROOT
    from fastapi import HTTPException
    from pydantic import BaseModel

    class Get(BaseModel): size: str | None = None
    class Token(BaseModel): token: str

    def known(name):
        S.require("system")
        if name not in gm.M: raise HTTPException(404, "no such model")
        return gm.M[name]

    @app.post("/api/models/token")
    def api_token(r: Token):
        """Keep a Hugging Face token, for models whose terms you have to accept. It is never shown again; empty removes it."""
        S.require("system"); t = r.token.strip(); p = gm.at("audio/hf/token")
        if not writable(): raise HTTPException(409, "The studio may only read the models folder.")
        if t and (len(t) > 200 or not t.isascii() or not t.replace("_", "").replace("-", "").isalnum()): raise HTTPException(400, "that doesn't look like a Hugging Face token")
        if not t:
            if os.path.exists(p): os.remove(p)
            return {"token": bool(gm.token())}
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: f.write(t + "\n")
        os.chmod(p, 0o600); gm.same_owner(p); return {"token": True}

    @app.post("/api/models/{name}/download")
    def api_download(name: str, r: Get):
        """Download a model (image models: in a `size`, or the one that suits the card) and set it up. If its files are here already
        it is only set up, which is also how to change to another size you have."""
        m = known(name); gb = card()["gb"]
        if r.size and r.size not in m.get("sizes", {}): raise HTTPException(400, f"no size {r.size[:40]}" + (f": there is {', '.join(m['sizes'])}" if "sizes" in m else f" of {name}"))
        size = r.size or (im.label(name, im.choose(name, gb)[0]) if "sizes" in m else None)
        gone = gm.missing([name], gb, size); x = {"model": name, "size": size, "status": "queued", "error": None, "note": None}
        with guard:
            if (old := item(name)) and old["status"] in ("queued", "downloading"): raise HTTPException(409, f"{name} is being downloaded already")
            if gone:
                if why := problem(name): raise HTTPException(409, why)
                waiting = {d for y in LIST if y["status"] in ("queued", "downloading") for d in gm.missing([y["model"]], gb, y["size"])}
                need = gm.still_to_get(waiting | set(gone))
                if need + gm.SPARE > gm.space(): raise HTTPException(409, f"Not enough disk space: {gm.size(need)} to download{' with what is waiting' if waiting else ''}, {gm.size(gm.space())} free.")
            LIST[:] = [y for y in LIST if y["model"] != name] + [x]
            if not gone: finish(x)
            save()
        wake.set(); return progress(x)

    @app.post("/api/models/{name}/stop")
    def api_stop(name: str):
        """Stop or take off the list. What was downloaded so far is kept, and a new download goes on from there."""
        known(name)
        with guard:
            x = item(name)
            if not x: raise HTTPException(404, f"{name} isn't on the list")
            LIST.remove(x); mine = x is now_["item"]; save()
        if mine: kill()
        return {"ok": True}
